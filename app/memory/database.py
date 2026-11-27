"""JARVIS AI Memory Database - SQLite-based persistent storage (schema-preserving)"""
import aiosqlite
import json
from datetime import datetime
from typing import Optional, List, Dict, Any
from dataclasses import dataclass, asdict
from app.core.config import get_settings
from app.utils.logger import get_logger
from app.utils.error_handler import MemoryError, handle_async_errors

logger = get_logger(__name__)

LEGACY_SESSION_ID = "legacy_default"
SESSION_META_PREFIX = "session_meta:"


@dataclass
class ConversationEntry:
    """Conversation history entry."""

    id: Optional[int] = None
    role: str = ""  # user, assistant, system
    content: str = ""
    timestamp: str = ""
    metadata: str = "{}"  # JSON string


@dataclass
class ConversationSession:
    """Summary of a conversation session derived from existing conversations + preferences tables."""

    session_id: str
    title: str
    preview: str
    message_count: int
    updated_at: str
    saved: bool = False


@dataclass
class UserPreference:
    """User preference entry."""

    key: str
    value: str
    updated_at: str = ""


@dataclass
class RegisteredProject:
    """Registered project path."""

    id: Optional[int] = None
    name: str = ""
    path: str = ""
    description: str = ""
    created_at: str = ""


class MemoryDatabase:
    """SQLite database for persistent memory (preserves existing schema)."""

    def __init__(self):
        self.settings = get_settings()
        self.db_path = self.settings.memory_db_path_expanded
        self._db: Optional[aiosqlite.Connection] = None

    async def initialize(self) -> bool:
        """Initialize database and ensure existing tables exist (never drops or resets)."""
        try:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            self._db = await aiosqlite.connect(str(self.db_path))
            self._db.row_factory = aiosqlite.Row
            await self._create_tables()
            logger.info(f"Memory database initialized at: {self.db_path}")
            return True
        except Exception as e:
            logger.error(f"Database initialization failed: {e}")
            raise MemoryError(f"Database initialization failed: {e}")

    async def _create_tables(self) -> None:
        """Create database tables if they do not already exist (existing schema preserved)."""
        if not self._db:
            return

        await self._db.execute("""
            CREATE TABLE IF NOT EXISTS conversations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                metadata TEXT DEFAULT '{}'
            )
        """)

        await self._db.execute("""
            CREATE INDEX IF NOT EXISTS idx_conversations_timestamp
            ON conversations(timestamp DESC)
        """)

        await self._db.execute("""
            CREATE TABLE IF NOT EXISTS preferences (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)

        await self._db.execute("""
            CREATE TABLE IF NOT EXISTS projects (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                path TEXT NOT NULL,
                description TEXT DEFAULT '',
                created_at TEXT NOT NULL
            )
        """)

        await self._db.execute("""
            CREATE TABLE IF NOT EXISTS reminders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                description TEXT DEFAULT '',
                due_at TEXT,
                created_at TEXT NOT NULL,
                completed BOOLEAN DEFAULT FALSE
            )
        """)

        await self._db.commit()

    async def close(self) -> None:
        """Close database connection."""
        if self._db:
            await self._db.close()
            self._db = None

    # Conversation methods
    @handle_async_errors(default_return=None)
    async def add_conversation(self, role: str, content: str, metadata: Dict = None) -> int:
        """Add a conversation entry."""
        if not self._db:
            await self.initialize()

        timestamp = datetime.now().isoformat()
        meta_json = json.dumps(metadata or {})

        cursor = await self._db.execute(
            "INSERT INTO conversations (role, content, timestamp, metadata) VALUES (?, ?, ?, ?)",
            (role, content, timestamp, meta_json),
        )
        await self._db.commit()
        return cursor.lastrowid

    @handle_async_errors(default_return=[])
    async def get_conversation_history(self, limit: int = 100) -> List[ConversationEntry]:
        """Get conversation history."""
        if not self._db:
            await self.initialize()

        cursor = await self._db.execute(
            "SELECT * FROM conversations ORDER BY timestamp DESC LIMIT ?",
            (limit,),
        )
        rows = await cursor.fetchall()
        return [ConversationEntry(**dict(row)) for row in reversed(rows)]

    @handle_async_errors(default_return=[])
    async def get_all_conversations(self) -> List[ConversationEntry]:
        """Get all conversation rows ordered chronologically."""
        if not self._db:
            await self.initialize()

        cursor = await self._db.execute("SELECT * FROM conversations ORDER BY id ASC")
        rows = await cursor.fetchall()
        return [ConversationEntry(**dict(row)) for row in rows]

    @handle_async_errors(default_return=[])
    async def get_session_messages(self, session_id: str) -> List[ConversationEntry]:
        """Get all messages belonging to a specific session_id (supports legacy rows)."""
        all_rows = await self.get_all_conversations()
        result: List[ConversationEntry] = []
        for entry in all_rows:
            try:
                meta = json.loads(entry.metadata or "{}")
            except Exception:
                meta = {}
            sid = meta.get("session_id") or LEGACY_SESSION_ID
            if sid == session_id:
                result.append(entry)
        return result

    @handle_async_errors(default_return=[])
    async def list_sessions(
        self, search_query: str = "", saved_only: bool = False
    ) -> List[ConversationSession]:
        """List conversation sessions grouped by metadata.session_id."""
        all_rows = await self.get_all_conversations()
        prefs = await self.get_all_preferences()

        session_meta_map: Dict[str, Dict[str, Any]] = {}
        for k, v in prefs.items():
            if k.startswith(SESSION_META_PREFIX):
                sid = k[len(SESSION_META_PREFIX):]
                try:
                    session_meta_map[sid] = json.loads(v)
                except Exception:
                    session_meta_map[sid] = {}

        grouped: Dict[str, List[ConversationEntry]] = {}
        for entry in all_rows:
            try:
                meta = json.loads(entry.metadata or "{}")
            except Exception:
                meta = {}
            sid = meta.get("session_id") or LEGACY_SESSION_ID
            grouped.setdefault(sid, []).append(entry)

        sessions: List[ConversationSession] = []
        query_lower = search_query.strip().lower()

        for sid, entries in grouped.items():
            meta_pref = session_meta_map.get(sid, {})
            saved = bool(meta_pref.get("saved", False))
            if saved_only and not saved:
                continue

            # Determine title
            custom_title = meta_pref.get("title")
            if custom_title:
                title = custom_title
            elif sid == LEGACY_SESSION_ID:
                title = "Previous History"
            else:
                first_user = next((e.content for e in entries if e.role == "user"), entries[0].content)
                clean = " ".join(first_user.split())
                title = (clean[:42] + "…") if len(clean) > 42 else (clean or "New Conversation")

            last_entry = entries[-1]
            preview = " ".join(last_entry.content.split())
            if len(preview) > 68:
                preview = preview[:68] + "…"

            if query_lower:
                matched = (
                    query_lower in title.lower()
                    or any(query_lower in e.content.lower() for e in entries)
                )
                if not matched:
                    continue

            sessions.append(
                ConversationSession(
                    session_id=sid,
                    title=title,
                    preview=preview,
                    message_count=len(entries),
                    updated_at=last_entry.timestamp,
                    saved=saved,
                )
            )

        sessions.sort(key=lambda s: s.updated_at, reverse=True)
        return sessions

    @handle_async_errors(default_return=False)
    async def set_session_meta(self, session_id: str, **fields) -> bool:
        """Update metadata (title, saved flag) for a session in preferences table."""
        key = f"{SESSION_META_PREFIX}{session_id}"
        raw = await self.get_preference(key)
        try:
            data = json.loads(raw) if raw else {}
        except Exception:
            data = {}
        data.update(fields)
        return bool(await self.set_preference(key, json.dumps(data)))

    @handle_async_errors(default_return=0)
    async def delete_session(self, session_id: str) -> int:
        """Delete messages belonging to one session only."""
        if not self._db:
            await self.initialize()
        entries = await self.get_session_messages(session_id)
        if not entries:
            return 0
        ids = [e.id for e in entries if e.id is not None]
        if not ids:
            return 0
        placeholders = ",".join("?" for _ in ids)
        cursor = await self._db.execute(
            f"DELETE FROM conversations WHERE id IN ({placeholders})",
            ids,
        )
        await self._db.commit()
        await self.delete_preference(f"{SESSION_META_PREFIX}{session_id}")
        return cursor.rowcount

    @handle_async_errors(default_return=0)
    async def clear_conversation_history(self) -> int:
        """Clear all conversation history."""
        if not self._db:
            await self.initialize()

        cursor = await self._db.execute("DELETE FROM conversations")
        await self._db.commit()
        return cursor.rowcount

    @handle_async_errors(default_return=False)
    async def delete_conversation(self, entry_id: int) -> bool:
        """Delete a specific conversation entry."""
        if not self._db:
            await self.initialize()

        cursor = await self._db.execute("DELETE FROM conversations WHERE id = ?", (entry_id,))
        await self._db.commit()
        return cursor.rowcount > 0

    # Preference methods
    @handle_async_errors(default_return=None)
    async def set_preference(self, key: str, value: str) -> bool:
        """Set a user preference."""
        if not self._db:
            await self.initialize()

        timestamp = datetime.now().isoformat()
        await self._db.execute(
            "INSERT OR REPLACE INTO preferences (key, value, updated_at) VALUES (?, ?, ?)",
            (key, value, timestamp),
        )
        await self._db.commit()
        return True

    @handle_async_errors(default_return=None)
    async def get_preference(self, key: str, default: str = None) -> Optional[str]:
        """Get a user preference."""
        if not self._db:
            await self.initialize()

        cursor = await self._db.execute("SELECT value FROM preferences WHERE key = ?", (key,))
        row = await cursor.fetchone()
        return row["value"] if row else default

    @handle_async_errors(default_return={})
    async def get_all_preferences(self) -> Dict[str, str]:
        """Get all user preferences."""
        if not self._db:
            await self.initialize()

        cursor = await self._db.execute("SELECT key, value FROM preferences")
        rows = await cursor.fetchall()
        return {row["key"]: row["value"] for row in rows}

    @handle_async_errors(default_return=False)
    async def delete_preference(self, key: str) -> bool:
        """Delete a user preference."""
        if not self._db:
            await self.initialize()

        cursor = await self._db.execute("DELETE FROM preferences WHERE key = ?", (key,))
        await self._db.commit()
        return cursor.rowcount > 0

    # Project methods
    @handle_async_errors(default_return=None)
    async def register_project(self, name: str, path: str, description: str = "") -> int:
        """Register a project path."""
        if not self._db:
            await self.initialize()

        timestamp = datetime.now().isoformat()
        cursor = await self._db.execute(
            "INSERT OR REPLACE INTO projects (name, path, description, created_at) VALUES (?, ?, ?, ?)",
            (name, path, description, timestamp),
        )
        await self._db.commit()
        return cursor.lastrowid

    @handle_async_errors(default_return=[])
    async def get_projects(self) -> List[RegisteredProject]:
        """Get all registered projects."""
        if not self._db:
            await self.initialize()

        cursor = await self._db.execute("SELECT * FROM projects ORDER BY created_at DESC")
        rows = await cursor.fetchall()
        return [RegisteredProject(**dict(row)) for row in rows]

    @handle_async_errors(default_return=None)
    async def get_project(self, name: str) -> Optional[RegisteredProject]:
        """Get a project by name."""
        if not self._db:
            await self.initialize()

        cursor = await self._db.execute("SELECT * FROM projects WHERE name = ?", (name,))
        row = await cursor.fetchone()
        return RegisteredProject(**dict(row)) if row else None

    @handle_async_errors(default_return=False)
    async def delete_project(self, name: str) -> bool:
        """Delete a registered project."""
        if not self._db:
            await self.initialize()

        cursor = await self._db.execute("DELETE FROM projects WHERE name = ?", (name,))
        await self._db.commit()
        return cursor.rowcount > 0

    # Reminder methods
    @handle_async_errors(default_return=None)
    async def add_reminder(self, title: str, description: str = "", due_at: str = None) -> int:
        """Add a reminder."""
        if not self._db:
            await self.initialize()

        timestamp = datetime.now().isoformat()
        cursor = await self._db.execute(
            "INSERT INTO reminders (title, description, due_at, created_at) VALUES (?, ?, ?, ?)",
            (title, description, due_at, timestamp),
        )
        await self._db.commit()
        return cursor.lastrowid

    @handle_async_errors(default_return=[])
    async def get_reminders(self, include_completed: bool = False) -> List[Dict]:
        """Get reminders."""
        if not self._db:
            await self.initialize()

        query = "SELECT * FROM reminders"
        if not include_completed:
            query += " WHERE completed = FALSE"
        query += " ORDER BY due_at ASC NULLS LAST, created_at DESC"

        cursor = await self._db.execute(query)
        rows = await cursor.fetchall()
        return [dict(row) for row in rows]

    @handle_async_errors(default_return=False)
    async def complete_reminder(self, reminder_id: int) -> bool:
        """Mark reminder as completed."""
        if not self._db:
            await self.initialize()

        cursor = await self._db.execute(
            "UPDATE reminders SET completed = TRUE WHERE id = ?", (reminder_id,)
        )
        await self._db.commit()
        return cursor.rowcount > 0

    # Export
    @handle_async_errors(default_return={})
    async def export_data(self) -> Dict[str, Any]:
        """Export all data for backup."""
        if not self._db:
            await self.initialize()

        conversations = await self.get_conversation_history(limit=10000)
        preferences = await self.get_all_preferences()
        projects = await self.get_projects()

        return {
            "conversations": [asdict(c) for c in conversations],
            "preferences": preferences,
            "projects": [asdict(p) for p in projects],
            "exported_at": datetime.now().isoformat(),
        }


# Global database instance
_database: MemoryDatabase | None = None


def get_database() -> MemoryDatabase:
    """Get or create global database instance."""
    global _database
    if _database is None:
        _database = MemoryDatabase()
    return _database
