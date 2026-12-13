"""Windows System Tray application launching standalone backend + Earn for Me AI dashboard."""

from __future__ import annotations

import os
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from ..config import AgencyConfig
from ..main import build_context
from .instance_lock import DuplicateInstanceError, SingleInstanceLock, is_port_in_use
from .local_runner import LocalAgencyRunner


def create_tray_image() -> Image.Image:
    img = Image.new("RGB", (64, 64), color=(24, 64, 118))
    draw = ImageDraw.Draw(img)
    draw.rectangle([10, 14, 54, 50], outline=(255, 255, 255), width=3)
    draw.text((20, 24), "AI", fill=(255, 255, 255))
    return img


class StandaloneDesktopLauncher:
    """Manages SingleInstanceLock, LocalAgencyRunner, Streamlit subprocess, and System Tray controls."""

    def __init__(self, config: AgencyConfig | None = None, *, dashboard_port: int = 8080) -> None:
        self.config = config or AgencyConfig.from_env()
        self.dashboard_port = dashboard_port
        self.dashboard_url = f"http://127.0.0.1:{dashboard_port}"
        self.ctx = build_context(self.config)
        self.lock = SingleInstanceLock((self.config.data_dir or Path("data")) / "agency.pid")
        self.runner = LocalAgencyRunner(self.ctx)
        self._streamlit_proc: subprocess.Popen[bytes] | None = None

    def start_dashboard_process(self) -> None:
        if is_port_in_use("127.0.0.1", self.dashboard_port):
            return
        pwa_index = self.config.project_root / "apps" / "dashboard" / "dist" / "index.html"
        if pwa_index.exists():
            cmd = [
                sys.executable,
                "-m",
                "uvicorn",
                "freelancing_agency.api.app:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(self.dashboard_port),
            ]
        else:
            app_path = self.config.project_root / "dashboard" / "app.py"
            cmd = [
                sys.executable,
                "-m",
                "streamlit",
                "run",
                str(app_path),
                "--server.port",
                str(self.dashboard_port),
                "--server.headless",
                "true",
            ]
        self._streamlit_proc = subprocess.Popen(
            cmd,
            cwd=str(self.config.project_root),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def open_dashboard(self) -> None:
        webbrowser.open(self.dashboard_url)

    def shutdown(self) -> None:
        self.runner.stop()
        if self._streamlit_proc is not None and self._streamlit_proc.poll() is None:
            self._streamlit_proc.terminate()
            try:
                self._streamlit_proc.wait(timeout=5)
            except Exception:
                self._streamlit_proc.kill()
        self.lock.release()

    def build_tray_menu(self, icon_ref: Any = None) -> list[tuple[str, Any]]:
        return [
            ("Open Dashboard", lambda: self.open_dashboard()),
            ("Start Earning", lambda: self.runner.start_earning_schedule(run_immediately=True)),
            ("Pause", lambda: self.runner.pause()),
            ("Resume", lambda: self.runner.resume()),
            ("Stop", lambda: self.runner.stop()),
            ("Exit", lambda: self._exit_from_tray(icon_ref)),
        ]

    def _exit_from_tray(self, icon_ref: Any) -> None:
        self.shutdown()
        if icon_ref is not None:
            icon_ref.stop()

    def run(self, *, open_browser: bool = True, use_tray: bool = True) -> None:  # pragma: no cover
        try:
            self.lock.acquire(dashboard_port=self.dashboard_port)
        except DuplicateInstanceError:
            if open_browser:
                self.open_dashboard()
            return

        self.runner.start_standby()
        self.start_dashboard_process()
        if open_browser:
            time.sleep(1.5)
            self.open_dashboard()

        if use_tray:
            try:
                import pystray

                icon = pystray.Icon("earn_for_me_ai", create_tray_image(), "Earn for Me AI")
                menu_items = [
                    pystray.MenuItem(label, lambda _ic, _it, fn=cb: fn())
                    for label, cb in self.build_tray_menu(icon)
                ]
                icon.menu = pystray.Menu(*menu_items)
                icon.run()
                return
            except Exception:
                pass

        try:
            while self._streamlit_proc is None or self._streamlit_proc.poll() is None:
                time.sleep(2)
        except KeyboardInterrupt:
            pass
        finally:
            self.shutdown()


def main() -> None:  # pragma: no cover
    import argparse

    parser = argparse.ArgumentParser(description="AI Freelancing Agency Standalone Desktop Launcher")
    parser.add_argument("--no-browser", action="store_true", help="Do not open browser automatically")
    parser.add_argument("--no-tray", action="store_true", help="Run without system tray icon")
    args = parser.parse_args()
    launcher = StandaloneDesktopLauncher()
    launcher.run(open_browser=not args.no_browser, use_tray=not args.no_tray)


if __name__ == "__main__":  # pragma: no cover
    main()
