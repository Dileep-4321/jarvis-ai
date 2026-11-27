"""JARVIS AI Permission System - Authoritative 3-Tier SAFE / CONFIRM / RESTRICTED Enforcement"""
from enum import Enum
from dataclasses import dataclass
from typing import Callable, Any
from pathlib import Path
from app.core.config import get_settings
from app.utils.logger import get_logger

logger = get_logger(__name__)


class PermissionLevel(Enum):
    """Command permission levels."""

    SAFE = "safe"  # Level 1 - Execute without confirmation
    CONFIRMATION = "confirmation"  # Level 2 - Ask before executing
    RESTRICTED = "restricted"  # Level 3 - Never execute automatically


@dataclass
class CommandPermission:
    """Permission definition for a command."""

    name: str
    level: PermissionLevel
    description: str
    allowed_args: list[str] | None = None
    validator: Callable[[dict], bool] | None = None


class PermissionManager:
    """Manages command permissions and execution approval."""

    def __init__(self):
        self.settings = get_settings()
        self._permissions: dict[str, CommandPermission] = {}
        self._audit_log: list[dict[str, Any]] = []
        self._register_default_permissions()

    def _register_default_permissions(self) -> None:
        """Register default command permissions."""

        # Level 1 - SAFE
        safe_commands = [
            CommandPermission("answer_question", PermissionLevel.SAFE, "Answer general questions"),
            CommandPermission("open_app", PermissionLevel.SAFE, "Open allowlisted applications"),
            CommandPermission("check_app_running", PermissionLevel.SAFE, "Check if app is running"),
            CommandPermission("switch_app", PermissionLevel.SAFE, "Switch to allowlisted application"),
            CommandPermission("get_running_apps", PermissionLevel.SAFE, "List running applications"),
            CommandPermission("get_system_info", PermissionLevel.SAFE, "Get full system telemetry"),
            CommandPermission("get_battery_info", PermissionLevel.SAFE, "Get battery percentage & status"),
            CommandPermission("get_cpu_info", PermissionLevel.SAFE, "Get CPU usage"),
            CommandPermission("get_memory_info", PermissionLevel.SAFE, "Get memory usage"),
            CommandPermission("get_disk_info", PermissionLevel.SAFE, "Get disk usage"),
            CommandPermission("get_network_status", PermissionLevel.SAFE, "Get network connectivity status"),
            CommandPermission("get_volume", PermissionLevel.SAFE, "Check system volume"),
            CommandPermission("set_volume", PermissionLevel.SAFE, "Set system volume"),
            CommandPermission("adjust_volume", PermissionLevel.SAFE, "Adjust system volume"),
            CommandPermission("mute_audio", PermissionLevel.SAFE, "Mute or unmute audio"),
            CommandPermission("play_pause_media", PermissionLevel.SAFE, "Toggle media playback"),
            CommandPermission("next_track", PermissionLevel.SAFE, "Skip to next track"),
            CommandPermission("take_screenshot", PermissionLevel.SAFE, "Take screenshot on explicit request"),
            CommandPermission("search_web", PermissionLevel.SAFE, "Search the web (read-only)"),
            CommandPermission("open_url", PermissionLevel.SAFE, "Open a website in browser"),
            CommandPermission("fetch_webpage_text", PermissionLevel.SAFE, "Read webpage content for summary"),
            CommandPermission("add_reminder", PermissionLevel.SAFE, "Create a personal reminder"),
            CommandPermission("list_reminders", PermissionLevel.SAFE, "List reminders"),
            CommandPermission("complete_reminder", PermissionLevel.SAFE, "Complete a reminder"),
            CommandPermission("add_note", PermissionLevel.SAFE, "Save a personal note"),
            CommandPermission("list_notes", PermissionLevel.SAFE, "List saved notes"),
            CommandPermission("delete_note", PermissionLevel.SAFE, "Delete a personal note"),
            CommandPermission("send_notification", PermissionLevel.SAFE, "Display macOS notification"),
            CommandPermission("check_dev_servers", PermissionLevel.SAFE, "Check local dev server ports"),
            CommandPermission(
                "inspect_project",
                PermissionLevel.SAFE,
                "Inspect approved project directory",
                validator=self._validate_optional_path,
            ),
            CommandPermission(
                "open_folder",
                PermissionLevel.SAFE,
                "Open approved folder in Finder",
                validator=self._validate_file_path,
            ),
            CommandPermission(
                "search_files",
                PermissionLevel.SAFE,
                "Search approved directories",
                validator=self._validate_optional_directory,
            ),
            CommandPermission(
                "read_file",
                PermissionLevel.SAFE,
                "Read permitted files",
                validator=self._validate_file_path,
            ),
            CommandPermission(
                "list_directory",
                PermissionLevel.SAFE,
                "List directory contents",
                validator=self._validate_optional_path,
            ),
            CommandPermission("get_time", PermissionLevel.SAFE, "Get current time"),
            CommandPermission("calculate", PermissionLevel.SAFE, "Perform calculations"),
        ]

        # Level 2 - CONFIRMATION
        confirmation_commands = [
            CommandPermission(
                "create_file",
                PermissionLevel.CONFIRMATION,
                "Create new files",
                validator=self._validate_file_path,
            ),
            CommandPermission(
                "modify_file",
                PermissionLevel.CONFIRMATION,
                "Modify existing files",
                validator=self._validate_file_path,
            ),
            CommandPermission(
                "move_file",
                PermissionLevel.CONFIRMATION,
                "Move or rename files",
                validator=self._validate_move_paths,
            ),
            CommandPermission(
                "create_folder",
                PermissionLevel.CONFIRMATION,
                "Create directories",
                validator=self._validate_directory_path,
            ),
            CommandPermission(
                "install_package",
                PermissionLevel.CONFIRMATION,
                "Install Python packages",
            ),
            CommandPermission(
                "run_script",
                PermissionLevel.CONFIRMATION,
                "Run approved scripts",
            ),
            CommandPermission(
                "change_settings",
                PermissionLevel.CONFIRMATION,
                "Change application settings",
            ),
            CommandPermission(
                "close_app",
                PermissionLevel.CONFIRMATION,
                "Close allowlisted applications",
                allowed_args=self.settings.allowed_apps_list,
            ),
        ]

        # Level 3 - RESTRICTED
        restricted_commands = [
            CommandPermission("delete_file", PermissionLevel.RESTRICTED, "Permanently delete files"),
            CommandPermission("delete_folder", PermissionLevel.RESTRICTED, "Permanently delete directories"),
            CommandPermission("access_credentials", PermissionLevel.RESTRICTED, "Access passwords or API keys"),
            CommandPermission("change_security_settings", PermissionLevel.RESTRICTED, "Modify security settings"),
            CommandPermission("shell_execute", PermissionLevel.RESTRICTED, "Execute arbitrary shell commands"),
            CommandPermission("privilege_escalation", PermissionLevel.RESTRICTED, "Request admin privileges"),
            CommandPermission("disable_protections", PermissionLevel.RESTRICTED, "Disable security features"),
            CommandPermission("external_transmit", PermissionLevel.RESTRICTED, "Send data to external services"),
        ]

        for cmd in safe_commands + confirmation_commands + restricted_commands:
            self._permissions[cmd.name] = cmd

    def _is_path_permitted(self, path_str: str) -> bool:
        """Check whether a path is inside allowed directories and NOT inside protected directories."""
        if not path_str:
            return False
        try:
            resolved = Path(path_str).expanduser().resolve()
        except Exception:
            return False

        # Strictly block protected paths (NEXORA, JARVIS_Backup, JARVIS_AI_V2)
        for protected in self.settings.protected_directories_list:
            if resolved == protected or resolved.is_relative_to(protected):
                logger.warning(f"Blocked access to protected path: {resolved}")
                return False

        return any(
            resolved == allowed.resolve() or resolved.is_relative_to(allowed.resolve())
            for allowed in self.settings.allowed_directories_list
        )

    def _validate_file_path(self, args: dict) -> bool:
        return self._is_path_permitted(args.get("path", ""))

    def _validate_optional_path(self, args: dict) -> bool:
        path_str = args.get("path")
        if not path_str:
            return True
        return self._is_path_permitted(path_str)

    def _validate_optional_directory(self, args: dict) -> bool:
        dir_str = args.get("directory")
        if not dir_str:
            return True
        return self._is_path_permitted(dir_str)

    def _validate_move_paths(self, args: dict) -> bool:
        return self._is_path_permitted(args.get("source", "")) and self._is_path_permitted(args.get("destination", ""))

    def _validate_directory_path(self, args: dict) -> bool:
        return self._validate_file_path(args)

    def get_permission(self, command: str) -> CommandPermission | None:
        return self._permissions.get(command)

    def check_permission(self, command: str, args: dict | None = None) -> PermissionLevel:
        perm = self._permissions.get(command)
        if not perm:
            logger.warning(f"Unknown command: {command} - treating as RESTRICTED")
            return PermissionLevel.RESTRICTED

        if perm.validator and args is not None:
            if not perm.validator(args):
                logger.warning(f"Validation failed for {command} with args: {args}")
                return PermissionLevel.RESTRICTED

        return perm.level

    def requires_confirmation(self, command: str, args: dict | None = None) -> bool:
        level = self.check_permission(command, args)
        return level in (PermissionLevel.CONFIRMATION, PermissionLevel.RESTRICTED)

    def is_allowed(self, command: str, args: dict | None = None) -> bool:
        level = self.check_permission(command, args)
        return level != PermissionLevel.RESTRICTED

    def register_command(self, permission: CommandPermission) -> None:
        self._permissions[permission.name] = permission
        logger.info(f"Registered command permission: {permission.name} ({permission.level.value})")

    def record_audit(self, command: str, level: PermissionLevel, outcome: str, details: str = "") -> None:
        from datetime import datetime
        entry = {
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "command": command,
            "level": level.value,
            "outcome": outcome,
            "details": details,
        }
        self._audit_log.append(entry)
        if len(self._audit_log) > 200:
            self._audit_log = self._audit_log[-200:]
        logger.info(f"[AUDIT] {command} ({level.value}) -> {outcome} {details}")

    def get_audit_log(self, limit: int = 50) -> list[dict[str, Any]]:
        return self._audit_log[-limit:]

    def get_security_summary(self) -> dict[str, Any]:
        safe = [c.name for c in self._permissions.values() if c.level == PermissionLevel.SAFE]
        confirm = [c.name for c in self._permissions.values() if c.level == PermissionLevel.CONFIRMATION]
        restricted = [c.name for c in self._permissions.values() if c.level == PermissionLevel.RESTRICTED]
        return {
            "levels": {
                "SAFE": safe,
                "CONFIRM": confirm,
                "RESTRICTED": restricted,
            },
            "allowed_apps": self.settings.allowed_apps_list,
            "allowed_directories": [str(p) for p in self.settings.allowed_directories_list],
            "protected_directories": [str(p) for p in self.settings.protected_directories_list],
            "confirm_file_creation": self.settings.confirm_file_creation,
            "confirm_file_modification": self.settings.confirm_file_modification,
            "confirm_app_close": self.settings.confirm_app_close,
        }


_permission_manager: PermissionManager | None = None


def get_permission_manager() -> PermissionManager:
    global _permission_manager
    if _permission_manager is None:
        _permission_manager = PermissionManager()
    return _permission_manager
