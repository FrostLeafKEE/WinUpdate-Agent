# WinUpdate Agent / WinUpdate 智能助手

**LLM-powered Windows Update governance** — control Windows Update with natural language.<br>
**LLM 驱动的 Windows Update 智能治理** — 一句人话，搞定 Windows 更新开关。

> ⚠️ **Disabling Windows Update WILL break Microsoft Store.** The four services this tool manages are shared infrastructure — `enable=False` kills the Store too. See details below.
>
> ⚠️ **禁用 Windows 自动更新会导致微软应用商店也无法使用。** 四个服务是共用基础设施，`enable=False` 后商店同步失效。详见下文。

---

<details open>
<summary><b>🇨🇳 中文</b></summary>

---

## 解决的痛点

Windows 更新机制有时会"抽风"：

- 微软商店（Microsoft Store）突然打不开，报错 `0x80070422` 或一直转圈
- 系统自动更新在你开会 / 打游戏时弹出重启倒计时
- 网上搜到的"禁用更新"教程要求你手动折腾服务、注册表、计划任务，**极易误操作**

这些问题的根因通常是 **WUB (Windows Update Blocker)** 机制——某个服务或计划任务被意外禁用，导致连锁反应，商店和更新双双瘫痪。

WinUpdate Agent 把这一切封装成一个 **LLM Agent**。你用自然语言告诉它你想干嘛，它自己判断该启用还是禁用哪些服务，自动执行，然后告诉你每一步的结果。

---

## ⚠️ 禁用更新的副作用

**Windows Update 和微软应用商店共享同一套底层服务**（`wuauserv`、`UsoSvc`、`BITS`、`WaaSMedicSvc`）。

当你调用 `windows_update_control(enable=False)` 彻底禁用更新时：

- ❌ 微软商店将无法下载或更新应用
- ❌ 部分 UWP 应用可能无法正常运行
- ❌ 系统将不再接收安全补丁

**这是 Windows 系统设计使然，并非本工具的 Bug。** 如需恢复商店功能，重新执行 `windows_update_control(enable=True)` 即可。

---

## 工作原理

```
你说："我想用应用商店，帮我解开限制"
        │
        ▼
   FastAPI POST /api/chat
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

核心工具 `windows_update_control` 对标 **WUB (Windows Update Blocker)** 的彻底性——不仅关服务，还处理计划任务，防止 Windows 自己偷偷改回来。

---

## 项目结构

```
WinUpdate Agent/
├── main.py             # FastAPI 入口，Agent 编排
├── tools.py            # LangChain @tool 定义
├── requirements.txt
├── .env.example        # 环境变量模板（可安全提交）
├── .gitignore
└── README.md
```

---

## 快速开始

### 环境要求

- **Windows 10 / 11**（依赖 `pywin32` + `schtasks`）
- Python 3.10+
- OpenAI-compatible API Key（官方 / 中转 / 本地 Ollama / vLLM 均可）

### 1. 克隆并安装依赖

```bash
git clone https://github.com/FrostLeafKEE/WinUpdate-Agent.git
cd "WinUpdate Agent"

python -m venv venv
venv\Scripts\activate

pip install -r requirements.txt
```

### 2. 配置 API Key

```bash
copy .env.example .env
```

编辑 `.env`，填入真实 Key：

```ini
OPENAI_API_KEY=sk-your-real-key-here
```

> 使用本地模型（Ollama/vLLM）？设置 `OPENAI_BASE_URL` 指向本地地址，`OPENAI_API_KEY` 填任意非空值即可。

### 3. 启动

> ### ⚠️ 必须以管理员身份运行
>
> 本程序需要修改 Windows 服务的启动类型并启停服务。不以管理员身份运行时，所有操作都会因权限不足而失败。
>
> `Win+X` → 终端(管理员) / PowerShell(管理员)

```bash
cd "WinUpdate Agent"
venv\Scripts\activate
python main.py
```

启动成功：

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

**请求：**

```json
{
  "message": "我想用应用商店，帮我解开限制"
}
```

**响应：**

```json
{
  "success": true,
  "reply": "好的，我来帮你恢复 Windows Update 相关服务…",
  "tools_used": ["windows_update_control"],
  "thinking": [
    {
      "step": 1,
      "phase": "reasoning",
      "detail": "决定调用工具: windows_update_control\n参数: {'enable': True}…"
    },
    {
      "step": 1,
      "phase": "tool_result",
      "detail": "工具返回: …"
    }
  ]
}
```

| 字段 | 说明 |
|---|---|
| `success` | 请求是否成功处理 |
| `reply` | Agent 的最终自然语言回复 |
| `tools_used` | 本次实际调用的工具名列表 |
| `thinking` | 完整思考链路：`reasoning` = LLM 推理决策，`tool_result` = 工具执行结果 |

### `GET /health` — 健康检查

```json
{
  "status": "ok",
  "model": "gpt-4o-mini",
  "tools_available": ["windows_update_control", "list_services", "get_service_status", "check_windows_update_services"]
}
```

### `GET /tools` — 工具列表

返回所有已注册工具及其描述。

---

## 内置工具

| 工具名 | 功能 | 参数 |
|---|---|---|
| `windows_update_control` | **核心**：一键禁用/启用 WU 四大服务 + 计划任务 | `enable: bool` |
| `check_windows_update_services` | 批量检查四大服务当前状态 | — |
| `get_service_status` | 查询单个服务详情 | `service_name: str` |
| `list_services` | 枚举/搜索 Windows 服务 | `keyword?: str` |

### `windows_update_control` 做了什么

| 模式 | 服务操作 | 计划任务 |
|---|---|---|
| `enable=False`（禁用） | wuauserv/UsoSvc/BITS/WaaSMedicSvc → **禁用** → **停止** | `schtasks /disable` |
| `enable=True`（恢复） | 启动类型恢复为**手动** → **启动** | `schtasks /enable` |

仅操作这四个核心服务，不误伤其他系统服务。

---

## 使用示例

```bash
# 微软商店打不开
curl -X POST http://127.0.0.1:8000/api/chat \
  -H "Content-Type: application/json" \
  -d '{"message":"微软商店一直转圈打不开，帮我修复"}'

# 彻底关掉自动更新
curl -X POST http://127.0.0.1:8000/api/chat \
  -H "Content-Type: application/json" \
  -d '{"message":"Windows 自动更新太烦了，彻底关掉"}'

# 先看看当前状态
curl -X POST http://127.0.0.1:8000/api/chat \
  -H "Content-Type: application/json" \
  -d '{"message":"检查一下 Windows Update 相关服务现在是什么状态"}'
```

---

## 环境变量

| 变量 | 必填 | 默认值 | 说明 |
|---|---|---|---|
| `OPENAI_API_KEY` | **是** | — | LLM API Key；本地模型可填任意值 |
| `OPENAI_BASE_URL` | 否 | `https://api.openai.com/v1` | API 地址，支持 Ollama/vLLM/中转 |
| `MODEL_NAME` | 否 | `gpt-4o-mini` | 模型名，如 `gpt-4o`、`qwen2.5`、`llama3` |

编辑 `.env` 即可，启动时自动加载。

---

## 技术栈

| 层 | 选型 |
|---|---|
| Web 框架 | FastAPI |
| LLM 编排 | LangChain (`create_tool_calling_agent` + `AgentExecutor`) |
| LLM 后端 | ChatOpenAI（兼容所有 OpenAI-format API） |
| 系统调用 | `pywin32` + `subprocess` (schtasks) |
| 配置管理 | `python-dotenv` |

---

## 许可证

MIT

</details>

<details>
<summary><b>🇺🇸 English</b></summary>

---

## The Problem

Windows Update can be a headache:

- Microsoft Store suddenly stops working (error `0x80070422`), or gets stuck loading
- Automatic updates force a reboot countdown during meetings or gaming sessions
- Online "disable updates" tutorials tell you to manually fiddle with services, registry, and Task Scheduler — **one wrong click and things break worse**

The root cause is often the **WUB (Windows Update Blocker)** pattern — a service or scheduled task gets disabled by accident, triggering a chain reaction that kills both the Store and Windows Update.

WinUpdate Agent wraps all of this into an **LLM Agent**. Tell it what you want in plain language, and it decides which services to enable or disable, executes the changes, and reports back every step.

---

## ⚠️ Side Effect of Disabling Updates

**Windows Update and Microsoft Store share the same underlying services** (`wuauserv`, `UsoSvc`, `BITS`, `WaaSMedicSvc`).

When you call `windows_update_control(enable=False)` to fully disable updates:

- ❌ Microsoft Store will be unable to download or update apps
- ❌ Some UWP apps may stop functioning correctly
- ❌ The system will no longer receive security patches

**This is by design in Windows — not a bug in this tool.** To restore Store functionality, run `windows_update_control(enable=True)`.

---

## How It Works

```
You say: "I want to use Microsoft Store, unlock it for me"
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

## Project Structure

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

## Quick Start

### Requirements

- **Windows 10 / 11** (uses `pywin32` + `schtasks`)
- Python 3.10+
- An OpenAI-compatible API key (official, proxy, or local Ollama/vLLM)

### 1. Clone & Install

```bash
git clone https://github.com/FrostLeafKEE/WinUpdate-Agent.git
cd "WinUpdate Agent"

python -m venv venv
venv\Scripts\activate        # Windows

pip install -r requirements.txt
```

### 2. Configure API Key

```bash
copy .env.example .env      # Windows
```

Edit `.env`:

```ini
OPENAI_API_KEY=sk-your-real-key-here
```

> Using a local model (Ollama/vLLM)? Set `OPENAI_BASE_URL` to your local endpoint — `OPENAI_API_KEY` can be any non-empty value.

### 3. Launch

> ### ⚠️ MUST run as Administrator
>
> This program modifies Windows service startup types and starts/stops services via the Service Control Manager. Without admin privileges, every operation will fail.
>
> `Win+X` → Terminal (Admin) / PowerShell (Admin)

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
  LLM Model: gpt-4o-mini
  Tools loaded: 4

  Visit:
    http://127.0.0.1:8000/docs          — Swagger UI
    http://127.0.0.1:8000/api/chat      — Chat endpoint (POST)
==========================================================
```

---

## API Reference

### `POST /api/chat` — Chat

**Request:**

```json
{
  "message": "Microsoft Store won't open, fix it for me"
}
```

**Response:**

```json
{
  "success": true,
  "reply": "I'll restore your Windows Update services now…",
  "tools_used": ["windows_update_control"],
  "thinking": [
    {
      "step": 1,
      "phase": "reasoning",
      "detail": "Decided to call: windows_update_control\nParams: {'enable': True}…"
    },
    {
      "step": 1,
      "phase": "tool_result",
      "detail": "Tool returned: …"
    }
  ]
}
```

| Field | Description |
|---|---|
| `success` | Whether the request was handled successfully |
| `reply` | Agent's final natural-language response |
| `tools_used` | Names of tools called during this request |
| `thinking` | Full reasoning chain: `reasoning` = LLM decision, `tool_result` = tool output |

### `GET /health` — Health Check

```json
{
  "status": "ok",
  "model": "gpt-4o-mini",
  "tools_available": ["windows_update_control", "list_services", "get_service_status", "check_windows_update_services"]
}
```

### `GET /tools` — Tool List

Returns all registered tools with descriptions.

---

## Built-in Tools

| Tool | Function | Parameters |
|---|---|---|
| `windows_update_control` | **Core**: one-click disable/enable 4 WU services + scheduled tasks | `enable: bool` |
| `check_windows_update_services` | Batch check status of all 4 WU services | — |
| `get_service_status` | Query a single service's details | `service_name: str` |
| `list_services` | Enumerate/search Windows services | `keyword?: str` |

### `windows_update_control` Behavior

| Mode | Services | Scheduled Tasks |
|---|---|---|
| `enable=False` (Disable) | wuauserv/UsoSvc/BITS/WaaSMedicSvc → **Disabled** → **Stop** | `schtasks /disable` |
| `enable=True` (Restore) | Startup type → **Manual** → **Start** | `schtasks /enable` |

Only these four core services are touched — other system services are unaffected.

---

## Examples

```bash
# Microsoft Store not working
curl -X POST http://127.0.0.1:8000/api/chat \
  -H "Content-Type: application/json" \
  -d '{"message":"Microsoft Store is stuck loading, fix it"}'

# Completely disable automatic updates
curl -X POST http://127.0.0.1:8000/api/chat \
  -H "Content-Type: application/json" \
  -d '{"message":"Disable Windows Update completely"}'

# Check current status first
curl -X POST http://127.0.0.1:8000/api/chat \
  -H "Content-Type: application/json" \
  -d '{"message":"Check the status of all Windows Update services"}'
```

---

## Environment Variables

| Variable | Required | Default | Description |
|---|---|---|---|
| `OPENAI_API_KEY` | **Yes** | — | LLM API key; use any value for local models |
| `OPENAI_BASE_URL` | No | `https://api.openai.com/v1` | API endpoint; Ollama/vLLM/proxy supported |
| `MODEL_NAME` | No | `gpt-4o-mini` | Model, e.g. `gpt-4o`, `qwen2.5`, `llama3` |

Edit `.env` directly — loaded automatically at startup.

---

## Tech Stack

| Layer | Choice |
|---|---|
| Web Framework | FastAPI |
| LLM Orchestration | LangChain (`create_tool_calling_agent` + `AgentExecutor`) |
| LLM Backend | ChatOpenAI (any OpenAI-format API) |
| System Calls | `pywin32` + `subprocess` (schtasks) |
| Config Management | `python-dotenv` |

---

## License

MIT

</details>
