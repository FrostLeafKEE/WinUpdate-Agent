# WinUpdate Agent / WinUpdate 智能助手

**LLM-powered Windows Update governance agent** — control Windows Update with natural language.

**LLM 驱动的 Windows Update 智能治理助手** — 一句人话，搞定 Windows 更新开关。

---

## ⚠️ Important Warning / 重要提醒

> **Disabling Windows Update WILL break Microsoft Store.**
>
> The four services this tool manages (`wuauserv`, `UsoSvc`, `BITS`, `WaaSMedicSvc`) are shared between Windows Update and Microsoft Store. When you set `enable=False`, the Store will stop working — apps cannot be downloaded or updated. This is expected behavior, not a bug. If you later need the Store, run the tool again with `enable=True`.
>
> ---
>
> **禁用 Windows 自动更新会导致微软应用商店也无法使用。**
>
> 本工具管理的四个服务（`wuauserv`、`UsoSvc`、`BITS`、`WaaSMedicSvc`）是 Windows Update 和微软应用商店共用的基础设施。当你设置 `enable=False` 彻底禁用更新时，应用商店将同步失效——无法下载或更新应用。这是 Windows 系统设计使然，并非程序 Bug。如需恢复商店功能，请重新执行 `enable=True`。

---

## 解决的痛点 / The Problem

Windows 更新机制有时会"抽风"：

- 微软商店（Microsoft Store）突然打不开，报错 `0x80070422` 或一直转圈
- 系统自动更新在你开会 / 打游戏时弹出重启倒计时
- 网上搜到的"禁用更新"教程要求你手动折腾服务、注册表、计划任务，**极易误操作**

这些问题的根因通常是 **WUB (Windows Update Blocker)** 机制 —— 某个服务或计划任务被意外禁用，导致连锁反应，商店和更新双双瘫痪。

WinUpdate Agent 把这一切封装成一个 **LLM Agent**。你用自然语言告诉它你想干嘛，它自己判断该启用还是禁用哪些服务，自动执行，然后告诉你每一步的结果。

> ---
>
> Windows Update can be a headache:
>
> - Microsoft Store suddenly stops working (error `0x80070422`), or gets stuck loading
> - Automatic updates force a reboot countdown during meetings or gaming sessions
> - Online "disable updates" tutorials tell you to manually fiddle with services, registry, and Task Scheduler — **one wrong click and things break worse**
>
> The root cause is often the **WUB (Windows Update Blocker)** pattern — a service or scheduled task gets disabled by accident, triggering a chain reaction that kills both the Store and Windows Update.
>
> WinUpdate Agent wraps all of this into an **LLM Agent**. Tell it what you want in plain language, and it decides which services to enable or disable, executes the changes, and reports back every step.

---

## 工作原理 / How It Works

```
You say: "我想用应用商店，帮我解开限制"
(I want to use Microsoft Store, unlock it for me)
        │
        ▼
   FastAPI POST /api/chat
        │
        ▼
   ChatOpenAI (GPT-4o-mini / any OpenAI-compatible API)
        │  Understands intent → decides to ENABLE Windows Update
        ▼
   AgentExecutor calls windows_update_control(enable=True)
        │
        ├─ Restores 4 services: wuauserv / UsoSvc / BITS / WaaSMedicSvc
        ├─ Starts them
        └─ Re-enables scheduled tasks under \Microsoft\Windows\WindowsUpdate\
        │
        ▼
   Returns step-by-step results + Agent's natural-language explanation
```

The core tool `windows_update_control` mirrors the thoroughness of **WUB (Windows Update Blocker)** — it doesn't just toggle services; it also handles scheduled tasks so Windows can't silently revert your changes.

---

## 项目结构 / Project Structure

```
WinUpdate Agent/
├── main.py             # FastAPI entry point, Agent orchestration
├── tools.py            # LangChain @tool definitions
├── requirements.txt
├── .env.example        # Environment template (safe to commit)
├── .gitignore
└── README.md
```

---

## 快速开始 / Quick Start

### 环境要求 / Requirements

- **Windows 10 / 11** (uses `pywin32` + `schtasks`)
- Python 3.10+
- An OpenAI-compatible API key (OpenAI official, proxy, or local Ollama/vLLM)

### 1. 克隆并安装依赖 / Clone & Install

```bash
git clone https://github.com/FrostLeafKEE/WinUpdate-Agent.git
cd "WinUpdate Agent"

python -m venv venv
venv\Scripts\activate        # Windows
# source venv/bin/activate   # Linux/macOS

pip install -r requirements.txt
```

### 2. 配置 API Key / Configuration

```bash
copy .env.example .env      # Windows
# cp .env.example .env      # Linux/macOS
```

Edit `.env` and fill in your key:

```ini
OPENAI_API_KEY=sk-your-real-key-here
```

> Using a local model (Ollama/vLLM)? Set `OPENAI_BASE_URL` to your local endpoint — `OPENAI_API_KEY` can be any non-empty value.

### 3. 启动 / Launch

> ### ⚠️ 必须以管理员身份运行 / MUST run as Administrator
>
> This program modifies Windows service startup types and starts/stops services via the Service Control Manager. Without admin privileges, every operation will fail with a permission error.
>
> **Windows:** `Win+X` → 终端(管理员) / PowerShell(管理员)
>
> Or right-click your terminal icon → **Run as Administrator**, then:

```bash
cd "WinUpdate Agent"
venv\Scripts\activate
python main.py
```

Successful startup:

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

## API 接口 / API Reference

### `POST /api/chat` — 对话 / Chat

**Request:**

```json
{
  "message": "我想用应用商店，帮我解开限制"
}
```

**Response:**

```json
{
  "success": true,
  "reply": "好的，我来帮你恢复 Windows Update 相关服务。\n\n[执行报告]\n...\nWindows Update 已恢复，你可以尝试打开微软商店了。",
  "tools_used": ["windows_update_control"],
  "thinking": [
    {
      "step": 1,
      "phase": "reasoning",
      "detail": "决定调用工具: windows_update_control\n参数: {'enable': True}\n\n用户说想用应用商店但打不开..."
    },
    {
      "step": 1,
      "phase": "tool_result",
      "detail": "工具 windows_update_control 返回:\n..."
    }
  ]
}
```

| Field / 字段 | Description / 说明 |
|---|---|
| `success` | Whether the request was handled successfully / 请求是否成功 |
| `reply` | Agent's final natural-language response (Chinese) / Agent 的最终自然语言回复 |
| `tools_used` | Names of tools called during this request / 本次调用的工具名列表 |
| `thinking` | Full reasoning chain: `reasoning` = LLM decision, `tool_result` = tool output / 完整思考链路 |

### `GET /health` — 健康检查 / Health Check

```json
{
  "status": "ok",
  "model": "gpt-4o-mini",
  "tools_available": ["windows_update_control", "list_services", "get_service_status", "check_windows_update_services"]
}
```

### `GET /tools` — 工具列表 / Tool List

Returns all registered tools with descriptions.

---

## 内置工具 / Built-in Tools

| Tool / 工具 | Function / 功能 | Parameters / 参数 |
|---|---|---|
| `windows_update_control` | **Core**: one-click disable/enable 4 WU services + scheduled tasks / 一键禁用/启用四大 WU 服务 + 计划任务 | `enable: bool` |
| `check_windows_update_services` | Batch check status of all 4 WU services / 批量检查四大服务状态 | — |
| `get_service_status` | Query a single service's details / 查询单个服务详情 | `service_name: str` |
| `list_services` | Enumerate/search Windows services / 枚举和搜索服务 | `keyword?: str` |

### `windows_update_control` behavior

| Mode / 模式 | Services / 服务操作 | Scheduled Tasks / 计划任务 |
|---|---|---|
| `enable=False` (Disable / 禁用) | wuauserv/UsoSvc/BITS/WaaSMedicSvc → **Disabled** → **Stop** | `schtasks /disable` |
| `enable=True` (Restore / 恢复) | Startup type → **Manual** → **Start** | `schtasks /enable` |

Only these four core services are touched — other system services are unaffected.

---

## 典型使用场景 / Examples

```bash
# Microsoft Store not working / 微软商店打不开
curl -X POST http://127.0.0.1:8000/api/chat \
  -H "Content-Type: application/json" \
  -d '{"message":"微软商店一直转圈打不开，帮我修复"}'

# Completely disable automatic updates / 彻底关掉自动更新
curl -X POST http://127.0.0.1:8000/api/chat \
  -H "Content-Type: application/json" \
  -d '{"message":"Windows 自动更新太烦了，彻底关掉"}'

# Check current status first / 先看看状态
curl -X POST http://127.0.0.1:8000/api/chat \
  -H "Content-Type: application/json" \
  -d '{"message":"检查一下 Windows Update 相关服务现在是什么状态"}'
```

---

## 环境变量参考 / Environment Variables

| Variable / 变量 | Required / 必填 | Default / 默认值 | Description / 说明 |
|---|---|---|---|
| `OPENAI_API_KEY` | **Yes** | — | LLM API key; use any non-empty value for local models |
| `OPENAI_BASE_URL` | No | `https://api.openai.com/v1` | API endpoint; supports Ollama, vLLM, proxies |
| `MODEL_NAME` | No | `gpt-4o-mini` | Model name, e.g. `gpt-4o`, `qwen2.5`, `llama3` |

Edit `.env` directly — it's loaded automatically at startup. No need to `set` env vars every time.

---

## 技术栈 / Tech Stack

| Layer / 层 | Choice / 选型 |
|---|---|
| Web Framework | FastAPI |
| LLM Orchestration | LangChain (`create_tool_calling_agent` + `AgentExecutor`) |
| LLM Backend | ChatOpenAI (any OpenAI-format compatible API) |
| System Calls | `pywin32` (Service Control Manager) + `subprocess` (schtasks) |
| Config Management | `python-dotenv` |

---

## 许可证 / License

MIT
