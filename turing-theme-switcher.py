#!/usr/bin/env python3
from __future__ import annotations

import fcntl
import os
import re
import socket
import subprocess
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import messagebox, ttk

import yaml
from PIL import Image, ImageTk


APP_DIR = Path(__file__).resolve().parent
CONFIG_FILE = APP_DIR / "config.yaml"
THEMES_DIR = APP_DIR / "res/themes"
RUN_MONITOR = APP_DIR / "run-monitor.sh"
RUN_TRAY = APP_DIR / "run-tray.sh"
APP_ICON = APP_DIR / "res/icons/usbmonitor/128.png"
AUTOSTART_FILE = Path.home() / ".config/autostart/turing-smart-screen-monitor.desktop"
CACHE_DIR = Path.home() / ".cache/codex-turing"
LOG_FILE = Path.home() / ".cache/codex-turing/monitor.log"
SWITCHER_LOCK_FILE = CACHE_DIR / "theme-switcher.lock"
SWITCHER_SOCKET = CACHE_DIR / "theme-switcher.sock"
MONITOR_PATTERN = r"[.]venv/bin/python.*main[.]py"
TRAY_PATTERN = r"turing-tray[.]py"
SWITCHER_WINDOW_TITLE = "Turing 智能屏主题切换"
ROTATION_LABELS = {
    "正常（按主题方向）": False,
    "倒置 180°": True,
}
DIMENSION_TO_SCREEN = {
    "80x160": "0.96",
    "160x80": "0.96",
    "320x480": "3.5",
    "480x320": "3.5",
    "320x960": "4.6",
    "960x320": "4.6",
    "480x800": "5",
    "800x480": "5",
    "720x1280": "5.2",
    "1280x720": "5.2",
    "800x1280": "8",
    "1280x800": "8",
    "480x1920": "8.8",
    "1920x480": "8.8",
}


def notify_existing_switcher() -> bool:
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(0.25)
            client.connect(str(SWITCHER_SOCKET))
            client.sendall(b"present\n")
        return True
    except OSError:
        return False


@dataclass(frozen=True)
class ScreenTheme:
    name: str
    path: Path
    preview: Path | None
    author: str
    display_size: str
    orientation: str
    size: str

    @property
    def screen_key(self) -> str:
        key = normalize_screen_size(self.display_size)
        if key:
            return key
        return DIMENSION_TO_SCREEN.get(self.size, "unknown")

    @property
    def screen_label(self) -> str:
        if self.screen_key == "unknown":
            return "未知尺寸"
        return f"{self.screen_key} 英寸"

    @property
    def direction_key(self) -> str:
        if self.size == "320x480":
            return "portrait"
        if self.size == "480x320":
            return "landscape"
        if self.orientation in {"portrait", "landscape"}:
            return self.orientation
        return "unknown"

    @property
    def direction_label(self) -> str:
        return {
            "portrait": "竖屏",
            "landscape": "横屏",
            "unknown": "未知方向",
        }.get(self.direction_key, self.direction_key)

    @property
    def category_label(self) -> str:
        if self.size:
            return f"{self.screen_label} {self.direction_label} ({self.size})"
        return f"{self.screen_label} {self.direction_label}"

    @property
    def is_compatible_35(self) -> bool:
        return self.screen_key == "3.5"


def normalize_screen_size(value: str) -> str:
    value = value.strip().lower()
    value = value.replace("英寸", "").replace("寸", "").replace('"', "")
    value = value.replace("inch", "").strip()
    return value


def screen_sort_value(key: str) -> tuple[int, str]:
    order = {
        "0.96": 1,
        "2.1": 2,
        "2.8": 3,
        "3.5": 4,
        "4.6": 5,
        "5": 6,
        "5.2": 7,
        "8": 8,
        "8.8": 9,
        "9.2": 10,
        "12.3": 11,
        "unknown": 99,
    }
    return order.get(key, 90), key


def read_yaml(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    return data if isinstance(data, dict) else {}


def current_theme_name() -> str:
    data = read_yaml(CONFIG_FILE)
    return str(data.get("config", {}).get("THEME", ""))


def current_display_reverse() -> bool:
    data = read_yaml(CONFIG_FILE)
    value = data.get("display", {}).get("DISPLAY_REVERSE", False)
    if isinstance(value, str):
        return value.lower() in {"1", "yes", "on", "true"}
    return bool(value)


def rotation_label_for(reverse: bool) -> str:
    for label, value in ROTATION_LABELS.items():
        if value == reverse:
            return label
    return "正常（按主题方向）"


def autostart_enabled() -> bool:
    if not AUTOSTART_FILE.is_file():
        return False
    text = AUTOSTART_FILE.read_text(encoding="utf-8", errors="ignore")
    return "Hidden=true" not in text


def autostart_desktop_text() -> str:
    icon = APP_ICON if APP_ICON.is_file() else APP_DIR / "res/icons/monitor-icon-17865/64.png"
    return "\n".join(
        [
            "[Desktop Entry]",
            "Type=Application",
            "Name=Turing Smart Screen Tray",
            "Name[zh_CN]=Turing 智能屏托盘",
            "Comment=Start Turing Smart Screen tray and monitor on login",
            "Comment[zh_CN]=登录后启动 Turing 智能屏托盘和屏显",
            f"Exec={RUN_TRAY}",
            f"Icon={icon}",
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


def monitor_running() -> bool:
    result = subprocess.run(
        ["pgrep", "-u", str(os.getuid()), "-f", MONITOR_PATTERN],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    return result.returncode == 0


def tray_running() -> bool:
    result = subprocess.run(
        ["pgrep", "-u", str(os.getuid()), "-f", TRAY_PATTERN],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    return result.returncode == 0


def yaml_scalar(value: str) -> str:
    if re.fullmatch(r"[A-Za-z0-9_.+-]+", value):
        return value
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def yaml_bool(value: bool) -> str:
    return "true" if value else "false"


def update_section_key(lines: list[str], section: str, key: str, rendered_value: str) -> list[str]:
    in_section = False
    section_found = False
    section_indent = 0
    insert_at = len(lines)

    for index, line in enumerate(lines):
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or stripped == "---":
            continue

        indent = len(line) - len(line.lstrip(" "))
        if re.match(rf"^\s*{re.escape(section)}\s*:", line):
            in_section = True
            section_found = True
            section_indent = indent
            insert_at = index + 1
            continue

        if in_section and indent <= section_indent:
            insert_at = index
            break

        if in_section:
            insert_at = index + 1
            if re.match(rf"^\s*{re.escape(key)}\s*:", line):
                prefix = re.match(r"^(\s*)", line).group(1)  # type: ignore[union-attr]
                newline = "\n" if line.endswith("\n") else ""
                lines[index] = f"{prefix}{key}: {rendered_value}{newline}"
                return lines

    if not section_found:
        if lines and lines[-1].strip():
            lines.append("\n")
        lines.append(f"{section}:\n")
        lines.append(f"  {key}: {rendered_value}\n")
        return lines

    lines.insert(insert_at, f"{' ' * (section_indent + 2)}{key}: {rendered_value}\n")
    return lines


def set_config_values(theme_name: str | None = None, display_reverse: bool | None = None) -> Path:
    # Validate the file as YAML first, then do a narrow line edit to preserve comments.
    data = read_yaml(CONFIG_FILE)
    if theme_name is not None:
        data.setdefault("config", {})["THEME"] = theme_name
    if display_reverse is not None:
        data.setdefault("display", {})["DISPLAY_REVERSE"] = display_reverse

    backup = CONFIG_FILE.with_suffix(f".yaml.bak.{datetime.now():%Y%m%d-%H%M%S}")
    backup.write_text(CONFIG_FILE.read_text(encoding="utf-8"), encoding="utf-8")

    lines = CONFIG_FILE.read_text(encoding="utf-8").splitlines(keepends=True)
    if theme_name is not None:
        lines = update_section_key(lines, "config", "THEME", yaml_scalar(theme_name))
    if display_reverse is not None:
        lines = update_section_key(lines, "display", "DISPLAY_REVERSE", yaml_bool(display_reverse))

    CONFIG_FILE.write_text("".join(lines), encoding="utf-8")
    return backup


def set_current_theme(name: str) -> Path:
    return set_config_values(theme_name=name)


def preview_size(path: Path | None) -> str:
    if path is None or not path.is_file():
        return ""
    try:
        with Image.open(path) as image:
            return f"{image.width}x{image.height}"
    except Exception:
        return ""


def load_themes() -> list[ScreenTheme]:
    themes: list[ScreenTheme] = []
    if not THEMES_DIR.is_dir():
        return themes

    for theme_yaml in sorted(THEMES_DIR.glob("*/theme.yaml"), key=lambda path: path.parent.name.lower()):
        folder = theme_yaml.parent
        data = read_yaml(theme_yaml)
        display = data.get("display", {}) if isinstance(data.get("display"), dict) else {}
        preview = folder / "preview.png"
        if not preview.is_file():
            preview = folder / "theme_example.png"
        themes.append(
            ScreenTheme(
                name=folder.name,
                path=folder,
                preview=preview if preview.is_file() else None,
                author=str(data.get("author", "")),
                display_size=str(display.get("DISPLAY_SIZE", "")),
                orientation=str(display.get("DISPLAY_ORIENTATION", "")),
                size=preview_size(preview if preview.is_file() else None),
            )
        )
    return themes


class TuringThemeSwitcher(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(SWITCHER_WINDOW_TITLE)
        self.geometry("980x680")
        self.minsize(860, 560)
        if APP_ICON.is_file():
            self.iconphoto(True, tk.PhotoImage(file=str(APP_ICON)))
        self._activation_server: socket.socket | None = None

        self.themes = load_themes()
        self.filtered: list[ScreenTheme] = []
        self.query = tk.StringVar()
        self.current = tk.StringVar(value=current_theme_name())
        self.rotation = tk.StringVar(value=rotation_label_for(current_display_reverse()))
        self.autostart = tk.BooleanVar(value=autostart_enabled())
        self.screen_filter = tk.StringVar(value="3.5 英寸")
        self.direction_filter = tk.StringVar(value="全部方向")
        self.status = tk.StringVar(value=self.status_text())
        self.service_status = tk.StringVar(value=self.service_status_text())
        self.preview_image: ImageTk.PhotoImage | None = None

        self._build_ui()
        self.start_activation_server()
        self.refresh_list()

    def start_activation_server(self) -> None:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        if SWITCHER_SOCKET.exists():
            SWITCHER_SOCKET.unlink()

        self._activation_server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._activation_server.bind(str(SWITCHER_SOCKET))
        self._activation_server.listen(1)
        threading.Thread(target=self.activation_loop, daemon=True).start()
        self.protocol("WM_DELETE_WINDOW", self.close)

    def activation_loop(self) -> None:
        while True:
            try:
                assert self._activation_server is not None
                connection, _address = self._activation_server.accept()
            except OSError:
                return
            with connection:
                command = connection.recv(64).strip()
            if command == b"present":
                self.after(0, self.present_window)

    def present_window(self) -> None:
        self.deiconify()
        self.lift()
        self.focus_force()
        self.attributes("-topmost", True)
        self.after(250, lambda: self.attributes("-topmost", False))

    def close(self) -> None:
        if self._activation_server is not None:
            self._activation_server.close()
            self._activation_server = None
        if SWITCHER_SOCKET.exists():
            SWITCHER_SOCKET.unlink()
        self.destroy()

    def status_text(self) -> str:
        return f"当前主题：{self.current.get()}｜方向：{self.rotation.get()}"

    def service_status_text(self) -> str:
        tray_state = "运行中" if tray_running() else "未运行"
        monitor_state = "刷新中" if monitor_running() else "未运行"
        autostart = "开" if self.autostart.get() else "关"
        return f"托盘：{tray_state}｜屏显：{monitor_state}｜开机自启：{autostart}"

    def selected_reverse(self) -> bool:
        return ROTATION_LABELS.get(self.rotation.get(), False)

    def _build_ui(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)

        top = ttk.Frame(self, padding=(10, 10, 10, 6))
        top.grid(row=0, column=0, sticky="ew")
        top.columnconfigure(1, weight=1)
        ttk.Label(top, text="搜索").grid(row=0, column=0, padx=(0, 8))
        search = ttk.Entry(top, textvariable=self.query)
        search.grid(row=0, column=1, sticky="ew")
        search.focus_set()
        ttk.Label(top, textvariable=self.status).grid(row=0, column=2, columnspan=4, padx=(12, 0), sticky="e")
        ttk.Label(top, text="尺寸").grid(row=1, column=0, sticky="w", pady=(8, 0))
        self.screen_combo = ttk.Combobox(
            top,
            textvariable=self.screen_filter,
            values=self.screen_filter_values(),
            state="readonly",
            width=12,
        )
        self.screen_combo.grid(row=1, column=1, sticky="w", pady=(8, 0))
        self.screen_combo.bind("<<ComboboxSelected>>", lambda _event: self.refresh_list())
        ttk.Label(top, text="方向").grid(row=1, column=2, sticky="e", pady=(8, 0), padx=(12, 4))
        self.direction_combo = ttk.Combobox(
            top,
            textvariable=self.direction_filter,
            values=("全部方向", "竖屏", "横屏"),
            state="readonly",
            width=10,
        )
        self.direction_combo.grid(row=1, column=3, sticky="w", pady=(8, 0))
        self.direction_combo.bind("<<ComboboxSelected>>", lambda _event: self.refresh_list())
        ttk.Label(top, text="屏幕方向").grid(row=2, column=0, sticky="w", pady=(8, 0))
        self.rotation_combo = ttk.Combobox(
            top,
            textvariable=self.rotation,
            values=tuple(ROTATION_LABELS.keys()),
            state="readonly",
            width=18,
        )
        self.rotation_combo.grid(row=2, column=1, sticky="w", pady=(8, 0))
        self.rotation_combo.bind("<<ComboboxSelected>>", lambda _event: self.update_status())
        ttk.Checkbutton(
            top,
            text="登录后自动启动屏显托盘",
            variable=self.autostart,
            command=self.toggle_autostart,
        ).grid(row=2, column=2, columnspan=2, sticky="w", pady=(8, 0), padx=(12, 0))
        ttk.Label(top, textvariable=self.service_status).grid(row=2, column=4, columnspan=2, sticky="e", pady=(8, 0), padx=(12, 0))

        body = ttk.PanedWindow(self, orient=tk.HORIZONTAL)
        body.grid(row=1, column=0, sticky="nsew", padx=10, pady=(0, 8))

        left = ttk.Frame(body)
        left.rowconfigure(0, weight=1)
        left.columnconfigure(0, weight=1)
        body.add(left, weight=2)

        self.tree = ttk.Treeview(
            left,
            columns=("state", "category", "author"),
            show="tree headings",
            selectmode="browse",
        )
        self.tree.heading("#0", text="主题")
        self.tree.heading("state", text="状态")
        self.tree.heading("category", text="尺寸分类")
        self.tree.heading("author", text="作者")
        self.tree.column("#0", width=260, stretch=True)
        self.tree.column("state", width=70, stretch=False)
        self.tree.column("category", width=170, stretch=False)
        self.tree.column("author", width=120, stretch=False)
        self.tree.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(left, orient=tk.VERTICAL, command=self.tree.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=scrollbar.set)

        right = ttk.Frame(body, padding=(12, 0, 0, 0))
        right.rowconfigure(2, weight=1)
        right.columnconfigure(0, weight=1)
        body.add(right, weight=3)

        self.title_label = ttk.Label(right, text="选择一个主题", font=("", 16, "bold"))
        self.title_label.grid(row=0, column=0, sticky="ew")
        self.info_label = ttk.Label(right, text="", wraplength=520, justify=tk.LEFT)
        self.info_label.grid(row=1, column=0, sticky="ew", pady=(6, 0))
        self.preview_label = ttk.Label(right, text="暂无预览", anchor=tk.CENTER)
        self.preview_label.grid(row=2, column=0, sticky="nsew", pady=(10, 10))

        buttons = ttk.Frame(right)
        buttons.grid(row=3, column=0, sticky="ew")
        buttons.columnconfigure(0, weight=2)
        buttons.columnconfigure(1, weight=1)
        buttons.columnconfigure(2, weight=1)
        ttk.Button(buttons, text="应用到屏幕", command=self.apply_and_start).grid(row=0, column=0, sticky="ew", padx=(0, 6))
        ttk.Button(buttons, text="仅保存设置", command=self.apply_theme).grid(row=0, column=1, sticky="ew", padx=6)
        ttk.Button(buttons, text="打开主题目录", command=self.open_theme_dir).grid(row=0, column=2, sticky="ew", padx=(6, 0))

        bottom = ttk.Frame(self, padding=(10, 0, 10, 10))
        bottom.grid(row=2, column=0, sticky="ew")
        ttk.Label(
            bottom,
            text="提示：选择横屏主题就是横向显示；选择竖屏主题就是竖向显示。方向下拉只负责倒置 180°。",
        ).grid(row=0, column=0, sticky="w")

        self.query.trace_add("write", lambda *_: self.refresh_list())
        self.tree.bind("<<TreeviewSelect>>", lambda _event: self.show_selected())
        self.tree.bind("<Double-1>", lambda _event: self.apply_and_start())

    def update_status(self) -> None:
        self.status.set(self.status_text())
        self.service_status.set(self.service_status_text())

    def toggle_autostart(self) -> None:
        try:
            set_autostart(self.autostart.get())
            self.update_status()
        except Exception as exc:
            self.autostart.set(autostart_enabled())
            self.update_status()
            messagebox.showerror("开机自启设置失败", str(exc))

    def screen_filter_values(self) -> list[str]:
        keys = sorted({theme.screen_key for theme in self.themes}, key=screen_sort_value)
        values = ["全部尺寸"]
        values.extend(f"{key} 英寸" for key in keys if key != "unknown")
        if "unknown" in keys:
            values.append("未知尺寸")
        return values

    def selected_screen_key(self) -> str:
        value = self.screen_filter.get()
        if value == "全部尺寸":
            return "all"
        if value == "未知尺寸":
            return "unknown"
        return normalize_screen_size(value)

    def selected_direction_key(self) -> str:
        return {
            "全部方向": "all",
            "竖屏": "portrait",
            "横屏": "landscape",
        }.get(self.direction_filter.get(), "all")

    def refresh_list(self) -> None:
        query = self.query.get().strip().lower()
        current = self.current.get()
        self.filtered = []
        self.tree.delete(*self.tree.get_children())

        for theme in self.themes:
            screen_key = self.selected_screen_key()
            direction_key = self.selected_direction_key()
            if screen_key != "all" and theme.screen_key != screen_key:
                continue
            if direction_key != "all" and theme.direction_key != direction_key:
                continue

            haystack = " ".join(
                [
                    theme.name,
                    theme.author,
                    theme.display_size,
                    theme.orientation,
                    theme.size,
                    theme.screen_label,
                    theme.direction_label,
                    theme.category_label,
                ]
            ).lower()
            if query and query not in haystack:
                continue

            iid = str(len(self.filtered))
            self.filtered.append(theme)
            state = "当前" if theme.name == current else ""
            if not theme.is_compatible_35:
                state = "慎用" if not state else f"{state}/慎用"
            self.tree.insert(
                "",
                "end",
                iid=iid,
                text=theme.name,
                values=(state, theme.category_label, theme.author),
            )

        if self.filtered:
            selected = next((str(i) for i, theme in enumerate(self.filtered) if theme.name == current), "0")
            self.tree.selection_set(selected)
            self.tree.focus(selected)
            self.show_selected()
        else:
            self.title_label.configure(text="没有匹配主题")
            self.info_label.configure(text="")
            self.preview_label.configure(text="暂无预览", image="")
            self.preview_image = None

    def selected_theme(self) -> ScreenTheme | None:
        selected = self.tree.selection()
        if not selected:
            return None
        index = int(selected[0])
        if 0 <= index < len(self.filtered):
            return self.filtered[index]
        return None

    def show_selected(self) -> None:
        theme = self.selected_theme()
        if theme is None:
            return
        self.title_label.configure(text=theme.name)
        details = [
            f"尺寸分类：{theme.category_label}",
            f"声明尺寸：{theme.display_size or '未声明，按预览尺寸推断'}",
            f"预览尺寸：{theme.size or '未知'}",
            f"方向：{theme.direction_label} ({theme.orientation or '未声明'})",
        ]
        if theme.author:
            details.append(f"作者：{theme.author}")
        if not theme.is_compatible_35:
            details.append("警告：这个主题不是 3.5 寸尺寸，可能导致花屏或画面错位。")
        self.info_label.configure(text="\n".join(details))
        self.load_preview(theme.preview)

    def load_preview(self, path: Path | None) -> None:
        self.preview_image = None
        if path is None or not path.is_file():
            self.preview_label.configure(text="没有预览图", image="")
            return

        try:
            image = Image.open(path)
            image.thumbnail((520, 520))
            self.preview_image = ImageTk.PhotoImage(image)
            self.preview_label.configure(image=self.preview_image, text="")
        except Exception as exc:
            self.preview_label.configure(text=f"预览读取失败：{exc}", image="")

    def apply_theme(self) -> bool:
        theme = self.selected_theme()
        if theme is None:
            return False
        try:
            backup = set_config_values(theme_name=theme.name, display_reverse=self.selected_reverse())
            self.current.set(theme.name)
            self.update_status()
            self.refresh_list()
            messagebox.showinfo(
                "设置已保存",
                f"主题：{theme.name}\n方向：{self.rotation.get()}\n备份：{backup}",
            )
            return True
        except Exception as exc:
            messagebox.showerror("应用失败", str(exc))
            return False

    def apply_and_start(self) -> None:
        if not self.apply_theme():
            return
        self.start_monitor()

    def start_monitor(self) -> None:
        if not RUN_MONITOR.is_file():
            messagebox.showerror("缺少脚本", f"找不到启动脚本：{RUN_MONITOR}")
            return

        subprocess.run(["pkill", "-u", str(os.getuid()), "-f", MONITOR_PATTERN], check=False)
        if not tray_running() and RUN_TRAY.is_file():
            subprocess.Popen([str(RUN_TRAY)], cwd=str(APP_DIR), start_new_session=True)
            self.after(1500, self.update_status)
            messagebox.showinfo("已应用到屏幕", "已保存主题和方向，并启动屏显托盘。")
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
        self.after(1200, self.update_status)
        messagebox.showinfo("已应用到屏幕", "已保存主题和方向，并重启屏显托盘。")

    def open_theme_dir(self) -> None:
        theme = self.selected_theme()
        if theme is not None:
            subprocess.Popen(["xdg-open", str(theme.path)])


if __name__ == "__main__":
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    lock_handle = SWITCHER_LOCK_FILE.open("w")
    try:
        fcntl.flock(lock_handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        notify_existing_switcher()
        raise SystemExit(0)

    app = TuringThemeSwitcher()
    app.mainloop()
