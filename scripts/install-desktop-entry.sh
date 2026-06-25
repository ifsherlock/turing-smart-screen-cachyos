#!/usr/bin/env bash
set -euo pipefail

app_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
desktop_dir="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
autostart_dir="${XDG_CONFIG_HOME:-$HOME/.config}/autostart"
desktop_file="$desktop_dir/turing-smart-screen-monitor.desktop"
autostart_file="$autostart_dir/turing-smart-screen-monitor.desktop"
icon_path="$app_dir/res/icons/usbmonitor/128.png"

mkdir -p "$desktop_dir" "$autostart_dir"

desktop_text="[Desktop Entry]
Type=Application
Name=Turing Smart Screen Tray
Name[zh_CN]=Turing 智能屏托盘
Comment=Start Turing Smart Screen tray and monitor
Comment[zh_CN]=启动 Turing 智能屏托盘和屏显
Exec=$app_dir/run-tray.sh
Icon=$icon_path
Categories=Utility;
Terminal=false
"

printf "%s" "$desktop_text" > "$desktop_file"
printf "%s" "$desktop_text" > "$autostart_file"

if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "$desktop_dir" >/dev/null 2>&1 || true
fi

if command -v kbuildsycoca6 >/dev/null 2>&1; then
  kbuildsycoca6 --noincremental >/dev/null 2>&1 || true
fi

echo "Installed:"
echo "  $desktop_file"
echo "  $autostart_file"
