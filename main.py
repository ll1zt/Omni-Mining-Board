import asyncio
import json
import aiosqlite
import re
import logging
import os
from datetime import datetime, timedelta
from typing import List, Optional
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, BackgroundTasks, HTTPException
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel
from openai import AsyncOpenAI
from dotenv import load_dotenv

load_dotenv()

# ================= 日志配置 =================
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)

DB_PATH = "mining.db"

# --- 默认配置 ---
DEFAULT_CONFIG = {
    "OPENAI_API_KEY": os.getenv("OPENAI_API_KEY", ""),
    "OPENAI_BASE_URL": os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1"),
    "AI_MODEL": os.getenv("AI_MODEL", "gpt-3.5-turbo"),
    "AI_TEMPERATURE": float(os.getenv("AI_TEMPERATURE", "0")),
    "KEY_NEXT": os.getenv("KEY_NEXT", "j,ArrowRight"),
    "KEY_PREV": os.getenv("KEY_PREV", "k,ArrowLeft"),
    "KEY_ARCHIVE": os.getenv("KEY_ARCHIVE", "Enter"),
    "KEY_ZEN_MODE": os.getenv("KEY_ZEN_MODE", "z,Z"),
    "AI_PROMPT_TEMPLATE": os.getenv("AI_PROMPT_TEMPLATE", "你是一个日语学习助手。请针对单词「{word}」：\n1. 给出简短的中文含义。\n2. 生成 3 个日语例句（短句、长句、复杂句）。\n\n请严格按照以下 JSON 格式返回：\n{{\n    \"meaning\": \"中文含义\",\n    \"sentences\": [\"例句1\", \"例句2\", \"例句3\"]\n}}")
}

CONFIG = DEFAULT_CONFIG.copy()
client: Optional[AsyncOpenAI] = None

def init_ai_client():
    global client
    if CONFIG["OPENAI_API_KEY"]:
        client = AsyncOpenAI(api_key=CONFIG["OPENAI_API_KEY"], base_url=CONFIG["OPENAI_BASE_URL"])
        logger.info("AI Client initialized.")
    else:
        client = None

async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("CREATE TABLE IF NOT EXISTS mining_items (id INTEGER PRIMARY KEY AUTOINCREMENT, type TEXT, content TEXT, meaning TEXT, examples TEXT, status TEXT DEFAULT 'queued', created_at DATETIME DEFAULT CURRENT_TIMESTAMP)")
        await db.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)")
        
        async with db.execute("SELECT key, value FROM settings") as cursor:
            async for key, value in cursor:
                if key in CONFIG:
                    if key == "AI_TEMPERATURE": CONFIG[key] = float(value)
                    else: CONFIG[key] = value
        await db.commit()
    init_ai_client()

async def process_word_with_ai(word: str):
    if not client: return None
    try:
        prompt = CONFIG["AI_PROMPT_TEMPLATE"].replace("{word}", word).replace("\\n", "\n")
        response = await client.chat.completions.create(
            model=CONFIG["AI_MODEL"],
            messages=[{"role": "user", "content": prompt}],
            response_format={"type": "json_object"},
            temperature=CONFIG["AI_TEMPERATURE"],
        )
        content = response.choices[0].message.content
        if content.startswith("```"):
            content = re.sub(r"^```json\s*|\s*```$", "", content, flags=re.MULTILINE)
        return json.loads(content)
    except Exception as e:
        logger.error(f"AI Error: {e}")
        return None

processing_queue = asyncio.Queue()

async def update_item_status(item_id, status, meaning=None, examples=None):
    async with aiosqlite.connect(DB_PATH) as db:
        if meaning is not None or examples is not None:
            examples_json = json.dumps(examples, ensure_ascii=False) if examples else None
            await db.execute("UPDATE mining_items SET status = ?, meaning = ?, examples = ? WHERE id = ?", (status, meaning, examples_json, item_id))
        else:
            await db.execute("UPDATE mining_items SET status = ? WHERE id = ?", (status, item_id))
        await db.commit()

async def queue_worker():
    logger.info("🚀 Background Worker Started")
    while True:
        item_id, text = await processing_queue.get()
        try:
            await update_item_status(item_id, 'processing')
            if len(text.strip()) > 15 or re.search(r"[。！？.!?、,]", text):
                await update_item_status(item_id, 'pending', examples=[text])
            else:
                ai_result = await process_word_with_ai(text)
                if ai_result:
                    await update_item_status(item_id, 'pending', meaning=ai_result.get('meaning'), examples=ai_result.get('sentences'))
                else:
                    await update_item_status(item_id, 'error', meaning="AI生成失败")
            await asyncio.sleep(1.5)
        except Exception as e: logger.error(f"Worker Error: {e}")
        finally: processing_queue.task_done()

@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT id, content FROM mining_items WHERE status IN ('queued', 'processing')") as cursor:
            async for row in cursor: await processing_queue.put((row[0], row[1]))
    
    worker_task = asyncio.create_task(queue_worker())
    yield
    worker_task.cancel()

app = FastAPI(lifespan=lifespan)
templates = Jinja2Templates(directory="templates")

class AddItemRequest(BaseModel): text: str
class SettingsRequest(BaseModel): settings: dict

@app.get("/", response_class=HTMLResponse)
async def read_root(request: Request):
    shortcuts = {"next": CONFIG["KEY_NEXT"].split(","), "prev": CONFIG["KEY_PREV"].split(","), "archive": CONFIG["KEY_ARCHIVE"].split(","), "zen": CONFIG["KEY_ZEN_MODE"].split(",")}
    return templates.TemplateResponse("index.html", {"request": request, "shortcuts": shortcuts})

@app.get("/api/items")
async def get_items(status: str = "pending", page: int = 1, limit: int = 20):
    offset = (page - 1) * limit
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        query = "SELECT * FROM mining_items WHERE status != 'archived' ORDER BY created_at DESC LIMIT ? OFFSET ?" if status == 'pending' else "SELECT * FROM mining_items WHERE status = 'archived' ORDER BY created_at DESC LIMIT ? OFFSET ?"
        async with db.execute(query, (limit, offset)) as cursor:
            rows = await cursor.fetchall()
    
    items = []
    for row in rows:
        item = dict(row)
        if item["examples"]: item["examples"] = json.loads(item["examples"])
        items.append(item)
    return items

@app.post("/api/add")
async def add_item(item: AddItemRequest):
    text = item.text.strip()
    if not text: raise HTTPException(status_code=400)
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT id, status FROM mining_items WHERE content = ?", (text,)) as cursor:
            existing = await cursor.fetchone()
            if existing: return {"status": "duplicate", "id": existing[0], "state": existing[1]}
        
        is_sent = len(text) > 15 or re.search(r"[。！？.!?、,]", text)
        async with db.execute("INSERT INTO mining_items (type, content, status) VALUES (?, ?, ?)", ('sentence' if is_sent else 'word', text, 'queued')) as cursor:
            new_id = cursor.lastrowid
        await db.commit()
    await processing_queue.put((new_id, text))
    return {"status": "queued", "id": new_id}

@app.post("/api/archive/{item_id}")
async def archive_item(item_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE mining_items SET status = 'archived' WHERE id = ?", (item_id,))
        await db.commit()
    return {"status": "success"}

@app.delete("/api/delete/{item_id}")
async def delete_item(item_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM mining_items WHERE id = ?", (item_id,))
        await db.commit()
    return {"status": "success"}

@app.post("/api/regenerate/{item_id}")
async def regenerate_item(item_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT content FROM mining_items WHERE id = ?", (item_id,)) as cursor:
            row = await cursor.fetchone()
            if not row: raise HTTPException(status_code=404)
            content = row[0]
        await db.execute("UPDATE mining_items SET status = 'queued', meaning = NULL, examples = NULL WHERE id = ?", (item_id,))
        await db.commit()
    await processing_queue.put((item_id, content))
    return {"status": "queued"}

@app.get("/api/settings")
async def get_settings():
    return {"current": CONFIG, "defaults": DEFAULT_CONFIG}

@app.post("/api/settings")
async def update_settings(req: SettingsRequest):
    global CONFIG
    async with aiosqlite.connect(DB_PATH) as db:
        for key, value in req.settings.items():
            if key in CONFIG:
                CONFIG[key] = float(value) if key == "AI_TEMPERATURE" else value
                await db.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, str(value)))
        await db.commit()
    init_ai_client()
    return {"status": "success"}

@app.post("/api/cleanup")
async def cleanup_archived(days: int = 30):
    cutoff = (datetime.now() - timedelta(days=days)).strftime('%Y-%m-%d %H:%M:%S')
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("DELETE FROM mining_items WHERE status = 'archived' AND created_at < ?", (cutoff,)) as cursor:
            count = cursor.rowcount
        await db.commit()
    return {"status": "success", "deleted_count": count}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=5001)