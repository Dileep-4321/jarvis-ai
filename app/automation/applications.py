"""JARVIS AI Application Manager - Handles macOS application control"""
import subprocess
import asyncio
from dataclasses import dataclass
from typing import Optional
from app.core.config import get_settings
from app.core.command_router import CommandResult
from app.utils.logger import get_logger
from app.utils.error_handler import AutomationError, handle_async_errors

logger = get_logger(__name__)


@dataclass
class AppInfo:
    """Application information."""

    name: str
    bundle_id: str
    path: str
    running: bool = False


class ApplicationManager:
    """Manages macOS applications through AppleScript and native commands."""

    # Known applications with their bundle identifiers
    KNOWN_APPS = {
        "Safari": {"bundle_id": "com.apple.Safari", "path": "/Applications/Safari.app"},
        "Google Chrome": {"bundle_id": "com.google.Chrome", "path": "/Applications/Google Chrome.app"},
        "Visual Studio Code": {"bundle_id": "com.microsoft.VSCode", "path": "/Applications/Visual Studio Code.app"},
        "Terminal": {"bundle_id": "com.apple.Terminal", "path": "/System/Applications/Utilities/Terminal.app"},
        "Finder": {"bundle_id": "com.apple.finder", "path": "/System/Library/CoreServices/Finder.app"},
        "Calculator": {"bundle_id": "com.apple.calculator", "path": "/Applications/Calculator.app"},
        "System Settings": {"bundle_id": "com.apple.systempreferences", "path": "/Applications/System Settings.app"},
        "System Preferences": {"bundle_id": "com.apple.systempreferences", "path": "/Applications/System Preferences.app"},
        "Activity Monitor": {"bundle_id": "com.apple.ActivityMonitor", "path": "/Applications/Utilities/Activity Monitor.app"},
        "Console": {"bundle_id": "com.apple.Console", "path": "/Applications/Utilities/Console.app"},
        "TextEdit": {"bundle_id": "com.apple.TextEdit", "path": "/Applications/TextEdit.app"},
        "Preview": {"bundle_id": "com.apple.Preview", "path": "/Applications/Preview.app"},
        "Notes": {"bundle_id": "com.apple.Notes", "path": "/Applications/Notes.app"},
        "Reminders": {"bundle_id": "com.apple.reminders", "path": "/Applications/Reminders.app"},
        "Mail": {"bundle_id": "com.apple.mail", "path": "/Applications/Mail.app"},
        "Messages": {"bundle_id": "com.apple.iChat", "path": "/Applications/Messages.app"},
        "FaceTime": {"bundle_id": "com.apple.FaceTime", "path": "/Applications/FaceTime.app"},
        "Maps": {"bundle_id": "com.apple.Maps", "path": "/Applications/Maps.app"},
        "Photos": {"bundle_id": "com.apple.Photos", "path": "/Applications/Photos.app"},
        "Music": {"bundle_id": "com.apple.Music", "path": "/Applications/Music.app"},
        "TV": {"bundle_id": "com.apple.TV", "path": "/Applications/TV.app"},
        "Podcasts": {"bundle_id": "com.apple.podcasts", "path": "/Applications/Podcasts.app"},
        "Books": {"bundle_id": "com.apple.iBooksX", "path": "/Applications/Books.app"},
        "App Store": {"bundle_id": "com.apple.appstore", "path": "/Applications/App Store.app"},
        "Xcode": {"bundle_id": "com.apple.dt.Xcode", "path": "/Applications/Xcode.app"},
    }

    def __init__(self):
        self.settings = get_settings()
        self._allowed_apps = set(self.settings.allowed_apps_list)

    def _get_app_info(self, app_name: str) -> Optional[AppInfo]:
        """Get application info by name."""
        # Check known apps first
        for name, info in self.KNOWN_APPS.items():
            if name.lower() == app_name.lower():
                return AppInfo(name=name, bundle_id=info["bundle_id"], path=info["path"])

        # Try to find by partial match
        for name, info in self.KNOWN_APPS.items():
            if app_name.lower() in name.lower() or name.lower() in app_name.lower():
                return AppInfo(name=name, bundle_id=info["bundle_id"], path=info["path"])

        return None

    def _is_allowed(self, app_name: str) -> bool:
        """Check if app is in allowed list."""
        for allowed in self._allowed_apps:
            if allowed.lower() == app_name.lower() or allowed.lower() in app_name.lower():
                return True
        return False

    async def _run_applescript(self, script: str) -> tuple[bool, str]:
        """Run an AppleScript command."""
        try:
            process = await asyncio.create_subprocess_exec(
                "osascript", "-e", script,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await process.communicate()

            if process.returncode == 0:
                return True, stdout.decode().strip()
            else:
                return False, stderr.decode().strip()

        except Exception as e:
            logger.error(f"AppleScript execution failed: {e}")
            return False, str(e)

    @handle_async_errors(default_return=CommandResult(success=False, message="Failed to open app"))
    async def open_app(self, app_name: str) -> CommandResult:
        """Open an application."""
        if not self._is_allowed(app_name):
            return CommandResult(
                success=False,
                message=f"Application '{app_name}' is not in the allowed list.",
            )

        app_info = self._get_app_info(app_name)
        if not app_info:
            return CommandResult(
                success=False,
                message=f"Unknown application: {app_name}",
            )

        # Check if already running
        running = await self.check_app_running(app_name)
        if running.data and running.data.get("running"):
            # Bring to front
            script = f'tell application "{app_info.name}" to activate'
            success, output = await self._run_applescript(script)
            if success:
                return CommandResult(
                    success=True,
                    message=f"{app_info.name} is already running. Brought to front.",
                    data={"app": app_info.name, "running": True},
                )

        # Open the app
        script = f'tell application "{app_info.name}" to activate'
        success, output = await self._run_applescript(script)

        if success:
            return CommandResult(
                success=True,
                message=f"Opened {app_info.name}",
                data={"app": app_info.name, "running": True},
            )
        else:
            # Try using open command as fallback
            try:
                subprocess.run(["open", "-a", app_info.name], check=True, capture_output=True)
                return CommandResult(
                    success=True,
                    message=f"Opened {app_info.name}",
                    data={"app": app_info.name, "running": True},
                )
            except subprocess.CalledProcessError as e:
                return CommandResult(
                    success=False,
                    message=f"Failed to open {app_info.name}: {e}",
                )

    @handle_async_errors(default_return=CommandResult(success=False, message="Failed to check app"))
    async def check_app_running(self, app_name: str) -> CommandResult:
        """Check if an application is running."""
        app_info = self._get_app_info(app_name)
        if not app_info:
            return CommandResult(
                success=False,
                message=f"Unknown application: {app_name}",
            )

        script = (
            f'tell application "System Events" to '
            f'((name of processes) contains "{app_info.name}") or '
            f'((bundle identifier of processes) contains "{app_info.bundle_id}")'
        )
        success, output = await self._run_applescript(script)

        running = success and output.lower() == "true"
        return CommandResult(
            success=True,
            message=f"{app_info.name} is {'running' if running else 'not running'}",
            data={"app": app_info.name, "running": running},
        )

    @handle_async_errors(default_return=CommandResult(success=False, message="Failed to switch app"))
    async def switch_app(self, app_name: str) -> CommandResult:
        """Switch to an application (bring to front)."""
        if not self._is_allowed(app_name):
            return CommandResult(
                success=False,
                message=f"Application '{app_name}' is not in the allowed list.",
            )

        app_info = self._get_app_info(app_name)
        if not app_info:
            return CommandResult(
                success=False,
                message=f"Unknown application: {app_name}",
            )

        script = f'tell application "{app_info.name}" to activate'
        success, output = await self._run_applescript(script)

        if success:
            return CommandResult(
                success=True,
                message=f"Switched to {app_info.name}",
                data={"app": app_info.name},
            )
        else:
            return CommandResult(
                success=False,
                message=f"Failed to switch to {app_info.name}: {output}",
            )

    @handle_async_errors(default_return=CommandResult(success=False, message="Failed to close app"))
    async def close_app(self, app_name: str, confirmed: bool = False) -> CommandResult:
        """Close an application."""
        if not self._is_allowed(app_name):
            return CommandResult(
                success=False,
                message=f"Application '{app_name}' is not in the allowed list.",
            )

        if not confirmed:
            return CommandResult(
                success=False,
                message=f"Closing {app_name} requires confirmation.",
                data={"requires_confirmation": True, "command": "close_app", "args": {"app_name": app_name}},
            )

        app_info = self._get_app_info(app_name)
        if not app_info:
            return CommandResult(
                success=False,
                message=f"Unknown application: {app_name}",
            )

        script = f'tell application "{app_info.name}" to quit'
        success, output = await self._run_applescript(script)

        if success:
            return CommandResult(
                success=True,
                message=f"Closed {app_info.name}",
                data={"app": app_info.name, "running": False},
            )
        else:
            return CommandResult(
                success=False,
                message=f"Failed to close {app_info.name}: {output}",
            )

    def get_allowed_apps(self) -> list[str]:
        """Get list of allowed applications."""
        return list(self._allowed_apps)

    def get_known_apps(self) -> list[str]:
        """Get list of known applications."""
        return list(self.KNOWN_APPS.keys())


# Global application manager instance
_app_manager: ApplicationManager | None = None


def get_application_manager() -> ApplicationManager:
    """Get or create global application manager instance."""
    global _app_manager
    if _app_manager is None:
        _app_manager = ApplicationManager()
    return _app_manager