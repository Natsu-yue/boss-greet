"""Chrome 定位、启动与 CDP 会话。

设计取舍：**先起浏览器，再让 DrissionPage 连上去**，而不是让 DrissionPage 自己起。
原因是它在受限/容器化环境里用 ``subprocess.Popen`` 拉起的 Chrome 可能被父进程的
Job 对象直接干掉（Windows 上表现为进程瞬间退出），而由本模块显式启动、再按端口
attach 的方式在各平台都更稳，也方便用户复用自己已经登录好的 Chrome 用户目录。
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from contextlib import AbstractContextManager
from pathlib import Path

CANDIDATES = {
    "win32": [
        r"{LOCALAPPDATA}\Google\Chrome\Application\chrome.exe",
        r"{PROGRAMFILES}\Google\Chrome\Application\chrome.exe",
        r"{PROGRAMFILES(X86)}\Google\Chrome\Application\chrome.exe",
        r"{LOCALAPPDATA}\Microsoft\Edge\Application\msedge.exe",
        r"{PROGRAMFILES(X86)}\Microsoft\Edge\Application\msedge.exe",
    ],
    "darwin": [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    ],
    "linux": [
        "/usr/bin/google-chrome",
        "/usr/bin/google-chrome-stable",
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
        "/usr/bin/microsoft-edge",
    ],
}

APP_ARGS = [
    "--no-first-run",
    "--no-default-browser-check",
    "--hide-crash-restore-bubble",
    "--disable-popup-blocking",
    "--disable-blink-features=AutomationControlled",
]


def _expand(template: str) -> str:
    return os.path.expandvars(template)


def find_chrome() -> str | None:
    """按「显式指定 → PATH → 常见安装位置」的顺序找浏览器。"""
    explicit = os.environ.get("CHROME_PATH") or os.environ.get("BROWSER_PATH")
    if explicit and Path(explicit).is_file():
        return explicit

    for name in ("chrome", "google-chrome", "chromium", "msedge", "chrome.exe", "msedge.exe"):
        found = shutil.which(name)
        if found:
            return found

    if sys.platform == "win32":
        try:
            import winreg
        except ImportError:  # pragma: no cover
            winreg = None  # type: ignore[assignment]
        if winreg is not None:
            for app in ("chrome.exe", "msedge.exe"):
                for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                    key = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{app}"
                    try:
                        with winreg.OpenKey(hive, key) as handle:
                            value, _ = winreg.QueryValueEx(handle, None)
                    except OSError:
                        continue
                    if Path(value).is_file():
                        return value

    for template in CANDIDATES.get(sys.platform, []):
        path = _expand(template)
        if Path(path).is_file():
            return path
    return None


def port_open(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket() as sock:
        sock.settimeout(0.35)
        return sock.connect_ex((host, port)) == 0


def devtools_version(port: int, timeout: float = 1.5) -> dict | None:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except Exception:
        return None


def launch(port: int, profile_dir: Path, headless: bool = False, wait: float = 20.0) -> str:
    """启动一个带调试端口的 Chrome，返回可执行文件路径。已在监听则直接复用。"""
    if port_open(port):
        return "already-running"

    chrome = find_chrome()
    if not chrome:
        raise RuntimeError(
            "找不到 Chrome/Edge。请安装 Chrome，或用环境变量 CHROME_PATH 指定可执行文件路径。"
        )

    profile_dir.mkdir(parents=True, exist_ok=True)
    args = [
        chrome,
        f"--remote-debugging-port={port}",
        f"--user-data-dir={profile_dir}",
        *APP_ARGS,
    ]
    if headless:
        args.insert(1, "--headless=new")

    kwargs: dict = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if sys.platform == "win32":
        # 尽量脱离当前进程的作业对象，避免 Chrome 被父进程回收
        # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP，尽量脱离父进程的作业对象
        kwargs["creationflags"] = 0x00000008 | 0x00000200
    else:
        kwargs["start_new_session"] = True

    subprocess.Popen(args, **kwargs)

    deadline = time.time() + wait
    while time.time() < deadline:
        if devtools_version(port):
            return chrome
        time.sleep(0.3)

    raise RuntimeError(
        f"Chrome 启动了但 {wait:.0f}s 内没打开调试端口 {port}。\n"
        "常见原因：该端口被别的程序占用，或安全软件拦截了子进程。\n"
        "手动排查：\n"
        f'  "{chrome}" --remote-debugging-port={port} --user-data-dir="{profile_dir}" about:blank\n'
        "只要能打开 http://127.0.0.1:%d/json/version 就算成功。" % port
    )


class Session(AbstractContextManager["Session"]):
    """对 DrissionPage 的薄包装：连上已有浏览器，用完不关（保留登录态）。"""

    def __init__(self, port: int, profile_dir: Path, headless: bool = False):
        self.port = port
        self.profile_dir = profile_dir
        self.headless = headless
        self._browser = None
        self._own_browser = False

    def __enter__(self) -> Session:
        from DrissionPage import Chromium, ChromiumOptions

        if not port_open(self.port):
            launch(self.port, self.profile_dir, headless=self.headless)
            self._own_browser = True

        options = ChromiumOptions()
        options.set_local_port(self.port)
        options.set_argument(f"--user-data-dir={self.profile_dir}")
        chrome = find_chrome()
        if chrome and chrome != "already-running":
            options.set_browser_path(chrome)

        try:
            self._browser = Chromium(options)
        except Exception as exc:
            raise RuntimeError(
                f"连不上 {self.port} 端口的浏览器：{exc}\n"
                "先确认该端口已经起来（浏览器窗口开着），再重试。"
            ) from exc
        return self

    def __exit__(self, *exc_info) -> None:
        # 故意不 quit：让用户保留登录窗口，下次直接复用
        self._browser = None

    @property
    def tab(self):
        if self._browser is None:
            raise RuntimeError("session 未启动")
        tab = self._browser.latest_tab
        tab.set.timeouts(base=10, page_load=30, script=15)
        return tab

    def goto(self, url: str, settle: float = 1.5) -> None:
        self.tab.get(url)
        time.sleep(settle)
