"""JARVIS AI File Manager - Handles file operations in approved directories"""
import asyncio
import os
import shutil
from pathlib import Path
from typing import Optional
from dataclasses import dataclass
from app.core.config import get_settings
from app.core.command_router import CommandResult
from app.utils.logger import get_logger
from app.utils.error_handler import AutomationError, handle_async_errors

logger = get_logger(__name__)


@dataclass
class FileInfo:
    """File information."""

    name: str
    path: str
    size: int
    modified: float
    is_directory: bool
    extension: str = ""


class FileManager:
    """Manages file operations within approved directories."""

    def __init__(self):
        self.settings = get_settings()

    @property
    def _allowed_dirs(self) -> list[Path]:
        return self.settings.allowed_directories_list

    def _is_protected(self, resolved: Path) -> bool:
        """Return True if path is inside a strictly protected directory."""
        for protected in self.settings.protected_directories_list:
            if resolved == protected or resolved.is_relative_to(protected):
                return True
        return False

    def _is_path_allowed(self, path: Path) -> bool:
        """Check if path is within allowed directories and not protected."""
        try:
            resolved = path.resolve()
            if self._is_protected(resolved):
                logger.warning(f"Access denied to protected directory: {resolved}")
                return False
            return any(
                resolved == allowed.resolve() or resolved.is_relative_to(allowed.resolve())
                for allowed in self._allowed_dirs
            )
        except Exception:
            return False

    def _resolve_path(self, path_str: str) -> Path:
        """Resolve and expand a path string."""
        return Path(path_str).expanduser().resolve()

    def _get_file_info(self, path: Path) -> FileInfo:
        """Get file information."""
        stat = path.stat()
        return FileInfo(
            name=path.name,
            path=str(path),
            size=stat.st_size,
            modified=stat.st_mtime,
            is_directory=path.is_dir(),
            extension=path.suffix.lower() if path.is_file() else "",
        )

    @handle_async_errors(default_return=CommandResult(success=False, message="Search failed"))
    async def search_files(
        self,
        query: str,
        directory: str | None = None,
        recursive: bool = True,
        max_results: int = 50,
    ) -> CommandResult:
        """Search for files matching query within approved directories."""
        search_dirs = []

        if directory:
            search_path = self._resolve_path(directory)
            if self._is_path_allowed(search_path) and search_path.exists():
                search_dirs = [search_path]
            else:
                return CommandResult(
                    success=False,
                    message=f"Directory not allowed or does not exist: {directory}",
                )
        else:
            search_dirs = [d for d in self._allowed_dirs if d.exists()]

        if not search_dirs:
            return CommandResult(
                success=False,
                message="No allowed directories available for search",
            )

        def _do_search() -> list[FileInfo]:
            results: list[FileInfo] = []
            query_lower = query.lower()
            for search_dir in search_dirs:
                try:
                    for root, dirs, files in os.walk(search_dir):
                        root_path = Path(root).resolve()
                        if self._is_protected(root_path):
                            dirs[:] = []
                            continue
                        # Prune protected subdirectories and noisy hidden/venv folders
                        pruned_dirs = []
                        for d in dirs:
                            sub = (root_path / d).resolve()
                            if d.startswith(".") or d in ("node_modules", "__pycache__", "venv", ".venv"):
                                continue
                            if self._is_protected(sub):
                                continue
                            pruned_dirs.append(d)
                            if query_lower in d.lower() and len(results) < max_results:
                                try:
                                    results.append(self._get_file_info(sub))
                                except OSError:
                                    pass
                        if recursive:
                            dirs[:] = pruned_dirs
                        else:
                            dirs[:] = []

                        for fname in files:
                            if len(results) >= max_results:
                                return results
                            if query_lower in fname.lower():
                                fpath = root_path / fname
                                try:
                                    results.append(self._get_file_info(fpath))
                                except OSError:
                                    pass
                except PermissionError:
                    continue
                except Exception as e:
                    logger.warning(f"Search error in {search_dir}: {e}")
                    continue
            return results

        loop = asyncio.get_running_loop()
        results = await loop.run_in_executor(None, _do_search)

        return CommandResult(
            success=True,
            message=f"Found {len(results)} matching item(s) for '{query}'",
            data={"files": [vars(f) for f in results], "query": query},
        )

    @handle_async_errors(default_return=CommandResult(success=False, message="Read failed"))
    async def read_file(self, path: str, max_chars: int = 10000) -> CommandResult:
        """Read a text file."""
        file_path = self._resolve_path(path)

        if not self._is_path_allowed(file_path):
            return CommandResult(
                success=False,
                message=f"Access denied: {path} is not in allowed directories",
            )

        if not file_path.exists():
            return CommandResult(
                success=False,
                message=f"File not found: {path}",
            )

        if not file_path.is_file():
            return CommandResult(
                success=False,
                message=f"Path is not a file: {path}",
            )

        try:
            if file_path.stat().st_size > max_chars:
                return CommandResult(
                    success=False,
                    message=f"File too large (max {max_chars} characters)",
                )

            content = file_path.read_text(encoding="utf-8", errors="replace")
            if len(content) > max_chars:
                content = content[:max_chars] + "\n... [truncated]"

            return CommandResult(
                success=True,
                message=f"Read {file_path.name}",
                data={"path": str(file_path), "content": content, "size": len(content)},
            )

        except Exception as e:
            return CommandResult(
                success=False,
                message=f"Failed to read file: {e}",
            )

    @handle_async_errors(default_return=CommandResult(success=False, message="List failed"))
    async def list_directory(self, path: str | None = None) -> CommandResult:
        """List directory contents."""
        if path:
            dir_path = self._resolve_path(path)
        else:
            dir_path = self._allowed_dirs[0] if self._allowed_dirs else Path.home()

        if not self._is_path_allowed(dir_path):
            return CommandResult(
                success=False,
                message=f"Access denied: {path} is not in allowed directories",
            )

        if not dir_path.exists():
            return CommandResult(
                success=False,
                message=f"Directory not found: {path}",
            )

        if not dir_path.is_dir():
            return CommandResult(
                success=False,
                message=f"Path is not a directory: {path}",
            )

        try:
            items = []
            for item in sorted(dir_path.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())):
                if self._is_protected(item.resolve()):
                    continue
                items.append(self._get_file_info(item))

            return CommandResult(
                success=True,
                message=f"Listed {len(items)} items in {dir_path.name}",
                data={"path": str(dir_path), "items": [vars(i) for i in items]},
            )

        except Exception as e:
            return CommandResult(
                success=False,
                message=f"Failed to list directory: {e}",
            )

    @handle_async_errors(default_return=CommandResult(success=False, message="Create file failed"))
    async def create_file(self, path: str, content: str = "", confirmed: bool = False) -> CommandResult:
        """Create a new file."""
        file_path = self._resolve_path(path)

        if not self._is_path_allowed(file_path):
            return CommandResult(
                success=False,
                message=f"Access denied: {path} is not in allowed directories",
            )

        if file_path.exists():
            return CommandResult(
                success=False,
                message=f"File already exists: {path}",
            )

        if not confirmed:
            return CommandResult(
                success=False,
                message="Creating file requires confirmation",
                data={"requires_confirmation": True, "command": "create_file", "args": {"path": path, "content": content}},
            )

        try:
            file_path.parent.mkdir(parents=True, exist_ok=True)
            file_path.write_text(content, encoding="utf-8")
            return CommandResult(
                success=True,
                message=f"Created file: {file_path.name}",
                data={"path": str(file_path)},
            )
        except Exception as e:
            return CommandResult(
                success=False,
                message=f"Failed to create file: {e}",
            )

    @handle_async_errors(default_return=CommandResult(success=False, message="Modify file failed"))
    async def modify_file(self, path: str, content: str, confirmed: bool = False) -> CommandResult:
        """Modify an existing file."""
        file_path = self._resolve_path(path)

        if not self._is_path_allowed(file_path):
            return CommandResult(
                success=False,
                message=f"Access denied: {path} is not in allowed directories",
            )

        if not file_path.exists():
            return CommandResult(
                success=False,
                message=f"File not found: {path}",
            )

        if not confirmed:
            return CommandResult(
                success=False,
                message="Modifying file requires confirmation",
                data={"requires_confirmation": True, "command": "modify_file", "args": {"path": path, "content": content}},
            )

        try:
            file_path.write_text(content, encoding="utf-8")
            return CommandResult(
                success=True,
                message=f"Modified file: {file_path.name}",
                data={"path": str(file_path)},
            )
        except Exception as e:
            return CommandResult(
                success=False,
                message=f"Failed to modify file: {e}",
            )

    @handle_async_errors(default_return=CommandResult(success=False, message="Create folder failed"))
    async def create_folder(self, path: str, confirmed: bool = False) -> CommandResult:
        """Create a new directory."""
        dir_path = self._resolve_path(path)

        if not self._is_path_allowed(dir_path):
            return CommandResult(
                success=False,
                message=f"Access denied: {path} is not in allowed directories",
            )

        if dir_path.exists():
            return CommandResult(
                success=False,
                message=f"Directory already exists: {path}",
            )

        if not confirmed:
            return CommandResult(
                success=False,
                message="Creating folder requires confirmation",
                data={"requires_confirmation": True, "command": "create_folder", "args": {"path": path}},
            )

        try:
            dir_path.mkdir(parents=True, exist_ok=True)
            return CommandResult(
                success=True,
                message=f"Created folder: {dir_path.name}",
                data={"path": str(dir_path)},
            )
        except Exception as e:
            return CommandResult(
                success=False,
                message=f"Failed to create folder: {e}",
            )

    @handle_async_errors(default_return=CommandResult(success=False, message="Move failed"))
    async def move_file(
        self, source: str, destination: str, confirmed: bool = False
    ) -> CommandResult:
        """Move a file or directory."""
        src_path = self._resolve_path(source)
        dst_path = self._resolve_path(destination)

        if not self._is_path_allowed(src_path) or not self._is_path_allowed(dst_path):
            return CommandResult(
                success=False,
                message="Access denied: source or destination not in allowed directories",
            )

        if not src_path.exists():
            return CommandResult(
                success=False,
                message=f"Source not found: {source}",
            )

        if dst_path.exists():
            return CommandResult(
                success=False,
                message=f"Destination already exists: {destination}",
            )

        if not confirmed:
            return CommandResult(
                success=False,
                message="Moving file requires confirmation",
                data={"requires_confirmation": True, "command": "move_file", "args": {"source": source, "destination": destination}},
            )

        try:
            dst_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src_path), str(dst_path))
            return CommandResult(
                success=True,
                message=f"Moved {src_path.name} to {dst_path.parent.name}",
                data={"source": str(src_path), "destination": str(dst_path)},
            )
        except Exception as e:
            return CommandResult(
                success=False,
                message=f"Failed to move: {e}",
            )

    def get_allowed_directories(self) -> list[str]:
        """Get list of allowed directories."""
        return [str(d) for d in self._allowed_dirs]


# Global file manager instance
_file_manager: FileManager | None = None


def get_file_manager() -> FileManager:
    """Get or create global file manager instance."""
    global _file_manager
    if _file_manager is None:
        _file_manager = FileManager()
    return _file_manager
