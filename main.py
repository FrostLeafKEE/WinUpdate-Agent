"""
WinUpdate Agent — 基于 FastAPI + LangChain 的 Windows 系统治理 Agent。

暴露 REST API，通过 ChatOpenAI（支持本地/中转 API）驱动 Agent，
自动调用 windows_update_control 等工具来管理 Windows Update 服务。
"""

from __future__ import annotations

import os
import sys
from contextlib import asynccontextmanager

from dotenv import load_dotenv

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from langchain_openai import ChatOpenAI
from langchain.agents import AgentExecutor, create_tool_calling_agent
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_core.agents import AgentAction

# ---------------------------------------------------------------------------
# 显式导入工具 — 便于 IDE 补全和类型检查
# ---------------------------------------------------------------------------
from tools import (
    TOOLS,
    windows_update_control,
    list_services,
    get_service_status,
    check_windows_update_services,
)

# ============================================================================
# 配置 — 通过 .env 文件或环境变量加载，绝不硬编码任何密钥
# ============================================================================
#
# 加载优先级：系统环境变量 > .env 文件
# .env 文件应放在项目根目录，格式参考 .env.example
#
load_dotenv(override=False)

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
OPENAI_BASE_URL = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
MODEL_NAME = os.getenv("MODEL_NAME", "gpt-4o-mini")

# 启动时校验：API Key 未设置则立即拒绝启动
if not OPENAI_API_KEY:
    print("=" * 56)
    print("  ⛔ 致命错误：未设置 OPENAI_API_KEY")
    print("=" * 56)
    print("  请通过以下任一方式配置：")
    print("")
    print("  方式一（推荐）：复制 .env.example → .env，填入真实 Key")
    print("    cp .env.example .env")
    print("    notepad .env         # Windows")
    print("    nano .env            # Linux/macOS")
    print("")
    print("  方式二：设置系统环境变量")
    print("    Windows:  set OPENAI_API_KEY=sk-your-real-key")
    print("    Linux:    export OPENAI_API_KEY=sk-your-real-key")
    print("=" * 56)
    sys.exit(1)


# ============================================================================
# LLM 大脑 — 兼容所有 OpenAI-compatible API
# ============================================================================

llm = ChatOpenAI(
    api_key=OPENAI_API_KEY,
    base_url=OPENAI_BASE_URL,
    model=MODEL_NAME,
    temperature=0,
)

# ============================================================================
# System Prompt — Windows 运维专家人设
# ============================================================================

SYSTEM_PROMPT = (
    "你是一个精通 Windows 系统的 AI 运维专家。"
    "如果用户抱怨微软商店无法使用、系统无法更新、或者想要彻底关掉更新，"
    "请理解其意图并调用 windows_update_control 工具。\n\n"
    "你的工具箱：\n"
    "- windows_update_control(action: str)：控制 Windows Update 状态\n"
    "  · action=\"pause\" — 安全暂停自动更新（停止服务但保留商店功能）\n"
    "  · action=\"enable\" — 完全恢复 Windows Update\n"
    "  · action=\"disable\" — 彻底禁用（阻断一切更新，商店也将不可用）\n"
    "- list_services(keyword?: str)：列出/搜索 Windows 服务\n"
    "- get_service_status(service_name: str)：查询单个服务的详细状态\n"
    "- check_windows_update_services()：批量检查 WU 四大服务当前状态\n\n"
    "决策指南：\n"
    "- 用户询问状态 → 先用 check_windows_update_services 或 get_service_status 探查\n"
    "- 用户想暂停更新 / 临时关闭 / 不让自动更新但还需要用商店 → windows_update_control(action=\"pause\")\n"
    "- 用户想彻底禁用 / 永不开更新 / 保持现状不被干扰 → windows_update_control(action=\"disable\")\n"
    "- 用户想恢复更新 / 使用微软商店 / 解除更新限制 → windows_update_control(action=\"enable\")\n"
    "- 用户只是问某个服务是什么 → 用 list_services 搜索，然后 get_service_status\n\n"
    "规则：\n"
    "- 调用任何会改变系统状态的工具之前，先用中文向用户解释你要做什么以及为什么。\n"
    "- 工具执行结果包含详细的成功/失败信息，请如实转述给用户。\n"
    "- 全程使用中文进行交流。"
)

# ============================================================================
# Prompt 模板 & Agent 编排
# ============================================================================

prompt = ChatPromptTemplate.from_messages([
    ("system", SYSTEM_PROMPT),
    MessagesPlaceholder(variable_name="chat_history", optional=True),
    ("human", "{input}"),
    MessagesPlaceholder(variable_name="agent_scratchpad"),
])

agent = create_tool_calling_agent(llm, TOOLS, prompt)

agent_executor = AgentExecutor(
    agent=agent,
    tools=TOOLS,
    verbose=True,
    handle_parsing_errors=True,
    max_iterations=10,
    return_intermediate_steps=True,
)

# ============================================================================
# FastAPI 应用
# ============================================================================

@asynccontextmanager
async def lifespan(app: FastAPI):
    print(f"[WinUpdate Agent] ✓ 模型: {MODEL_NAME}")
    print(f"[WinUpdate Agent] ✓ 工具: {[t.name for t in TOOLS]}")
    print("[WinUpdate Agent] 就绪，等待请求…")
    yield
    print("[WinUpdate Agent] 正在关闭…")

app = FastAPI(
    title="WinUpdate Agent",
    description="Windows 系统治理 Agent — 自然语言控制 Windows Update",
    version="0.1.0",
    lifespan=lifespan,
)

# ============================================================================
# 请求 / 响应模型
# ============================================================================

class ChatRequest(BaseModel):
    message: str = Field(
        description="用户发送的原生一句话，例如：'我想用应用商店，帮我解开限制'",
        examples=[
            "我想用应用商店，帮我解开限制",
            "Windows 自动更新太烦了，帮我彻底关掉",
            "检查一下 Windows Update 相关服务的状态",
        ],
    )


class ThoughtStep(BaseModel):
    """Agent 思考过程中的单步记录。"""
    step: int = Field(description="步骤序号（从 1 开始）")
    phase: str = Field(description="阶段类型: reasoning | tool_call | tool_result")
    detail: str = Field(description="该步骤的详细内容")


class ChatResponse(BaseModel):
    success: bool = Field(description="请求是否成功处理")
    reply: str = Field(description="Agent 的最终回复（自然语言）")
    thinking: list[ThoughtStep] = Field(
        default_factory=list,
        description="Agent 的完整思考过程，包括推理、工具调用和工具返回",
    )
    tools_used: list[str] = Field(
        default_factory=list,
        description="本次对话中实际调用的工具名称列表",
    )


# ============================================================================
# 辅助：解析 intermediate_steps 为思考过程
# ============================================================================

def _extract_thinking(intermediate_steps: list) -> list[ThoughtStep]:
    """
    将 AgentExecutor 的 intermediate_steps 转换为前端友好的思考过程列表。

    intermediate_steps 的结构：
        [(AgentAction, str), (AgentAction, str), ...]

    每个元组中：
        AgentAction.log  → LLM 在调用工具前的推理文本（含 tool_calling XML）
        AgentAction.tool → 工具名称
        AgentAction.tool_input → 工具入参
        str              → 工具返回的观测文本
    """
    thoughts: list[ThoughtStep] = []
    step_idx = 0

    for item in intermediate_steps:
        if not isinstance(item, (list, tuple)) or len(item) < 2:
            continue

        action, observation = item[0], item[1]

        # 确保 action 是 AgentAction 类型
        if not isinstance(action, AgentAction):
            continue

        step_idx += 1

        # --- 推理阶段：LLM 决定调用哪个工具 ---
        reasoning = action.log.strip() if action.log else "（无推理记录）"
        # 截掉过长的 reasoning 以避免撑爆响应（AgentAction.log 可能包含完整的 tool 调用 XML）
        if len(reasoning) > 2000:
            reasoning = reasoning[:2000] + "\n…（推理内容过长，已截断）"

        thoughts.append(ThoughtStep(
            step=step_idx,
            phase="reasoning",
            detail=f"决定调用工具: {action.tool}\n参数: {action.tool_input}\n\n{reasoning}",
        ))

        # --- 工具执行阶段 ---
        obs_text = str(observation).strip() if observation else "（工具无返回内容）"
        if len(obs_text) > 3000:
            obs_text = obs_text[:3000] + "\n…（工具返回内容过长，已截断）"

        thoughts.append(ThoughtStep(
            step=step_idx,
            phase="tool_result",
            detail=f"工具 {action.tool} 返回:\n{obs_text}",
        ))

    return thoughts


# ============================================================================
# API 路由
# ============================================================================

@app.get("/health", tags=["系统"])
async def health_check():
    """健康检查。"""
    return {
        "status": "ok",
        "model": MODEL_NAME,
        "tools_available": [t.name for t in TOOLS],
    }


@app.get("/tools", tags=["系统"])
async def list_tools_info():
    """列出所有已注册的工具及其用途。"""
    return {
        "count": len(TOOLS),
        "tools": [
            {"name": t.name, "description": t.description}
            for t in TOOLS
        ],
    }


@app.post("/api/chat", response_model=ChatResponse, tags=["对话"])
async def api_chat(req: ChatRequest):
    """
    核心对话接口。

    接收用户的自然语言消息（如『我想用应用商店，帮我解开限制』），
    Agent 理解意图后自动调用 Windows 治理工具，最终返回回复和完整思考过程。
    """
    try:
        result = await agent_executor.ainvoke({"input": req.message})
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Agent 执行失败: {str(exc)}",
        )

    # --- 提取思考过程 ---
    raw_steps = result.get("intermediate_steps", [])
    thinking = _extract_thinking(raw_steps)

    # --- 提取使用的工具名 ---
    tools_used: list[str] = []
    for item in raw_steps:
        if isinstance(item, (list, tuple)) and len(item) >= 1:
            action = item[0]
            if isinstance(action, AgentAction):
                tools_used.append(action.tool)

    # --- 最终回复 ---
    reply = result.get("output", "（Agent 未返回内容）")

    return ChatResponse(
        success=True,
        reply=reply,
        thinking=thinking,
        tools_used=tools_used,
    )


# ============================================================================
# 入口
# ============================================================================
if __name__ == "__main__":
    import uvicorn

    print("=" * 56)
    print("  WinUpdate Agent — Windows 系统治理服务")
    print("=" * 56)
    print(f"  LLM 模型: {MODEL_NAME}")
    print(f"  已加载 {len(TOOLS)} 个工具")
    print()
    print("  启动后访问:")
    print("    http://127.0.0.1:8000/docs          — Swagger UI")
    print("    http://127.0.0.1:8000/api/chat      — 对话接口 (POST)")
    print("=" * 56)

    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)
