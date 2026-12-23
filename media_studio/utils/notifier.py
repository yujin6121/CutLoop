"""크로스플랫폼 OS 데스크톱 알림 유틸 (Notifier).

추가 외부 패키지 없이 macOS(osascript), Windows(PowerShell Toast),
Linux(notify-send) 네이티브 시스템 알림을 비동기로 표시한다.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from typing import Optional


def _escape_applescript(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


def _escape_ps(text: str) -> str:
    return text.replace("'", "''").replace("\n", " ")


def build_notification_command(title: str, message: str, platform: Optional[str] = None) -> Optional[list[str]]:
    """플랫폼에 맞는 데스크톱 알림 실행 명령을 구성한다."""
    plat = platform or sys.platform
    clean_title = (title or "CutLoop").strip()
    clean_msg = (message or "").strip()

    if plat == "darwin":
        script = f'display notification "{_escape_applescript(clean_msg)}" with title "{_escape_applescript(clean_title)}"'
        return ["osascript", "-e", script]

    if plat == "win32":
        ps_title = _escape_ps(clean_title)
        ps_msg = _escape_ps(clean_msg)
        ps_script = (
            "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null; "
            "$template = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent("
            "[Windows.UI.Notifications.ToastTemplateType]::ToastText02); "
            "$nodes = $template.GetElementsByTagName('text'); "
            f"$nodes.Item(0).AppendChild($template.CreateTextNode('{ps_title}')) | Out-Null; "
            f"$nodes.Item(1).AppendChild($template.CreateTextNode('{ps_msg}')) | Out-Null; "
            "$toast = [Windows.UI.Notifications.ToastNotification]::new($template); "
            "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('CutLoop').Show($toast)"
        )
        return ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_script]

    if shutil.which("notify-send"):
        return ["notify-send", clean_title, clean_msg]

    return None


def send_desktop_notification(title: str, message: str) -> bool:
    """OS 데스크톱 알림을 비동기로 띄운다.

    테스트/헤드리스 환경(PYTEST_CURRENT_TEST 또는 QT_QPA_PLATFORM=offscreen)에서는
    실제 OS 알림을 생략하고 False를 반환한다.
    """
    if os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        return False

    cmd = build_notification_command(title, message)
    if not cmd:
        return False

    try:
        kwargs: dict = {
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
        }
        if sys.platform == "win32" and hasattr(subprocess, "CREATE_NO_WINDOW"):
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        subprocess.Popen(cmd, **kwargs)
        return True
    except Exception:
        return False
