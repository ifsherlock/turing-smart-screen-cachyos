# Turing Smart Screen CachyOS

这是基于 [mathoudebine/turing-smart-screen-python](https://github.com/mathoudebine/turing-smart-screen-python) 整理的 CachyOS/KDE 定制版，重点解决 Linux 桌面下 3.5 英寸 Turing/UsbMonitor 小屏的日常使用体验。

## 主要改动

- 新增 KDE/Wayland 更稳定的 Qt 托盘：`turing-tray.py`
- 新增中文主题切换 GUI：`turing-theme-switcher.py`
- 托盘点击只唤起同一个 GUI 窗口，避免重复打开多个设置窗口
- 托盘启动后自动拉起屏显监控服务
- 支持登录后自动启动托盘和屏显
- 内置从 Windows 版移植的 3.5 英寸横屏主题：
  - `WindowsOriginalSpiderManLandscape`
  - `WindowsOriginalCyberpunkLandscape`
  - `WindowsOriginalPikachuLandscape`
  - `WindowsOriginalDragonBallLandscape`
  - `WindowsOriginalGundamLandscape`
- 蜘蛛侠主题已按实际 3.5 英寸横屏效果调校右上角时间位置
- 支持禁用原项目 `pystray` 内置托盘，避免 KDE/Wayland 下托盘异常

## CachyOS/Arch 依赖

```bash
sudo pacman -S --needed python python-pip python-virtualenv python-pyqt6 tk pipewire-pulse
```

如果设备串口权限不足，把当前用户加入 `uucp`：

```bash
sudo usermod -aG uucp "$USER"
```

执行后需要注销并重新登录。

## 安装 Python 依赖

```bash
python -m venv .venv
.venv/bin/pip install -U pip
.venv/bin/pip install -r requirements.txt
```

## 启动

启动托盘和屏显：

```bash
./run-tray.sh
```

只打开主题切换器：

```bash
./run-theme-switcher.sh
```

只启动屏显服务：

```bash
TURING_DISABLE_INTERNAL_TRAY=1 ./run-monitor.sh
```

## 当前默认配置

默认主题是 `WindowsOriginalSpiderManLandscape`，默认方向为 `DISPLAY_REVERSE: true`，适合当前 3.5 英寸横屏倒置安装方式。不同摆放方向可以在主题切换器里改“屏幕方向”。

## 开机自启

生成应用菜单和登录自启入口：

```bash
./scripts/install-desktop-entry.sh
```

也可以在主题切换器里勾选“登录后自动启动屏显托盘”，会写入：

```text
~/.config/autostart/turing-smart-screen-monitor.desktop
```

## 上游说明

原项目说明保留在 [README.upstream.md](README.upstream.md)。本仓库仍遵循上游 GPL-3.0-or-later 许可。
