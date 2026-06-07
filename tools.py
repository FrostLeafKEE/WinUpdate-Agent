"""
WinUpdate Agent — Windows 服务与计划任务治理工具。

基于 langchain_core.tools 的 @tool 装饰器构建，核心工具为
windows_update_control，可一键禁用/启用 Windows Update 相关服务及计划任务。
"""

from __future__ import annotations

import subprocess
import winreg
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

# --- Windows Update 注册表路径 ---
# 这些是 GP/策略级别的控制键，优先级高于服务配置
WU_REGISTRY_PATHS = {
    # 禁用自动更新（策略键，最"正确"的方式）
    "no_auto_update": {
        "key": r"SOFTWARE\Policies\Microsoft\Windows\WindowsUpdate\AU",
        "value": "NoAutoUpdate",
    },
    # 暂停更新的过期时间（Settings 应用方式）
    "pause_expiry": {
        "key": r"SOFTWARE\Microsoft\WindowsUpdate\UX\Settings",
        "value": "PauseUpdatesExpiryTime",
    },
}

START_TYPE_NAMES = {
    win32service.SERVICE_AUTO_START: "自动 (Automatic)",
    win32service.SERVICE_DEMAND_START: "手动 (Manual)",
    win32service.SERVICE_DISABLED: "禁用 (Disabled)",
    win32service.SERVICE_BOOT_START: "引导 (Boot)",
    win32service.SERVICE_SYSTEM_START: "系统 (System)",
}

# --- 存储修改前的原始状态，用于 enable 时精确恢复 ---
# {service_name: original_start_type}
_service_state_backup: dict[str, int] = {}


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
# 状态备份 & 恢复
# ============================================================================

def _backup_service_state(service_name: str) -> None:
    """
    记录服务的当前启动类型，供恢复时使用。
    仅当该服务尚未备份时记录（首次调用时捕捉原始状态）。
    """
    if service_name in _service_state_backup:
        return
    info = _get_service_info(service_name)
    if info.get("exists"):
        _service_state_backup[service_name] = info["start_type"]


def _restore_service_state(service_name: str) -> int | None:
    """
    将服务恢复到备份的启动类型。
    返回恢复后的启动类型，若无法恢复则返回 None。
    """
    target = _service_state_backup.get(service_name)
    if target is None:
        return None
    try:
        _set_service_start_type(service_name, target)
        return target
    except Exception:
        return None


# ============================================================================
# 注册表操作
# ============================================================================

def _set_registry_dword(key_path: str, value_name: str, data: int) -> bool:
    """
    写入一个 DWORD 值到注册表。父键不存在则自动创建。

    返回 True 表示成功，False 表示失败。
    """
    try:
        key = winreg.CreateKeyEx(
            winreg.HKEY_LOCAL_MACHINE, key_path, 0, winreg.KEY_WRITE
        )
        winreg.SetValueEx(key, value_name, 0, winreg.REG_DWORD, data)
        winreg.CloseKey(key)
        return True
    except PermissionError:
        return False
    except OSError:
        # 在某些系统上可能被安全软件阻止
        return False


def _delete_registry_value(key_path: str, value_name: str) -> bool:
    """
    删除注册表中的指定值。
    返回 True 表示成功（或值本来就不存在），False 表示权限不足。
    """
    try:
        key = winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, key_path, 0, winreg.KEY_SET_VALUE
        )
        try:
            winreg.DeleteValue(key, value_name)
        except FileNotFoundError:
            pass  # 值本来就不存在，不需操作
        winreg.CloseKey(key)
        return True
    except PermissionError:
        return False
    except FileNotFoundError:
        # 父键不存在，自然也无需删除
        return True
    except OSError:
        return False


# ============================================================================
# 验证
# ============================================================================

def _verify_services(expected_running: bool, allow_disabled: bool = False) -> list[dict]:
    """
    验证所有 WU 服务的状态是否符合预期。

    参数
    ----
    expected_running : bool
        True  → 期望服务在运行。
        False → 期望服务已停止。
    allow_disabled : bool
        True  → Disabled 启动类型是可接受的（disable 模式）。
        False → Disabled 会被报告为异常。

    返回
    ----
    list[dict] : 每个服务的验证结果，含 status 字段（ok / warn / error）。
    """
    results: list[dict] = []
    for svc_name, svc_meta in WU_SERVICES.items():
        info = _get_service_info(svc_name)
        if not info.get("exists"):
            results.append({
                "service": svc_name,
                "display": svc_meta["display"],
                "status": "error",
                "detail": "服务不存在",
            })
            continue

        state = info["state"]
        start_type = info["start_type"]

        issues: list[str] = []

        # 检查运行状态
        if expected_running:
            if state != win32service.SERVICE_RUNNING:
                issues.append(f"期望 Running，实际 {info['state_name']}")
        else:
            if state == win32service.SERVICE_RUNNING:
                issues.append(f"期望 Stopped，实际 {info['state_name']}")

        # 检查启动类型（disable 模式允许 Disabled）
        if not allow_disabled and start_type not in (
            win32service.SERVICE_DEMAND_START,
            win32service.SERVICE_AUTO_START,
        ):
            issues.append(f"启动类型异常: {info['start_type_name']}")

        if not issues:
            results.append({
                "service": svc_name,
                "display": svc_meta["display"],
                "status": "ok",
                "detail": f"{info['state_name']} / {info['start_type_name']}",
            })
        elif expected_running or not allow_disabled:
            # enable 模式或 pause 模式下的异常 → error
            results.append({
                "service": svc_name,
                "display": svc_meta["display"],
                "status": "error",
                "detail": "; ".join(issues),
            })
        else:
            # disable 模式下仅 running 是问题 → warn
            results.append({
                "service": svc_name,
                "display": svc_meta["display"],
                "status": "warn",
                "detail": "; ".join(issues),
            })

    return results


def _format_verification(results: list[dict]) -> str:
    """将验证结果格式化为可读字符串。"""
    lines = ["", "── 状态验证 ──"]
    ok_count = sum(1 for r in results if r["status"] == "ok")
    warn_count = sum(1 for r in results if r["status"] == "warn")
    error_count = sum(1 for r in results if r["status"] == "error")

    for r in results:
        icon = {"ok": "✅", "warn": "⚠️", "error": "❌"}[r["status"]]
        lines.append(f"  {icon} [{r['service']}] {r['display']}")
        lines.append(f"       {r['detail']}")

    lines.append(f"  结果: {ok_count} 正常, {warn_count} 警告, {error_count} 异常")
    return "\n".join(lines)


# ============================================================================
# @tool 装饰器 — 核心工具
# ============================================================================

@tool
def windows_update_control(action: str) -> str:
    """
    控制 Windows Update 的状态：安全暂停、彻底禁用或重新启用。

    三种模式：

    **action="pause" — 安全暂停（推荐）**
    - 停止 WU 四大服务，但保持"手动"启动类型
    - 禁用 WU 计划任务
    - 设置 NoAutoUpdate=1 策略键
    - ✅ 微软商店仍可正常使用
    - ✅ 重启后不会自动更新
    - ✅ 不会造成系统损坏

    **action="disable" — 彻底禁用**
    - 将服务设为"禁用"（无法被任何程序启动）
    - 停止服务 + 禁用计划任务
    - 设置 NoAutoUpdate=1 策略键
    - ⚠️ 微软商店将无法使用
    - ⚠️ 彻底阻断所有更新途径

    **action="enable" — 恢复更新**
    - 将服务恢复到原始启动类型（修改前的状态）
    - 启动服务 + 启用计划任务
    - 删除 NoAutoUpdate 策略键
    - ✅ 完整验证所有服务状态
    - ✅ 不会留下残留配置

    参数
    ----
    action : str
        "pause"  → 安全暂停自动更新（保留商店功能）
        "enable" → 完全恢复 Windows Update
        "disable"→ 彻底禁用（阻断一切更新，包括商店）

    返回
    ----
    str : 操作报告，逐项列出每个服务和任务的处理结果，含验证状态。
    """
    # --- 参数校验 ---
    valid_actions = {"enable", "disable", "pause"}
    if action not in valid_actions:
        return (
            f"❌ 无效的 action 参数: '{action}'。"
            f" 有效值: {', '.join(sorted(valid_actions))}"
        )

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

    # --- 模式标签 ---
    mode_meta = {
        "enable": ("启用 (恢复更新)", "恢复 Windows Update 至正常状态"),
        "disable": ("彻底禁用 (停止更新)", "阻断 Windows Update 所有途径"),
        "pause": ("安全暂停 (临时停止)", "暂停自动更新，保留商店可用"),
    }
    mode_label, mode_desc = mode_meta[action]

    lines = [
        "=" * 60,
        f"  Windows Update 控制 — {mode_label}",
        f"  说明: {mode_desc}",
        "=" * 60,
        "",
    ]

    # ========================================================================
    # 阶段 1：备份原始状态（enable 时需要恢复，其他模式记录以便审计）
    # ========================================================================
    for svc_name in WU_SERVICES:
        _backup_service_state(svc_name)

    if action == "enable" and _service_state_backup:
        lines.append("── 原始状态备份 ──")
        for svc_name, orig_type in _service_state_backup.items():
            display = WU_SERVICES[svc_name]["display"]
            type_name = START_TYPE_NAMES.get(orig_type, f"Unknown({orig_type})")
            lines.append(f"  📋 [{svc_name}] {display} → 原始启动类型: {type_name}")
        lines.append("")

    # ========================================================================
    # 阶段 2：决定每种模式的目标启动类型
    # ========================================================================
    if action == "disable":
        target_start_type = win32service.SERVICE_DISABLED
        should_run = False
    elif action == "pause":
        target_start_type = win32service.SERVICE_DEMAND_START  # Manual, not Disabled!
        should_run = False
    else:  # enable
        # 恢复时使用备份的原始类型，而不是硬编码 Manual
        # 如果备份为空（首次运行就是 enable？），回退到 Manual
        target_start_type = None  # per-service decision
        should_run = True

    start_type_label = START_TYPE_NAMES.get(
        target_start_type, "Manual（后台备份）"
    ) if target_start_type is not None else "恢复原始值"

    lines.append(f"  目标操作: {'启动服务' if should_run else '停止服务'} | "
                  f"启动类型: {start_type_label}")
    lines.append("")

    # ========================================================================
    # 阶段 3：服务控制
    # ========================================================================
    lines.append("── 服务操作 ──")
    svc_success_count = 0
    svc_total = len(WU_SERVICES)

    for svc_name, svc_meta in WU_SERVICES.items():
        display = svc_meta["display"]

        # 确定该服务的启动类型
        if action == "enable":
            # 恢复：优先用备份的原始值，否则用默认 Manual
            svc_target_type = _service_state_backup.get(
                svc_name, win32service.SERVICE_DEMAND_START
            )
        else:
            svc_target_type = target_start_type

        type_name = START_TYPE_NAMES.get(svc_target_type, f"Unknown({svc_target_type})")

        # Step A：修改启动类型
        try:
            _set_service_start_type(svc_name, svc_target_type)
            lines.append(f"  ✅ [{svc_name}] {display} → 启动类型: {type_name}")
            svc_success_count += 1
        except PermissionError as exc:
            lines.append(f"  ❌ [{svc_name}] {display} — 权限不足: {exc}")
            continue
        except OSError as exc:
            lines.append(f"  ❌ [{svc_name}] {display} — {exc}")
            continue

        # Step B：停止 / 启动服务
        try:
            if should_run:
                win32serviceutil.StartService(svc_name)
                lines.append("     ↳ 已发送启动命令")
            else:
                info = _get_service_info(svc_name)
                if info.get("state") == win32service.SERVICE_STOPPED:
                    lines.append("     ↳ 服务已经处于停止状态，无需操作")
                else:
                    win32serviceutil.StopService(svc_name)
                    lines.append("     ↳ 已发送停止命令")
        except Exception as exc:
            error_code = getattr(exc, "winerror", 0)
            if error_code == 1056:  # 服务已在目标状态运行
                lines.append("     ↳ 服务已在目标状态")
            elif error_code == 1062:  # 服务尚未启动（尝试停止时）
                lines.append("     ↳ 服务未在运行")
            else:
                lines.append(f"     ⚠️ 服务状态切换警告: {exc}")

    lines.append(f"  服务操作完成: {svc_success_count}/{svc_total}")
    lines.append("")

    # ========================================================================
    # 阶段 4：计划任务控制
    # ========================================================================
    lines.append("── 计划任务操作 ──")
    task_action = "禁用" if action in ("disable", "pause") else "启用"
    lines.append(f"  正在{task_action} Windows Update 计划任务…")
    lines.append("")

    task_disable_flag = action in ("disable", "pause")
    task_results = _control_scheduled_tasks(disable=task_disable_flag)
    lines.append(_format_task_results(task_results))

    task_success = sum(1 for r in task_results if r["success"])
    lines.append(f"  任务操作完成: {task_success}/{len(task_results)}")
    lines.append("")

    # ========================================================================
    # 阶段 5：注册表策略控制
    # ========================================================================
    lines.append("── 注册表策略 ──")
    reg_entry = WU_REGISTRY_PATHS["no_auto_update"]

    if action in ("disable", "pause"):
        # 设置 NoAutoUpdate=1
        success = _set_registry_dword(
            reg_entry["key"], reg_entry["value"], 1
        )
        if success:
            lines.append(f"  ✅ 已设置 NoAutoUpdate=1")
            lines.append(f"     路径: HKLM\\{reg_entry['key']}\\{reg_entry['value']}")
        else:
            lines.append(f"  ⚠️ 无法写入注册表策略键（可能被安全软件阻止）")
            lines.append(f"     路径: HKLM\\{reg_entry['key']}\\{reg_entry['value']}")
    else:  # enable
        # 删除 NoAutoUpdate
        success = _delete_registry_value(
            reg_entry["key"], reg_entry["value"]
        )
        if success:
            lines.append(f"  ✅ 已删除 NoAutoUpdate 策略键")
            lines.append(f"     路径: HKLM\\{reg_entry['key']}\\{reg_entry['value']}")
        else:
            lines.append(f"  ⚠️ 无法删除注册表策略键（可能被安全软件阻止）")

    lines.append("")

    # ========================================================================
    # 阶段 6：状态验证（enable 和 pause 必须验证，disable 也做确认）
    # ========================================================================
    verification = _verify_services(
        expected_running=should_run,
        allow_disabled=(action == "disable"),
    )
    lines.append(_format_verification(verification))
    lines.append("")

    # ========================================================================
    # 阶段 7：总结
    # ========================================================================
    lines.append("─" * 60)
    if action == "enable":
        lines.append("  ✅ Windows Update 已尝试恢复。")
        lines.append("  ℹ️  如需使用微软应用商店，请确保网络连接正常。")
        lines.append("  ℹ️  系统将恢复正常的自动更新检查和下载。")
    elif action == "pause":
        lines.append("  ⏸️  Windows Update 已安全暂停。")
        lines.append("  ✅ 微软应用商店仍可正常使用。")
        lines.append("  ✅ 系统不会自动下载或安装更新。")
        lines.append("  ℹ️  手动检查更新仍可通过「设置」触发。")
        lines.append("  ℹ️  恢复方法: windows_update_control(action=\"enable\")")
    else:  # disable
        lines.append("  🛑 Windows Update 已被彻底禁用。")
        lines.append("  ⚠️  微软应用商店将无法下载或更新应用（0x80070422）。")
        lines.append("  ⚠️  系统将不会自动下载或安装更新。")
        lines.append("  ⚠️  部分 UWP 应用（Xbox、OneDrive 等）可能受影响。")
        lines.append("  ℹ️  恢复方法: windows_update_control(action=\"enable\")")
    lines.append("─" * 60)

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
