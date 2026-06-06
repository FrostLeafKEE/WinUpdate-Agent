# WinUpdate Agent

**LLM 驱动的 Windows Update 智能治理助手** — 一句人话，搞定 Windows 更新开关。

---

## 解决的痛点

Windows 更新机制有时会"抽风"：

- 微软商店（Microsoft Store）突然打不开，报错 0x80070422 或一直转圈
- 系统自动更新在你开会 / 打游戏时弹出重启倒计时
- 网上搜到的"禁用更新"教程要求你手动折腾服务、注册表、计划任务，**极易误操作**

这些问题在很多企业环境中归因于 **WUB (Windows Update Blocker)** 机制 —— 某个服务或计划任务被意外禁用，导致连锁反应，商店和更新双双瘫痪。

WinUpdate Agent 把这一切封装成一个 **LLM Agent**。你用自然语言告诉它你想干嘛，它自己判断该启用还是禁用哪些服务，自动执行，然后告诉你每一步的结果。

---

## 工作原理

```
你说："我想用应用商店，帮我解开限制"
        │
        ▼
   FastAPI /api/chat
        │
        ▼
   ChatOpenAI (GPT-4o-mini / 任何兼容 API)
        │  理解意图 → 决定启用 Windows Update
        ▼
   AgentExecutor 调用 windows_update_control(enable=True)
        │
        ├─ 恢复四大服务启动类型：wuauserv / UsoSvc / BITS / WaaSMedicSvc
        ├─ 启动这些服务
        └─ 重新启用 \Microsoft\Windows\WindowsUpdate\ 下的计划任务
        │
        ▼
   返回每一步的操作结果 + Agent 的自然语言解释
```

核心工具 `windows_update_control` 的行为对标 **WUB (Windows Update Blocker)** 的彻底性——不仅关服务，还处理计划任务，防止 Windows 自己偷偷改回来。

---

## 项目结构

```
WinUpdate Agent/
├── main.py             # FastAPI 入口，Agent 编排
├── tools.py            # LangChain @tool：windows_update_control + 辅助探查工具
├── requirements.txt    # Python 依赖
├── .env.example        # 环境变量模板（可安全提交到 Git）
├── .gitignore
└── README.md
```

---

## 快速开始

### 环境要求

- **Windows 10 / 11**（工具调用 `pywin32` + `schtasks`）
- Python 3.10+
- 一个 OpenAI-compatible 的 API Key（支持 OpenAI 官方、中转 API、本地 Ollama/vLLM）

### 1. 克隆 & 安装依赖

```bash
git clone <your-repo-url>
cd "WinUpdate Agent"

python -m venv venv
venv\Scripts\activate        # Windows
# source venv/bin/activate   # Linux/macOS

pip install -r requirements.txt
```

### 2. 配置 API Key

```bash
copy .env.example .env      # Windows
# cp .env.example .env      # Linux/macOS
```

编辑 `.env`，填入你的 Key：

```ini
OPENAI_API_KEY=sk-your-real-key-here
```

> **使用本地模型？** 修改 `OPENAI_BASE_URL` 指向你的 Ollama/vLLM 地址，`OPENAI_API_KEY` 填任意非空值即可。

### 3. 启动

> ### ⚠️ 必须以管理员身份运行
>
> 本程序需要通过 Windows Service Control Manager 修改服务启动类型和启停服务。
> 不以管理员身份运行时，工具会返回权限错误提示，Agent 无法完成任何修改操作。
>
> ```
> Win+X → 终端(管理员) / PowerShell(管理员)
> ```
>
> 或右键点击终端图标 → **以管理员身份运行**，然后：

```bash
cd "WinUpdate Agent"
venv\Scripts\activate
python main.py
```

启动成功输出：

```
==========================================================
  WinUpdate Agent — Windows 系统治理服务
==========================================================
  LLM 模型: gpt-4o-mini
  已加载 4 个工具

  启动后访问:
    http://127.0.0.1:8000/docs          — Swagger UI
    http://127.0.0.1:8000/api/chat      — 对话接口 (POST)
==========================================================
```

---

## API 接口

### `POST /api/chat` — 对话

**请求体：**

```json
{
  "message": "我想用应用商店，帮我解开限制"
}
```

**响应体：**

```json
{
  "success": true,
  "reply": "好的，我来帮你恢复 Windows Update 相关服务。\n\n[执行报告]\n✅ wuauserv 启动类型 → 手动\n✅ UsoSvc 启动类型 → 手动\n...\nWindows Update 已恢复，你可以尝试打开微软商店了。",
  "tools_used": ["windows_update_control"],
  "thinking": [
    {
      "step": 1,
      "phase": "reasoning",
      "detail": "决定调用工具: windows_update_control\n参数: {'enable': True}\n\n用户说想用应用商店但打不开，这通常是因为 Windows Update 相关服务被禁用..."
    },
    {
      "step": 1,
      "phase": "tool_result",
      "detail": "工具 windows_update_control 返回:\n────────────────────────────\n  Windows Update 控制 — 启用 (恢复更新)\n..."
    }
  ]
}
```

| 字段 | 说明 |
|---|---|
| `success` | 请求是否成功处理 |
| `reply` | Agent 的最终自然语言回复（中文） |
| `tools_used` | 本次实际调用的工具名列表 |
| `thinking` | Agent 的完整思考链路，`reasoning` 为 LLM 推理，`tool_result` 为工具返回 |

### `GET /health` — 健康检查

```json
{
  "status": "ok",
  "model": "gpt-4o-mini",
  "tools_available": ["windows_update_control", "list_services", "get_service_status", "check_windows_update_services"]
}
```

### `GET /tools` — 工具列表

返回所有已注册工具的详细信息。

---

## 内置工具

| 工具名 | 功能 | 参数 |
|---|---|---|
| `windows_update_control` | **核心**：一键禁用/启用 WU 四大服务 + 计划任务 | `enable: bool` |
| `check_windows_update_services` | 批量检查四大服务当前状态 | 无 |
| `get_service_status` | 查询单个服务详情 | `service_name: str` |
| `list_services` | 枚举/搜索 Windows 服务 | `keyword?: str` |

### `windows_update_control` 做了什么

| 模式 | 服务操作 | 计划任务 |
|---|---|---|
| `enable=False`（禁用） | wuauserv/UsoSvc/BITS/WaaSMedicSvc → 启动类型设为**禁用** → **停止** | `schtasks /disable` |
| `enable=True`（恢复） | 启动类型恢复为**手动** → **启动** | `schtasks /enable` |

每次只影响上述四个核心服务，不会误伤其他系统服务。

---

## 典型使用场景

```bash
# 微软商店打不开
curl -X POST http://127.0.0.1:8000/api/chat \
  -H "Content-Type: application/json" \
  -d '{"message":"微软商店一直转圈打不开，帮我修复"}'

# 彻底关掉自动更新
curl -X POST http://127.0.0.1:8000/api/chat \
  -H "Content-Type: application/json" \
  -d '{"message":"Windows 自动更新太烦了，彻底关掉"}'

# 先看看状态
curl -X POST http://127.0.0.1:8000/api/chat \
  -H "Content-Type: application/json" \
  -d '{"message":"检查一下 Windows Update 相关服务现在是什么状态"}'
```

---

## 环境变量参考

| 变量 | 必填 | 默认值 | 说明 |
|---|---|---|---|
| `OPENAI_API_KEY` | **是** | 无 | LLM API Key，用本地模型时可填任意值 |
| `OPENAI_BASE_URL` | 否 | `https://api.openai.com/v1` | API 地址，支持 Ollama/vLLM/中转 |
| `MODEL_NAME` | 否 | `gpt-4o-mini` | 模型名，如 `gpt-4o`、`qwen2.5`、`llama3` |

直接编辑 `.env` 文件即可，启动时自动加载，无需每次手动 `set`。

---

## 技术栈

| 层 | 选型 |
|---|---|
| Web 框架 | FastAPI |
| LLM 编排 | LangChain (`create_tool_calling_agent` + `AgentExecutor`) |
| LLM 后端 | ChatOpenAI（兼容所有 OpenAI-format API） |
| 系统调用 | `pywin32` (Service Control Manager) + `subprocess` (schtasks) |
| 配置管理 | `python-dotenv` |

---

## 许可证

MIT
