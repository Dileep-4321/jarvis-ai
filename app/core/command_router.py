"""JARVIS AI Command Router - Routes commands to appropriate handlers"""
import inspect
from dataclasses import dataclass
from typing import Any, Callable, Awaitable
from app.core.permissions import PermissionManager, PermissionLevel, get_permission_manager
from app.utils.logger import get_logger

logger = get_logger(__name__)


@dataclass
class CommandResult:
    """Result of command execution."""

    success: bool
    message: str
    data: Any = None
    requires_tts: bool = True
    permission_level: str = "safe"


@dataclass
class RoutedCommand:
    """A parsed and validated command ready for execution."""

    name: str
    args: dict
    permission_level: PermissionLevel
    handler: Callable[..., Awaitable[CommandResult]]


class CommandRouter:
    """Routes commands to appropriate handlers with permission checking."""

    def __init__(self):
        self.permission_manager = get_permission_manager()
        self._handlers: dict[str, Callable[..., Awaitable[CommandResult]]] = {}

    def register_handler(
        self, command: str, handler: Callable[..., Awaitable[CommandResult]]
    ) -> None:
        """Register a command handler."""
        self._handlers[command] = handler
        logger.debug(f"Registered handler for command: {command}")

    async def route(
        self, command: str, args: dict | None = None, confirmed: bool = False
    ) -> CommandResult:
        """Route a command to its handler with permission checking."""
        args = dict(args or {})

        # Check permission (authoritative backend check)
        perm_level = self.permission_manager.check_permission(command, args)

        # Check if command is restricted
        if perm_level == PermissionLevel.RESTRICTED:
            logger.warning(f"Restricted command attempted: {command}")
            self.permission_manager.record_audit(command, perm_level, "BLOCKED")
            return CommandResult(
                success=False,
                message=f"Command '{command}' is restricted and cannot be executed.",
                data={"restricted": True, "command": command, "permission_level": perm_level.value},
                requires_tts=True,
                permission_level=perm_level.value,
            )

        # Check if confirmation is required
        if perm_level == PermissionLevel.CONFIRMATION and not confirmed:
            logger.info(f"Confirmation required for command: {command}")
            self.permission_manager.record_audit(command, perm_level, "AWAITING_CONFIRMATION")
            return CommandResult(
                success=False,
                message=f"Command '{command}' requires your confirmation before executing.",
                data={
                    "requires_confirmation": True,
                    "command": command,
                    "args": args,
                    "permission_level": perm_level.value,
                },
                requires_tts=True,
                permission_level=perm_level.value,
            )

        # Get handler
        handler = self._handlers.get(command)
        if not handler:
            logger.warning(f"No handler registered for command: {command}")
            return CommandResult(
                success=False,
                message=f"Unknown command: {command}",
                requires_tts=True,
                permission_level=perm_level.value,
            )

        # Execute handler, forwarding `confirmed=True` when supported
        try:
            call_args = dict(args)
            sig = inspect.signature(handler)
            if "confirmed" in sig.parameters:
                call_args["confirmed"] = confirmed

            logger.info(f"Executing command: {command} with args: {args} (confirmed={confirmed})")
            result = await handler(**call_args)
            result.permission_level = perm_level.value
            self.permission_manager.record_audit(
                command,
                perm_level,
                "EXECUTED" if result.success else "FAILED",
                result.message[:120],
            )
            return result
        except Exception as e:
            logger.error(f"Command execution failed: {command} - {e}")
            self.permission_manager.record_audit(command, perm_level, "ERROR", str(e)[:120])
            return CommandResult(
                success=False,
                message=f"Command failed: {str(e)}",
                requires_tts=True,
                permission_level=perm_level.value,
            )

    def get_available_commands(self) -> dict[str, dict]:
        """Get list of available commands with their metadata."""
        commands = {}
        for name, perm in self.permission_manager._permissions.items():
            commands[name] = {
                "description": perm.description,
                "level": perm.level.value,
                "has_handler": name in self._handlers,
            }
        return commands


# Global command router
_command_router: CommandRouter | None = None


def get_command_router() -> CommandRouter:
    """Get or create global command router."""
    global _command_router
    if _command_router is None:
        _command_router = CommandRouter()
    return _command_router
