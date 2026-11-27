"""JARVIS AI Developer Assistant - Safe project inspection and local dev-server diagnostics"""
import asyncio
import socket
from pathlib import Path
from typing import Optional

from app.core.command_router import CommandResult
from app.automation.files import get_file_manager
from app.utils.logger import get_logger
from app.utils.error_handler import handle_async_errors

logger = get_logger(__name__)

COMMON_DEV_PORTS = [
    (3000, "Next.js / React / Node"),
    (5173, "Vite"),
    (8000, "FastAPI / Django / Python HTTP"),
    (8080, "Local Web / API Server"),
    (11434, "Ollama Local LLM"),
]


class DeveloperAssistant:
    """Read-only, security-bounded developer workspace assistant."""

    def __init__(self):
        self.file_manager = get_file_manager()

    @handle_async_errors(default_return=CommandResult(success=False, message="Project inspection failed"))
    async def inspect_project(self, path: Optional[str] = None) -> CommandResult:
        """Inspect a user-approved project directory (file summary + read-only git status)."""
        if path:
            target = Path(path).expanduser().resolve()
        else:
            # Default to ~/Projects if available, else ~/Documents
            candidates = [Path("~/Projects").expanduser(), Path("~/Documents").expanduser(), Path("~/Desktop").expanduser()]
            target = next((c.resolve() for c in candidates if c.exists() and self.file_manager._is_path_allowed(c)), None)
            if target is None:
                return CommandResult(success=False, message="No approved project directory found.")

        if not self.file_manager._is_path_allowed(target):
            return CommandResult(
                success=False,
                message=f"Access denied: '{target}' is outside approved directories or is protected.",
            )
        if not target.exists() or not target.is_dir():
            return CommandResult(success=False, message=f"Project directory not found: {target}")

        def _scan():
            top_items = []
            for item in sorted(target.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())):
                if item.name.startswith(".") or self.file_manager._is_protected(item.resolve()):
                    continue
                top_items.append({"name": item.name, "is_dir": item.is_dir()})
            return top_items[:20]

        loop = asyncio.get_running_loop()
        top_items = await loop.run_in_executor(None, _scan)

        git_branch = None
        git_dirty = None
        if (target / ".git").exists():
            try:
                proc = await asyncio.create_subprocess_exec(
                    "git", "-C", str(target), "rev-parse", "--abbrev-ref", "HEAD",
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                )
                out, _ = await proc.communicate()
                if proc.returncode == 0:
                    git_branch = out.decode().strip()

                proc2 = await asyncio.create_subprocess_exec(
                    "git", "-C", str(target), "status", "--porcelain",
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                )
                out2, _ = await proc2.communicate()
                if proc2.returncode == 0:
                    lines = [l for l in out2.decode().splitlines() if l.strip()]
                    git_dirty = len(lines)
            except Exception as e:
                logger.debug(f"Git inspect skipped: {e}")

        git_info = f" (git branch `{git_branch}`, {git_dirty} modified file(s))" if git_branch else ""
        names = ", ".join(i["name"] for i in top_items[:10])
        return CommandResult(
            success=True,
            message=f"Inspected approved workspace `{target.name}`{git_info}: {len(top_items)} visible item(s) ({names}).",
            data={
                "path": str(target),
                "items": top_items,
                "git_branch": git_branch,
                "git_dirty_count": git_dirty,
            },
        )

    @handle_async_errors(default_return=CommandResult(success=False, message="Dev server check failed"))
    async def check_dev_servers(self) -> CommandResult:
        """Check whether common local development servers are currently listening (read-only socket check)."""
        def _probe_ports():
            active = []
            for port, label in COMMON_DEV_PORTS:
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.settimeout(0.2)
                try:
                    if s.connect_ex(("127.0.0.1", port)) == 0:
                        active.append({"port": port, "service": label})
                except Exception:
                    pass
                finally:
                    s.close()
            return active

        loop = asyncio.get_running_loop()
        active = await loop.run_in_executor(None, _probe_ports)
        dev_only = [a for a in active if a["port"] != 11434]

        if dev_only:
            desc = ", ".join(f"port {a['port']} ({a['service']})" for a in dev_only)
            msg = f"Local development server active on {desc}."
        else:
            msg = "No local web development server (ports 3000, 5173, 8000, 8080) is currently running."

        return CommandResult(
            success=True,
            message=msg,
            data={"active_servers": active, "dev_servers": dev_only},
        )


_developer_assistant: DeveloperAssistant | None = None


def get_developer_assistant() -> DeveloperAssistant:
    global _developer_assistant
    if _developer_assistant is None:
        _developer_assistant = DeveloperAssistant()
    return _developer_assistant
