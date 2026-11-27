"""JARVIS AI macOS System & Tactical Controls - Volume, Media, Apps, Network, Screenshots, Folders"""
import asyncio
import socket
from datetime import datetime
from pathlib import Path
from typing import Optional

from app.core.config import get_settings
from app.core.command_router import CommandResult
from app.automation.files import get_file_manager
from app.utils.logger import get_logger
from app.utils.error_handler import handle_async_errors

logger = get_logger(__name__)


class MacControls:
    """Executes safe, real macOS system actions on behalf of JARVIS."""

    def __init__(self):
        self.settings = get_settings()
        self.file_manager = get_file_manager()

    async def _osascript(self, script: str) -> tuple[bool, str]:
        try:
            proc = await asyncio.create_subprocess_exec(
                "osascript",
                "-e",
                script,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await proc.communicate()
            if proc.returncode == 0:
                return True, stdout.decode(errors="replace").strip()
            return False, stderr.decode(errors="replace").strip()
        except Exception as e:
            return False, str(e)

    @handle_async_errors(default_return=CommandResult(success=False, message="Failed to read volume"))
    async def get_volume(self) -> CommandResult:
        ok, out = await self._osascript(
            'set v to get volume settings\nreturn (output volume of v as string) & "," & (output muted of v as string)'
        )
        if not ok:
            return CommandResult(success=False, message=f"Could not read volume: {out}")
        parts = out.split(",")
        vol = int(parts[0]) if parts and parts[0].isdigit() else 0
        muted = len(parts) > 1 and parts[1].strip().lower() == "true"
        msg = f"Audio output is currently muted (level {vol}%)." if muted else f"System volume is at {vol} percent."
        return CommandResult(success=True, message=msg, data={"volume": vol, "muted": muted})

    @handle_async_errors(default_return=CommandResult(success=False, message="Failed to set volume"))
    async def set_volume(self, level: int) -> CommandResult:
        clamped = max(0, min(100, int(level)))
        ok, err = await self._osascript(f"set volume output volume {clamped} without output muted")
        if ok:
            return CommandResult(
                success=True,
                message=f"Volume set to {clamped} percent.",
                data={"volume": clamped, "muted": False},
            )
        return CommandResult(success=False, message=f"Failed to set volume: {err}")

    @handle_async_errors(default_return=CommandResult(success=False, message="Failed to adjust volume"))
    async def adjust_volume(self, delta: int) -> CommandResult:
        cur = await self.get_volume()
        current_level = int((cur.data or {}).get("volume", 50)) if cur.success else 50
        new_level = max(0, min(100, current_level + int(delta)))
        return await self.set_volume(new_level)

    @handle_async_errors(default_return=CommandResult(success=False, message="Failed to change mute state"))
    async def mute_audio(self, muted: bool = True) -> CommandResult:
        flag = "true" if muted else "false"
        ok, err = await self._osascript(f"set volume output muted {flag}")
        if ok:
            msg = "Audio muted." if muted else "Audio unmuted."
            return CommandResult(success=True, message=msg, data={"muted": muted})
        return CommandResult(success=False, message=f"Failed to change mute state: {err}")

    @handle_async_errors(default_return=CommandResult(success=False, message="Media control failed"))
    async def play_pause_media(self) -> CommandResult:
        for app in ("Spotify", "Music"):
            ok_run, out = await self._osascript(
                f'tell application "System Events" to (name of processes) contains "{app}"'
            )
            if ok_run and out.lower() == "true":
                ok, err = await self._osascript(f'tell application "{app}" to playpause')
                if ok:
                    return CommandResult(success=True, message=f"Toggled playback in {app}.", data={"app": app})
                return CommandResult(success=False, message=f"Could not control {app}: {err}")
        return CommandResult(success=False, message="Neither Music nor Spotify is currently running.")

    @handle_async_errors(default_return=CommandResult(success=False, message="Next track failed"))
    async def next_track(self) -> CommandResult:
        for app in ("Spotify", "Music"):
            ok_run, out = await self._osascript(
                f'tell application "System Events" to (name of processes) contains "{app}"'
            )
            if ok_run and out.lower() == "true":
                ok, err = await self._osascript(f'tell application "{app}" to next track')
                if ok:
                    return CommandResult(success=True, message=f"Skipped to the next track in {app}.", data={"app": app})
                return CommandResult(success=False, message=f"Could not skip track in {app}: {err}")
        return CommandResult(success=False, message="Neither Music nor Spotify is currently running.")

    @handle_async_errors(default_return=CommandResult(success=False, message="Failed to list running apps"))
    async def get_running_apps(self) -> CommandResult:
        ok, out = await self._osascript(
            'tell application "System Events" to get name of every application process whose background only is false'
        )
        if not ok:
            return CommandResult(success=False, message=f"Could not query running applications: {out}")
        apps = [a.strip() for a in out.split(",") if a.strip()]
        summary = ", ".join(apps[:12])
        if len(apps) > 12:
            summary += f", and {len(apps) - 12} more"
        return CommandResult(
            success=True,
            message=f"You have {len(apps)} active applications running: {summary}.",
            data={"apps": apps, "count": len(apps)},
        )

    @handle_async_errors(default_return=CommandResult(success=False, message="Failed to check network status"))
    async def get_network_status(self) -> CommandResult:
        def _probe():
            hostname = socket.gethostname()
            local_ip = "Unavailable"
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                s.settimeout(1.0)
                s.connect(("8.8.8.8", 80))
                local_ip = s.getsockname()[0]
                s.close()
                online = True
            except Exception:
                online = False
            return hostname, local_ip, online

        loop = asyncio.get_running_loop()
        hostname, local_ip, online = await loop.run_in_executor(None, _probe)
        state = "online" if online else "offline"
        return CommandResult(
            success=True,
            message=f"Network status is {state}. Hostname {hostname}, local IP {local_ip}.",
            data={"online": online, "hostname": hostname, "local_ip": local_ip},
        )

    @handle_async_errors(default_return=CommandResult(success=False, message="Screenshot failed"))
    async def take_screenshot(self) -> CommandResult:
        desktop = Path("~/Desktop").expanduser().resolve()
        if not self.file_manager._is_path_allowed(desktop):
            return CommandResult(success=False, message="Desktop directory is not permitted for screenshots.")
        filename = f"JARVIS_Screenshot_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
        target = desktop / filename
        proc = await asyncio.create_subprocess_exec(
            "screencapture",
            "-x",
            str(target),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await proc.communicate()
        if proc.returncode == 0 and target.exists():
            return CommandResult(
                success=True,
                message=f"Screenshot saved to Desktop as {filename}.",
                data={"path": str(target)},
            )
        return CommandResult(
            success=False,
            message=f"Screenshot capture failed (macOS Screen Recording permission may be required): {stderr.decode(errors='replace').strip()}",
        )

    @handle_async_errors(default_return=CommandResult(success=False, message="Failed to open folder"))
    async def open_folder(self, path: str) -> CommandResult:
        resolved = Path(path).expanduser().resolve()
        if not self.file_manager._is_path_allowed(resolved):
            return CommandResult(
                success=False,
                message=f"Access denied: '{path}' is outside approved directories or is protected.",
            )
        if not resolved.exists():
            return CommandResult(success=False, message=f"Folder not found: {path}")
        proc = await asyncio.create_subprocess_exec("open", str(resolved))
        await proc.communicate()
        return CommandResult(
            success=True,
            message=f"Certainly. Opening {resolved.name} in Finder now.",
            data={"path": str(resolved)},
        )


_mac_controls: MacControls | None = None


def get_mac_controls() -> MacControls:
    global _mac_controls
    if _mac_controls is None:
        _mac_controls = MacControls()
    return _mac_controls
