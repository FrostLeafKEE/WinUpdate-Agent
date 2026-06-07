# WinUpdate Agent / WinUpdate 智能助手

**LLM 驱动的 Windows Update 智能治理助手** — 一句人话，搞定 Windows 更新开关。

[🇺🇸 English](./README.md)

> ⚠️ **使用 `action="disable"` 彻底禁用会导致微软应用商店也无法使用。** 推荐使用 `action="pause"` 安全暂停自动更新——商店照常可用。这是 Windows 系统设计使然，并非程序 Bug。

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

本工具提供三种模式，按需选择：

### `action="pause"` — 安全暂停 ✅（推荐）
- 停止服务但保持**手动**启动类型
- 微软商店**仍然可用**——商店可以按需启动服务
- 禁用计划任务 + 设置 `NoAutoUpdate=1` 策略键
- 重启后不会自动更新

### `action="disable"` — 彻底禁用 ⚠️
- 将服务设为**禁用**（任何程序都无法启动）
- ❌ 微软商店将无法下载或更新应用
- ❌ 部分 UWP 应用（Xbox、OneDrive 等）可能无法正常运行
- ❌ 系统将不再接收安全补丁

### `action="enable"` — 恢复更新 ✅
- 将服务恢复到修改前的原始启动类型
- 启用计划任务 + 删除 `NoAutoUpdate` 策略键
- 验证所有服务状态恢复正常

**不想破坏商店又想暂停更新？请一律使用 `action="pause"`。**

---

## 工作原理

```
你说："暂停 Windows 自动更新，但我还需要用商店"
        │
        ▼
   FastAPI POST /api/chat
        │
        ▼
   ChatOpenAI (GPT-4o-mini / 任何兼容 API)
        │  理解意图 → 决定安全暂停（而非彻底禁用！）
        ▼
   AgentExecutor 调用 windows_update_control(action="pause")
        │
        ├─ 备份服务原始状态
        ├─ 停止四大服务（保持手动启动类型——商店仍可用！）
        ├─ 禁用计划任务
        ├─ 设置 NoAutoUpdate=1 注册表策略
        └─ 验证所有服务处于预期状态
        │
        ▼
   返回每一步的操作结果 + Agent 的自然语言解释
```

核心工具 `windows_update_control` 对标 **WUB (Windows Update Blocker)** 的彻底性，同时增加了安全保护——不仅关服务、处理计划任务，还操作注册表策略并验证状态，防止 Windows 自己偷偷改回来或留下损坏的系统状态。

---

## 项目结构

```
WinUpdate Agent/
├── main.py             # FastAPI 入口，Agent 编排
├── tools.py            # LangChain @tool 定义
├── requirements.txt
├── .env.example        # 环境变量模板（可安全提交）
├── .gitignore
├── README.md           # 英文文档
└── README_zh.md        # 中文文档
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
      "detail": "决定调用工具: windows_update_control\n参数: {'action': 'enable'}…"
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
| `windows_update_control` | **核心**：暂停/禁用/恢复 WU 服务 + 计划任务 + 注册表 | `action: str`（"pause"/"disable"/"enable"） |
| `check_windows_update_services` | 批量检查四大服务当前状态 | — |
| `get_service_status` | 查询单个服务详情 | `service_name: str` |
| `list_services` | 枚举/搜索 Windows 服务 | `keyword?: str` |

### `windows_update_control` 做了什么

| 模式 | 服务操作 | 计划任务 | 注册表 | 商店 |
|---|---|---|---|---|
| `action="pause"` | → **手动** → **停止** | `schtasks /disable` | `NoAutoUpdate=1` | ✅ 可用 |
| `action="disable"` | → **禁用** → **停止** | `schtasks /disable` | `NoAutoUpdate=1` | ❌ 不可用 |
| `action="enable"` | → **原始类型** → **启动** | `schtasks /enable` | 删除 `NoAutoUpdate` | ✅ 可用 |

所有模式执行后均进行状态验证。仅操作这四个核心服务，不误伤其他系统服务。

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
