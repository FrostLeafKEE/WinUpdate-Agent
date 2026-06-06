"""
WinUpdate Agent — Windows 服务与计划任务治理工具。

基于 langchain_core.tools 的 @tool 装饰器构建，核心工具为
windows_update_control，可一键禁用/启用 Windows Update 相关服务及计划任务。
"""

from __future__ import annotations

import subprocess
from typing import Optional, List

import win32con
import win32security
import win32service
import win32serviceutil
from langchain_core.tools import tool


# ============================================================================
# 常量定义
# ============================================================================

# --- Windows Update 四大核心服务及其默认配置 ---
WU_SERVICES = {
    "wuauserv": {
        "display": "Windows Update",
        "default_start_type": win32service.SERVICE_DEMAND_START,  # 手动
        "description": "主 Windows Update 服务",
    },
    "UsoSvc": {
        "display": "Update Orchestrator Service",
        "default_start_type": win32service.SERVICE_DEMAND_START,  # 手动
        "description": "更新编排器，协调下载和安装",
    },
    "BITS": {
        "display": "Background Intelligent Transfer Service",
        "default_start_type": win32service.SERVICE_DEMAND_START,  # 手动
        "description": "后台智能传输，负责下载更新文件",
    },
    "WaaSMedicSvc": {
        "display": "Windows Update Medic Service",
        "default_start_type": win32service.SERVICE_DEMAND_START,  # 手动
        "description": "Windows Update 修复服务（WaaS 医疗兵）",
    },
}

# --- Windows Update 相关计划任务路径 ---
WU_SCHEDULED_TASKS = [
    r"\Microsoft\Windows\WindowsUpdate\Scheduled Start",
    r"\Microsoft\Windows\WindowsUpdate\Scheduled Start With Network",
    r"\Microsoft\Windows\WindowsUpdate\sih",
    r"\Microsoft\Windows\WindowsUpdate\sihboot",
]

START_TYPE_NAMES = {
    win32service.SERVICE_AUTO_START: "自动 (Automatic)",
    win32service.SERVICE_DEMAND_START: "手动 (Manual)",
    win32service.SERVICE_DISABLED: "禁用 (Disabled)",
    win32service.SERVICE_BOOT_START: "引导 (Boot)",
    win32service.SERVICE_SYSTEM_START: "系统 (System)",
}


# ============================================================================
# 内部辅助函数
# ============================================================================

def _is_admin() -> bool:
    """检测当前进程是否以管理员权限运行。"""
    try:
        return bool(
            win32security.IsWellKnownSid(
                win32security.CreateWellKnownSid(win32security.WinBuiltinAdministratorsSid, None),
                win32security.CheckTokenMembership(None, win32security.OpenProcessToken(
                    win32con.GetCurrentProcess(),
                    win32security.TOKEN_QUERY | win32security.TOKEN_DUPLICATE,
                )),
            )
        )
    except Exception:
        return False


def _set_service_start_type(service_name: str, start_type: int) -> None:
    """
    修改指定 Windows 服务的启动类型。

    参数
    ----
    service_name : str
        服务短名称。
    start_type : int
        win32service 启动类型常量（SERVICE_DISABLED / SERVICE_DEMAND_START / SERVICE_AUTO_START）。

    异常
    ----
    PermissionError
        当进程没有管理员权限时抛出。
    OSError
        当服务不存在或操作失败时抛出。
    """
    scm_handle = None
    svc_handle = None
    try:
        scm_handle = win32service.OpenSCManager(
            None, None, win32service.SC_MANAGER_ALL_ACCESS
        )
        svc_handle = win32service.OpenService(
            scm_handle, service_name, win32service.SERVICE_ALL_ACCESS
        )
        win32service.ChangeServiceConfig(
            svc_handle,
            win32service.SERVICE_NO_CHANGE,   # 不改服务类型
            start_type,                        # 目标启动类型
            win32service.SERVICE_NO_CHANGE,   # 不改错误控制
            None,  # binary path
            None,  # load order group
            None,  # tag id
            None,  # dependencies
            None,  # service start name
            None,  # password
            None,  # display name
        )
    except Exception as exc:
        error_code = getattr(exc, "winerror", 0)
        if error_code == 5:  # ERROR_ACCESS_DENIED
            raise PermissionError(
                f"拒绝访问：修改服务 '{service_name}' 需要管理员权限。"
                "请右键以管理员身份运行此程序。"
            ) from exc
        if error_code == 1060:  # ERROR_SERVICE_DOES_NOT_EXIST
            raise OSError(f"服务 '{service_name}' 不存在，请检查服务名称是否正确。") from exc
        raise OSError(f"修改服务 '{service_name}' 启动类型失败: {exc}") from exc
    finally:
        if svc_handle:
            win32service.CloseServiceHandle(svc_handle)
        if scm_handle:
            win32service.CloseServiceHandle(scm_handle)


def _get_service_info(service_name: str) -> dict:
    """查询单个服务的状态（内部辅助）。"""
    try:
        status = win32serviceutil.QueryServiceStatus(service_name)
        config = win32serviceutil.QueryServiceConfig(service_name)
        return {
            "service_name": service_name,
            "display_name": config[1],
            "state": status[1],
            "state_name": {
                win32service.SERVICE_RUNNING: "Running",
                win32service.SERVICE_STOPPED: "Stopped",
                win32service.SERVICE_START_PENDING: "Start Pending",
                win32service.SERVICE_STOP_PENDING: "Stop Pending",
                win32service.SERVICE_PAUSED: "Paused",
            }.get(status[1], f"Unknown({status[1]})"),
            "start_type": config[2],
            "start_type_name": START_TYPE_NAMES.get(config[2], f"Unknown({config[2]})"),
            "exists": True,
        }
    except Exception:
        return {"service_name": service_name, "exists": False}


def _control_scheduled_tasks(disable: bool) -> list[dict]:
    """
    通过 schtasks 命令控制 Windows Update 计划任务。

    参数
    ----
    disable : bool
        True  → 禁用所有 WU 计划任务。
        False → 启用所有 WU 计划任务。

    返回
    ----
    list[dict] : 每个任务的操作结果。
    """
    action = "/disable" if disable else "/enable"
    action_cn = "禁用" if disable else "启用"
    results: list[dict] = []

    for task_path in WU_SCHEDULED_TASKS:
        try:
            result = subprocess.run(
                ["schtasks", "/change", "/tn", task_path, action],
                capture_output=True,
                text=True,
                timeout=30,
            )
            success = result.returncode == 0
            msg = result.stdout.strip() if success else result.stderr.strip()
            results.append({
                "task": task_path,
                "success": success,
                "message": msg,
            })

            # 如果任务不存在，schtasks 仍会以非零退出码返回
            if "ERROR" in result.stderr.upper() and "不存在" in result.stderr:
                results[-1]["message"] = f"任务不存在，跳过（{result.stderr.strip()}）"
                results[-1]["success"] = True  # 不存在不视为失败

        except subprocess.TimeoutExpired:
            results.append({
                "task": task_path,
                "success": False,
                "message": "命令超时（30 秒）",
            })
        except FileNotFoundError:
            results.append({
                "task": task_path,
                "success": False,
                "message": "schtasks.exe 未找到 — 可能不是 Windows 系统或 PATH 异常",
            })
        except Exception as exc:
            results.append({
                "task": task_path,
                "success": False,
                "message": f"未预期的错误: {exc}",
            })

    return results


def _format_task_results(results: list[dict]) -> str:
    """将计划任务操作结果格式化为可读字符串。"""
    lines = []
    for r in results:
        icon = "✅" if r["success"] else "❌"
        lines.append(f"  {icon} {r['task']}")
        if r["message"]:
            lines.append(f"        {r['message'][:120]}")
    return "\n".join(lines)


# ============================================================================
# @tool 装饰器 — 核心工具
# ============================================================================

@tool
def windows_update_control(enable: bool) -> str:
    """
    一键禁用或启用 Windows Update 相关服务及计划任务。

    当 enable=False（禁用更新）时：
      1. 将 wuauserv / UsoSvc / BITS / WaaSMedicSvc 四个服务的启动类型设为"禁用"
      2. 强行停止这些服务
      3. 禁用 Microsoft\\Windows\\WindowsUpdate\\ 下的计划任务

    当 enable=True（恢复更新）时：
      1. 将这四个服务的启动类型恢复为默认（手动）
      2. 启动这些服务
      3. 重新启用 Windows Update 计划任务

    参数
    ----
    enable : bool
        True  → 恢复 Windows Update（启用服务与任务）。
        False → 彻底禁用 Windows Update（停止服务并禁用任务）。

    返回
    ----
    str : 操作报告，逐项列出每个服务和任务的处理结果。
    """
    # --- 权限前置检查 ---
    if not _is_admin():
        return (
            "⛔ **权限不足**：修改 Windows 服务需要管理员权限。\n\n"
            "请按以下步骤操作：\n"
            "  1. 关闭当前程序\n"
            "  2. 右键点击终端 / IDE → 『以管理员身份运行』\n"
            "  3. 重新执行此操作\n\n"
            "（快捷方式：Win+X → 终端(管理员) 或 PowerShell(管理员)）"
        )

    mode_label = "启用 (恢复更新)" if enable else "禁用 (停止更新)"
    target_start_type = (
        win32service.SERVICE_DEMAND_START if enable else win32service.SERVICE_DISABLED
    )
    start_type_label = START_TYPE_NAMES.get(target_start_type, "未知")
    lines = [
        "=" * 56,
        f"  Windows Update 控制 — {mode_label}",
        f"  目标启动类型: {start_type_label}",
        "=" * 56,
        "",
    ]

    # === 阶段 1：服务控制 ===
    lines.append("── 服务操作 ──")
    svc_success_count = 0
    svc_total = len(WU_SERVICES)

    for svc_name, svc_meta in WU_SERVICES.items():
        display = svc_meta["display"]

        # Step A：修改启动类型
        try:
            _set_service_start_type(svc_name, target_start_type)
            type_label = START_TYPE_NAMES.get(target_start_type, "未知")
            lines.append(f"  ✅ [{svc_name}] 启动类型 → {type_label}")
            svc_success_count += 1
        except PermissionError as exc:
            lines.append(f"  ❌ [{svc_name}] {display} — 权限不足: {exc}")
            continue
        except OSError as exc:
            lines.append(f"  ❌ [{svc_name}] {display} — {exc}")
            continue

        # Step B：停止 / 启动服务
        try:
            if enable:
                win32serviceutil.StartService(svc_name)
                lines.append(f"     ↳ 已发送启动命令")
            else:
                info = _get_service_info(svc_name)
                if info.get("state") == win32service.SERVICE_STOPPED:
                    lines.append(f"     ↳ 服务已经处于停止状态，无需操作")
                else:
                    win32serviceutil.StopService(svc_name)
                    lines.append(f"     ↳ 已发送停止命令")
        except Exception as exc:
            error_code = getattr(exc, "winerror", 0)
            if error_code == 1056:  # 服务已在目标状态运行
                lines.append(f"     ↳ 服务已在目标状态")
            elif error_code == 1062:  # 服务尚未启动（尝试停止时）
                lines.append(f"     ↳ 服务未在运行")
            else:
                lines.append(f"     ⚠️ 服务状态切换警告: {exc}")

    lines.append(f"  服务操作完成: {svc_success_count}/{svc_total}")
    lines.append("")

    # === 阶段 2：计划任务控制 ===
    lines.append("── 计划任务操作 ──")
    lines.append(f"  正在{'禁用' if not enable else '启用'} Windows Update 计划任务…")
    lines.append("")

    task_disable_flag = not enable  # enable=True → disable=False，反之亦然
    task_results = _control_scheduled_tasks(disable=task_disable_flag)
    lines.append(_format_task_results(task_results))

    task_success = sum(1 for r in task_results if r["success"])
    lines.append(f"  任务操作完成: {task_success}/{len(task_results)}")
    lines.append("")

    # === 阶段 3：总结 ===
    lines.append("─" * 56)
    if enable:
        lines.append("  ✅ Windows Update 已尝试恢复。")
        lines.append("  ℹ️  如需使用微软应用商店，请确保网络连接正常。")
    else:
        lines.append("  🛑 Windows Update 已被禁用。")
        lines.append("  ⚠️  系统将不会自动下载或安装更新。")
        lines.append("  ⚠️  微软应用商店可能无法正常下载应用。")
        lines.append("  ℹ️  恢复方法：再次调用此工具并设置 enable=True。")
    lines.append("─" * 56)

    return "\n".join(lines)


# ============================================================================
# 辅助工具 — 方便 Agent 在操作前探查状态
# ============================================================================

@tool
def list_services(keyword: Optional[str] = None) -> str:
    """列出所有 Windows 服务及其运行状态，可按关键字过滤显示名称或服务名。"""
    try:
        scm = win32service.OpenSCManager(
            None, None, win32service.SC_MANAGER_ENUMERATE_SERVICE
        )
        services = win32service.EnumServicesStatus(scm)
        win32service.CloseServiceHandle(scm)
    except Exception as exc:
        return f"❌ 无法枚举服务: {exc}"

    state_names = {
        win32service.SERVICE_RUNNING: "Running",
        win32service.SERVICE_STOPPED: "Stopped",
        win32service.SERVICE_START_PENDING: "Start Pending",
        win32service.SERVICE_STOP_PENDING: "Stop Pending",
        win32service.SERVICE_PAUSED: "Paused",
    }

    matched: list[str] = []
    for svc in services:
        name, display = svc[1], svc[2]
        state = state_names.get(svc[3][1], f"State({svc[3][1]})")
        if keyword and keyword.lower() not in display.lower() and keyword.lower() not in name.lower():
            continue
        matched.append(f"  [{state}] {name} — {display}")

    if not matched:
        return f"没有匹配 '{keyword}' 的服务。" if keyword else "未找到任何服务。"

    header = f"共 {len(matched)} 项" + (f"（过滤: '{keyword}'）" if keyword else "")
    return header + "\n" + "\n".join(matched)


@tool
def get_service_status(service_name: str) -> str:
    """查询某个 Windows 服务的详细状态、显示名称和启动类型。需提供服务短名称。"""
    info = _get_service_info(service_name)
    if not info["exists"]:
        return f"❌ 服务 '{service_name}' 不存在或无法访问。"

    return (
        f"服务名称:   {info['service_name']}\n"
        f"显示名称:   {info['display_name']}\n"
        f"当前状态:   {info['state_name']}\n"
        f"启动类型:   {info['start_type_name']}"
    )


@tool
def check_windows_update_services() -> str:
    """批量检查 Windows Update 四大服务（wuauserv / UsoSvc / BITS / WaaSMedicSvc）当前状态。"""
    lines = ["Windows Update 关联服务状态:"]
    for svc_name, svc_meta in WU_SERVICES.items():
        info = _get_service_info(svc_name)
        if info.get("exists"):
            lines.append(
                f"  [{info['state_name']}] {svc_name} — "
                f"{info['display_name']}  |  启动类型: {info['start_type_name']}"
            )
        else:
            lines.append(f"  [NOT FOUND] {svc_name} — {svc_meta['display']}")
    return "\n".join(lines)


# ============================================================================
# 工具列表导出 — 供 main.py 的 Agent 使用
# ============================================================================

TOOLS: list = [
    windows_update_control,
    list_services,
    get_service_status,
    check_windows_update_services,
]
