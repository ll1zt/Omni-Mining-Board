这套 **Omni-Mining Board (全平台异步制卡工作流)**

### 🚀 核心功能总结

1.  **全平台极速采集**：
    - **macOS (Bob)**：划词或 OCR 后一键投递。
    - **iOS (Shortcuts)**：手机端通过快捷指令分享或剪贴板秒传。
    - **Windows/Android**：通过简单的 HTTP POST 请求即可入库。
2.  **智能 AI 增强**：
    - **异步排队**：采用生产者-消费者模型，连发 100 个词也不会阻塞，AI 会匀速在后台生成。
    - **智能分流**：短词自动调用 AI 生成 3 个高质量例句和 Markdown 释义；长句自动识别为摘录，跳过 AI。
    - **状态追踪**：UI 实时显示 `Queued` -> `Processing` -> `Ready` 状态。
3.  **Claude 风格沉浸 UI**：
    - **极简审美**：暖纸色调、Noto Serif JP 衬线字体、大留白、艺术化 Logo。
    - **折叠释义**：所有释义默认折叠，点击弹出支持 Markdown 渲染的模态框，保持界面纯净。
    - **专注模式 (Zen Mode)**：按 `Z`
      键进入，全屏模糊，只留一张卡片，配合键盘流式操作。
4.  **全功能管理面板**：
    - **Inbox/Archive**：待办与归档分离，支持查重，防止重复学习。
    - **在线设置**：直接在网页里修改 API
      Key、模型参数、Prompt 模板和所有快捷键，实时生效。

---

### 📦 安装与启动

1.  **准备环境**：确保你的目录结构如下：

    ```text
    Omni-Mining Board/
    ├── main.py
    ├── requirements.txt
    ├── .env                (手动创建，参考 .env.example)
    └── templates/
        └── index.html
    ```

2.  **安装依赖**：

    ```bash
    pip install -r requirements.txt
    ```

3.  **配置 API**：你可以创建一个 `.env` 文件，或者启动后直接在网页的 **Settings
    (齿轮图标)** 中填写 API Key 和 Base URL。

4.  **启动服务**：
    ```bash
    python main.py
    ```
    访问地址：`http://localhost:5001`

---

### 🛠 采集端配置建议

- **Bob (macOS)**：添加一个“Shell 脚本”动作：
  ```bash
  curl -X POST -H "Content-Type: application/json" -d "{\"text\": \"$1\"}" http://localhost:5001/api/add
  ```
- **iOS 快捷指令**：使用“获取 URL 内容”操作，URL 填
  `http://你的电脑IP:5001/api/add`，方法为 `POST`，JSON 正文包含 `text` 键。

### ⌨️ 专注模式快捷键 (默认)

- **Z**：进入/退出专注模式。
- **Enter**：归档当前卡片并切换下一个。
- **J / →**：跳过当前，看下一个。
- **K / ←**：回看上一个。
- **Esc**：退出弹窗或专注模式。
