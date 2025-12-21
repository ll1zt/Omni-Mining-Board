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
    "AI_PROMPT_JA": "你是一个日语学习助手。请针对单词「{word}」：\n1. 给出简短的中文含义。\n2. 生成 3 个日语例句（短句、长句、复杂句）。\n\n请严格按照以下 JSON 格式返回：\n{{\n    \"meaning\": \"中文含义\",\n    \"sentences\": [\"例句1\", \"例句2\", \"例句3\"]\n}}",
    "AI_PROMPT_EN": "You are an English learning assistant. For the word \"{word}\":\n1. Provide a concise Chinese meaning.\n2. Generate 3 English example sentences (simple, intermediate, complex).\n\nReturn strictly in this JSON format:\n{{\n    \"meaning\": \"Chinese meaning\",\n    \"sentences\": [\"Sentence 1\", \"Sentence 2\", \"Sentence 3\"]\n}}"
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

def detect_language(text: str) -> str:
    # 简单识别逻辑：含有假名则判定为日语
    if re.search(r'[\u3040-\u309F\u30A0-\u30FF]', text):
        return "ja"
    # 全是英文/数字/符号判定为英语
    if re.match(r'^[\x00-\x7F\s]+$', text):
        return "en"
    return "ja"  # 默认兜底日语

async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        # 创建基础表
        await db.execute("""CREATE TABLE IF NOT EXISTS mining_items 
                         (id INTEGER PRIMARY KEY AUTOINCREMENT, 
                          type TEXT, 
                          content TEXT, 
                          meaning TEXT, 
                          examples TEXT, 
                          status TEXT DEFAULT 'queued', 
                          lang TEXT DEFAULT 'ja', 
                          created_at DATETIME DEFAULT CURRENT_TIMESTAMP)""")
        await db.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)")
        
        # 检查是否需要迁移（增加 lang 字段）
        async with db.execute("PRAGMA table_info(mining_items)") as cursor:
            columns = [row[1] for row in await cursor.fetchall()]
            if 'lang' not in columns:
                await db.execute("ALTER TABLE mining_items ADD COLUMN lang TEXT DEFAULT 'ja'")
                logger.info("Database migrated: added 'lang' column.")

        # 加载配置
        async with db.execute("SELECT key, value FROM settings") as cursor:
            async for key, value in cursor:
                if key in CONFIG:
                    if key == "AI_TEMPERATURE": CONFIG[key] = float(value)
                    else: CONFIG[key] = value
        await db.commit()
    init_ai_client()

async def process_word_with_ai(word: str, lang: str):
    if not client: return None
    try:
        prompt_tmpl = CONFIG.get(f"AI_PROMPT_{lang.upper()}", CONFIG["AI_PROMPT_JA"])
        prompt = prompt_tmpl.replace("{word}", word).replace("\\n", "\n")
        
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
        item_id, text, lang = await processing_queue.get()
        try:
            await update_item_status(item_id, 'processing')
            # 如果是长句或带标点，直接存为 pending
            if len(text.strip()) > 20 or re.search(r"[。！？.!?、,]", text):
                await update_item_status(item_id, 'pending', examples=[text])
            else:
                ai_result = await process_word_with_ai(text, lang)
                if ai_result:
                    await update_item_status(item_id, 'pending', meaning=ai_result.get('meaning'), examples=ai_result.get('sentences'))
                else:
                    await update_item_status(item_id, 'error', meaning="AI生成失败")
            await asyncio.sleep(1.0)
        except Exception as e: logger.error(f"Worker Error: {e}")
        finally: processing_queue.task_done()

@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT id, content, lang FROM mining_items WHERE status IN ('queued', 'processing')") as cursor:
            async for row in cursor: await processing_queue.put((row[0], row[1], row[2]))
    
    worker_task = asyncio.create_task(queue_worker())
    yield
    worker_task.cancel()

app = FastAPI(lifespan=lifespan)
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")

class AddItemRequest(BaseModel): text: str
class SettingsRequest(BaseModel): settings: dict

@app.get("/", response_class=HTMLResponse)
async def read_root(request: Request):
    shortcuts = {"next": CONFIG["KEY_NEXT"].split(","), "prev": CONFIG["KEY_PREV"].split(","), "archive": CONFIG["KEY_ARCHIVE"].split(","), "zen": CONFIG["KEY_ZEN_MODE"].split(",")}
    return templates.TemplateResponse("index.html", {"request": request, "shortcuts": shortcuts})

@app.get("/api/items")
async def get_items(status: str = "pending", lang: str = "all", page: int = 1, limit: int = 20):
    offset = (page - 1) * limit
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        
        conditions = []
        params = []
        
        if status == 'pending':
            conditions.append("status != 'archived'")
        else:
            conditions.append("status = 'archived'")
            
        if lang != "all":
            conditions.append("lang = ?")
            params.append(lang)
            
        where_clause = " WHERE " + " AND ".join(conditions)
        query = f"SELECT * FROM mining_items {where_clause} ORDER BY created_at DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])
        
        async with db.execute(query, params) as cursor:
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
    
    lang = detect_language(text)
    
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT id, status FROM mining_items WHERE content = ?", (text,)) as cursor:
            existing = await cursor.fetchone()
            if existing: return {"status": "duplicate", "id": existing[0], "state": existing[1]}
        
        is_sent = len(text) > 20 or re.search(r"[。！？.!?、,]", text)
        async with db.execute("INSERT INTO mining_items (type, content, status, lang) VALUES (?, ?, ?, ?)", 
                             ('sentence' if is_sent else 'word', text, 'queued', lang)) as cursor:
            new_id = cursor.lastrowid
        await db.commit()
    await processing_queue.put((new_id, text, lang))
    return {"status": "queued", "id": new_id, "lang": lang}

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
        async with db.execute("SELECT content, lang FROM mining_items WHERE id = ?", (item_id,)) as cursor:
            row = await cursor.fetchone()
            if not row: raise HTTPException(status_code=404)
            content, lang = row[0], row[1]
        await db.execute("UPDATE mining_items SET status = 'queued', meaning = NULL, examples = NULL WHERE id = ?", (item_id,))
        await db.commit()
    await processing_queue.put((item_id, content, lang))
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
