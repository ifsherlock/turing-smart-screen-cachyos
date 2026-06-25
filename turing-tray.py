#!/usr/bin/env python3
from __future__ import annotations

import os
import re
import signal
import socket
import subprocess
import sys
import fcntl
from pathlib import Path

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QAction, QIcon
from PyQt6.QtWidgets import QApplication, QMenu, QSystemTrayIcon


APP_DIR = Path(__file__).resolve().parent
APP_ICON = APP_DIR / "res/icons/usbmonitor/128.png"
APP_ICON_64 = APP_DIR / "res/icons/usbmonitor/64.png"
APP_ICON_32 = APP_DIR / "res/icons/usbmonitor/32.png"
RUN_MONITOR = APP_DIR / "run-monitor.sh"
THEME_SWITCHER = APP_DIR / "turing-theme-switcher.py"
PYTHON_VENV = APP_DIR / ".venv/bin/python"
LOG_FILE = Path.home() / ".cache/codex-turing/monitor.log"
LOCK_FILE = Path.home() / ".cache/codex-turing/tray.lock"
SWITCHER_SOCKET = Path.home() / ".cache/codex-turing/theme-switcher.sock"
AUTOSTART_FILE = Path.home() / ".config/autostart/turing-smart-screen-monitor.desktop"
MONITOR_PATTERN = r"[.]venv/bin/python.*main[.]py"
THEME_SWITCHER_PATTERN = r"turing-theme-switcher[.]py"


def process_running(pattern: str) -> bool:
    result = subprocess.run(
        ["pgrep", "-u", str(os.getuid()), "-f", pattern],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    return result.returncode == 0


def kill_monitor() -> None:
    subprocess.run(["pkill", "-u", str(os.getuid()), "-f", MONITOR_PATTERN], check=False)


def notify_theme_switcher() -> bool:
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(0.25)
            client.connect(str(SWITCHER_SOCKET))
            client.sendall(b"present\n")
        return True
    except OSError:
        return False


def autostart_enabled() -> bool:
    if not AUTOSTART_FILE.is_file():
        return False
    text = AUTOSTART_FILE.read_text(encoding="utf-8", errors="ignore")
    return "Hidden=true" not in text


def autostart_desktop_text() -> str:
    return "\n".join(
        [
            "[Desktop Entry]",
            "Type=Application",
            "Name=Turing Smart Screen Tray",
            "Name[zh_CN]=Turing 智能屏托盘",
            "Comment=Start Turing Smart Screen tray and monitor on login",
            "Comment[zh_CN]=登录后启动 Turing 智能屏托盘和屏显",
            f"Exec={APP_DIR / 'run-tray.sh'}",
            f"Icon={APP_ICON}",
            "Terminal=false",
            "X-GNOME-Autostart-enabled=true",
            "X-KDE-autostart-after=panel",
            "",
        ]
    )


def set_autostart(enabled: bool) -> None:
    AUTOSTART_FILE.parent.mkdir(parents=True, exist_ok=True)
    if enabled:
        AUTOSTART_FILE.write_text(autostart_desktop_text(), encoding="utf-8")
    elif AUTOSTART_FILE.exists():
        AUTOSTART_FILE.unlink()


class TuringTray:
    def __init__(self) -> None:
        self.app = QApplication(sys.argv)
        self.app.setQuitOnLastWindowClosed(False)
        self.app.setApplicationName("Turing Smart Screen")
        self.switcher_process: subprocess.Popen | None = None
        self.switcher_open_pending = False

        icon = QIcon()
        for path in (APP_ICON_32, APP_ICON_64, APP_ICON):
            if path.is_file():
                icon.addFile(str(path))
        self.tray = QSystemTrayIcon(icon, self.app)
        self.tray.setToolTip("Turing 智能屏")
        self.tray.activated.connect(self.on_activated)

        self.menu = QMenu()
        self.open_action = QAction("打开主题切换器", self.menu)
        self.open_action.triggered.connect(self.open_theme_switcher)
        self.restart_action = QAction("重启屏显服务", self.menu)
        self.restart_action.triggered.connect(self.restart_monitor)
        self.stop_action = QAction("停止屏显服务", self.menu)
        self.stop_action.triggered.connect(self.stop_monitor)
        self.autostart_action = QAction("登录后自动启动", self.menu)
        self.autostart_action.setCheckable(True)
        self.autostart_action.triggered.connect(self.toggle_autostart)
        self.quit_action = QAction("退出托盘", self.menu)
        self.quit_action.triggered.connect(self.quit)

        self.menu.addAction(self.open_action)
        self.menu.addSeparator()
        self.menu.addAction(self.restart_action)
        self.menu.addAction(self.stop_action)
        self.menu.addAction(self.autostart_action)
        self.menu.addSeparator()
        self.menu.addAction(self.quit_action)
        self.tray.setContextMenu(self.menu)

        self.timer = QTimer()
        self.timer.timeout.connect(self.refresh_state)
        self.timer.start(3000)
        self.refresh_state()

    def run(self) -> int:
        self.tray.show()
        self.start_monitor()
        return self.app.exec()

    def refresh_state(self) -> None:
        running = process_running(MONITOR_PATTERN)
        self.tray.setToolTip(f"Turing 智能屏 - {'运行中' if running else '未运行'}")
        self.stop_action.setEnabled(running)
        self.restart_action.setText("重启屏显服务" if running else "启动屏显服务")
        self.autostart_action.blockSignals(True)
        self.autostart_action.setChecked(autostart_enabled())
        self.autostart_action.blockSignals(False)

    def on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in {
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        }:
            self.open_theme_switcher()

    def open_theme_switcher(self) -> None:
        if self.switcher_process is not None and self.switcher_process.poll() is None:
            notify_theme_switcher()
            return

        if process_running(THEME_SWITCHER_PATTERN):
            if not notify_theme_switcher():
                QTimer.singleShot(500, notify_theme_switcher)
            return

        if self.switcher_open_pending:
            QTimer.singleShot(500, notify_theme_switcher)
            return

        self.switcher_open_pending = True
        self.switcher_process = subprocess.Popen([str(PYTHON_VENV), str(THEME_SWITCHER)], cwd=str(APP_DIR))
        QTimer.singleShot(1000, self.clear_switcher_open_pending)

    def clear_switcher_open_pending(self) -> None:
        self.switcher_open_pending = False

    def start_monitor(self) -> None:
        if process_running(MONITOR_PATTERN):
            self.refresh_state()
            return

        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        env = os.environ.copy()
        env["TURING_DISABLE_INTERNAL_TRAY"] = "1"
        log = LOG_FILE.open("ab")
        subprocess.Popen(
            [str(RUN_MONITOR)],
            cwd=str(APP_DIR),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        log.close()
        QTimer.singleShot(1500, self.refresh_state)

    def restart_monitor(self) -> None:
        kill_monitor()
        QTimer.singleShot(800, self.start_monitor)

    def stop_monitor(self) -> None:
        kill_monitor()
        QTimer.singleShot(1000, self.refresh_state)

    def toggle_autostart(self) -> None:
        set_autostart(self.autostart_action.isChecked())
        self.refresh_state()

    def quit(self) -> None:
        self.tray.hide()
        self.app.quit()


if __name__ == "__main__":
    LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
    lock_handle = LOCK_FILE.open("w")
    try:
        fcntl.flock(lock_handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        if not notify_theme_switcher():
            subprocess.Popen([str(PYTHON_VENV), str(THEME_SWITCHER)], cwd=str(APP_DIR))
        raise SystemExit(0)

    tray = TuringTray()
    raise SystemExit(tray.run())
