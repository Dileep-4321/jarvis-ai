"""JARVIS AI Conversation Memory - Manages conversation sessions, context, and persistent history"""
import uuid
from datetime import datetime
from typing import Optional, List, Dict, Any
from dataclasses import dataclass
from app.memory.database import get_database, ConversationEntry, ConversationSession
from app.core.config import get_settings
from app.utils.logger import get_logger
from app.utils.error_handler import MemoryError, handle_async_errors

logger = get_logger(__name__)


@dataclass
class ConversationContext:
    """Conversation context for AI."""

    messages: List[Dict[str, str]]  # role, content
    max_tokens: int = 4000
    system_prompt: str = ""


class ConversationManager:
    """Manages conversation history, sessions, and context for the AI."""

    def __init__(self):
        self.settings = get_settings()
        self.db = get_database()
        self._enabled = self.settings.memory_enabled
        self._max_history = self.settings.memory_max_history
        self._current_session_id: str = self.create_new_session_id()

    @staticmethod
    def create_new_session_id() -> str:
        """Create a unique session identifier."""
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        return f"conv_{ts}_{uuid.uuid4().hex[:6]}"

    @property
    def current_session_id(self) -> str:
        return self._current_session_id

    def start_new_session(self) -> str:
        """Switch active session to a fresh conversation ID."""
        self._current_session_id = self.create_new_session_id()
        return self._current_session_id

    def set_current_session(self, session_id: str) -> None:
        """Select an existing conversation session."""
        self._current_session_id = session_id

    async def initialize(self) -> bool:
        """Initialize the conversation manager."""
        try:
            await self.db.initialize()
            logger.info("Conversation manager initialized")
            return True
        except Exception as e:
            logger.error(f"Conversation manager initialization failed: {e}")
            raise MemoryError(f"Initialization failed: {e}")

    @handle_async_errors(default_return=None)
    async def add_message(
        self,
        role: str,
        content: str,
        metadata: Dict = None,
        session_id: str | None = None,
    ) -> int:
        """Add a message to conversation history."""
        if not self._enabled:
            return 0

        meta = dict(metadata or {})
        meta.setdefault("session_id", session_id or self._current_session_id)
        return await self.db.add_conversation(role, content, meta)

    @handle_async_errors(default_return=[])
    async def get_history(self, limit: int = None) -> List[ConversationEntry]:
        """Get recent conversation history."""
        if not self._enabled:
            return []

        limit = limit or self._max_history
        return await self.db.get_conversation_history(limit)

    @handle_async_errors(default_return=[])
    async def list_sessions(
        self, search_query: str = "", saved_only: bool = False
    ) -> List[ConversationSession]:
        """List saved and recent conversation sessions."""
        if not self._enabled:
            return []
        return await self.db.list_sessions(search_query=search_query, saved_only=saved_only)

    @handle_async_errors(default_return=[])
    async def get_session_messages(self, session_id: str) -> List[ConversationEntry]:
        """Load messages for a specific session."""
        if not self._enabled:
            return []
        return await self.db.get_session_messages(session_id)

    @handle_async_errors(default_return=False)
    async def set_session_saved(self, session_id: str, saved: bool) -> bool:
        """Bookmark/save or unsave a conversation session."""
        return await self.db.set_session_meta(session_id, saved=saved)

    @handle_async_errors(default_return=False)
    async def rename_session(self, session_id: str, title: str) -> bool:
        """Rename a conversation session."""
        return await self.db.set_session_meta(session_id, title=title)

    @handle_async_errors(default_return=0)
    async def delete_session(self, session_id: str) -> int:
        """Delete a single conversation session."""
        return await self.db.delete_session(session_id)

    @handle_async_errors(default_return=ConversationContext(messages=[]))
    async def get_context(self, system_prompt: str = "", max_messages: int = 20) -> ConversationContext:
        """Get conversation context formatted for AI."""
        if not self._enabled:
            return ConversationContext(messages=[], system_prompt=system_prompt)

        history = await self.get_history(max_messages)
        messages = [
            {"role": entry.role, "content": entry.content}
            for entry in history
        ]

        return ConversationContext(
            messages=messages,
            max_tokens=self.settings.memory_max_history * 100,
            system_prompt=system_prompt,
        )

    @handle_async_errors(default_return=True)
    async def clear_history(self) -> bool:
        """Clear all conversation history."""
        if not self._enabled:
            return True

        await self.db.clear_conversation_history()
        logger.info("Conversation history cleared")
        return True

    @handle_async_errors(default_return=False)
    async def delete_message(self, message_id: int) -> bool:
        """Delete a specific message."""
        if not self._enabled:
            return False

        return await self.db.delete_conversation(message_id)

    def set_enabled(self, enabled: bool) -> None:
        """Enable or disable memory."""
        self._enabled = enabled
        logger.info(f"Memory {'enabled' if enabled else 'disabled'}")

    def is_enabled(self) -> bool:
        """Check if memory is enabled."""
        return self._enabled

    def set_max_history(self, max_history: int) -> None:
        """Set maximum history length."""
        self._max_history = max_history
        logger.info(f"Max history set to: {max_history}")

    @handle_async_errors(default_return={})
    async def export_conversation(self) -> Dict[str, Any]:
        """Export conversation for backup."""
        return await self.db.export_data()


# Global conversation manager
_conversation_manager: ConversationManager | None = None


def get_conversation_manager() -> ConversationManager:
    """Get or create global conversation manager."""
    global _conversation_manager
    if _conversation_manager is None:
        _conversation_manager = ConversationManager()
    return _conversation_manager
