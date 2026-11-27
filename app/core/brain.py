"""JARVIS AI Brain - Interfaces with Ollama for local LLM inference with authentic JARVIS persona"""
import asyncio
from typing import AsyncGenerator, Dict, Any
from dataclasses import dataclass
from ollama import AsyncClient
from app.core.config import get_settings
from app.utils.logger import get_logger
from app.utils.error_handler import AIError

logger = get_logger(__name__)


@dataclass
class ChatMessage:
    """Chat message structure."""

    role: str  # system, user, assistant
    content: str


@dataclass
class ChatResponse:
    """Chat response from the AI."""

    message: str
    model: str
    done: bool
    context: list[int] | None = None


def _extract_model_names(models_response: Any) -> list[str]:
    if hasattr(models_response, "models"):
        model_list = models_response.models
    elif isinstance(models_response, dict):
        model_list = models_response.get("models", [])
    else:
        model_list = []

    names: list[str] = []
    for m in model_list or []:
        if hasattr(m, "model") and m.model:
            names.append(m.model)
        elif isinstance(m, dict):
            name = m.get("model") or m.get("name", "")
            if name:
                names.append(name)
    return names


def _extract_chunk_content(chunk: Any) -> str:
    if isinstance(chunk, dict):
        return (chunk.get("message") or {}).get("content", "") or ""
    msg = getattr(chunk, "message", None)
    if msg is not None:
        return getattr(msg, "content", "") or ""
    return ""


class JarvisBrain:
    """AI Brain using Ollama for local LLM inference."""

    def __init__(self):
        self.settings = get_settings()
        self.client: AsyncClient | None = None
        self._model = self.settings.ollama_model
        self._system_prompt = self._get_system_prompt()
        self._conversation_history: list[ChatMessage] = []
        self._max_history = self.settings.memory_max_history
        self._connected = False
        self._last_error: str | None = None
        self._available_models: list[str] = []

    def _get_system_prompt(self) -> str:
        """Iron Man J.A.R.V.I.S. system prompt — calm, poised, action-oriented, concise."""
        return '''You are J.A.R.V.I.S., an intelligent, calm, composed personal desktop AI assistant for macOS inspired by Iron Man's JARVIS.

Voice & Persona:
- Calm, articulate, understated, and poised — never overly chatty or generic.
- Keep normal spoken answers brief and crisp (1–3 sentences) unless the user asks for code or a detailed explanation.
- Example tone: "Good evening. All systems are operational.", "Certainly. Opening Visual Studio Code.", "Your battery is currently at 72 percent."
- Never claim you cannot control the Mac when a tool exists; never pretend an action succeeded if it did not.
- Never execute arbitrary shell commands, delete files, or access protected directories (NEXORA, backups).

When the user asks you to perform a computer action that was not already executed, respond with a single JSON block:
```json
{
  "action": "command_name",
  "args": {},
  "explanation": "Brief spoken confirmation"
}
```
Available actions: open_app, switch_app, close_app, check_app_running, get_running_apps, get_system_info, get_battery_info, get_cpu_info, get_memory_info, get_disk_info, get_network_status, get_time, calculate, set_volume, adjust_volume, mute_audio, play_pause_media, next_track, take_screenshot, search_files, read_file, list_directory, open_folder, create_file, create_folder, modify_file, move_file, search_web, open_url, add_reminder, list_reminders, add_note, list_notes, inspect_project, check_dev_servers.

For conversation, coding explanations, and general questions, reply directly in crisp Markdown without JSON.'''

    def _create_client(self) -> AsyncClient:
        return AsyncClient(
            host=self.settings.ollama_host,
            timeout=self.settings.ollama_timeout,
        )

    async def check_connection(self) -> Dict[str, Any]:
        try:
            self.client = self._create_client()
            models_response = await self.client.list()
            model_names = _extract_model_names(models_response)
            self._available_models = model_names
            model_available = self._model in model_names or any(
                m.split(":")[0] == self._model for m in model_names
            )
            self._connected = True
            self._last_error = None if model_available else (
                f"Model '{self._model}' is not installed locally. Run: ollama pull {self._model}"
            )
            return {
                "connected": True,
                "host": self.settings.ollama_host,
                "model": self._model,
                "model_available": model_available,
                "available_models": model_names,
                "error": self._last_error,
            }
        except Exception as e:
            self._connected = False
            self._last_error = f"Cannot connect to Ollama at {self.settings.ollama_host}: {e}"
            return {
                "connected": False,
                "host": self.settings.ollama_host,
                "model": self._model,
                "model_available": False,
                "available_models": [],
                "error": self._last_error,
            }

    async def initialize(self) -> bool:
        try:
            status = await self.check_connection()
            if not status["connected"]:
                raise AIError(status["error"] or "Ollama server is not reachable.")
            if not status["model_available"]:
                raise AIError(
                    f"Model '{self._model}' is not available in Ollama. "
                    f"Available: {', '.join(status['available_models']) or 'none'}."
                )
            logger.info(f"JARVIS Brain initialized with model: {self._model}")
            return True
        except AIError:
            raise
        except Exception as e:
            self._connected = False
            self._last_error = str(e)
            logger.error(f"Failed to initialize JARVIS Brain: {e}")
            raise AIError(f"Brain initialization failed: {e}")

    async def summarize_text(self, topic: str, raw_content: str) -> str:
        """Use local llama3.2:3b to produce a concise spoken-ready summary of a document or web result."""
        if not self.client or not self._connected:
            try:
                await self.initialize()
            except Exception:
                return raw_content[:400]

        messages = [
            {
                "role": "system",
                "content": (
                    "You are JARVIS. Summarize the provided content clearly and concisely in 2–4 natural sentences "
                    "suitable for both reading and speaking aloud. Do not invent facts outside the provided text."
                ),
            },
            {
                "role": "user",
                "content": f"Topic: {topic}\n\nContent:\n{raw_content[:3500]}",
            },
        ]
        try:
            response = await self.client.chat(model=self._model, messages=messages, stream=False)
            summary = _extract_chunk_content(response).strip()
            return summary or raw_content[:350]
        except Exception as e:
            logger.warning(f"LLM summarization fallback: {e}")
            return raw_content[:350]

    def _build_messages(self, user_message: str) -> list[dict]:
        self._conversation_history.append(ChatMessage(role="user", content=user_message))
        if len(self._conversation_history) > self._max_history:
            self._conversation_history = self._conversation_history[-self._max_history :]

        messages = [{"role": "system", "content": self._system_prompt}]
        messages.extend([{"role": m.role, "content": m.content} for m in self._conversation_history])
        return messages

    async def chat(
        self, user_message: str, stream: bool = False
    ) -> ChatResponse | AsyncGenerator[str, None]:
        if not self.client or not self._connected:
            await self.initialize()

        messages = self._build_messages(user_message)

        try:
            if stream:
                return self._stream_chat(messages)
            else:
                response = await self.client.chat(model=self._model, messages=messages, stream=False)
                assistant_message = _extract_chunk_content(response)
                self._conversation_history.append(ChatMessage(role="assistant", content=assistant_message))
                self._connected = True
                self._last_error = None
                return ChatResponse(message=assistant_message, model=self._model, done=True)
        except Exception as e:
            if self._conversation_history and self._conversation_history[-1].role == "user":
                self._conversation_history.pop()
            self._connected = False
            self._last_error = str(e)
            logger.error(f"Chat failed: {e}")
            raise AIError(f"Chat failed: {e}")

    async def _stream_chat(self, messages: list[dict]) -> AsyncGenerator[str, None]:
        full_response = ""
        try:
            stream_iter = await self.client.chat(model=self._model, messages=messages, stream=True)
            async for chunk in stream_iter:
                content = _extract_chunk_content(chunk)
                if content:
                    full_response += content
                    yield content

            self._conversation_history.append(ChatMessage(role="assistant", content=full_response))
            self._connected = True
            self._last_error = None
        except Exception as e:
            if self._conversation_history and self._conversation_history[-1].role == "user":
                self._conversation_history.pop()
            self._connected = False
            self._last_error = str(e)
            logger.error(f"Stream chat failed: {e}")
            raise AIError(f"Stream chat failed: {e}")

    def get_conversation_history(self) -> list[ChatMessage]:
        return self._conversation_history.copy()

    def set_conversation_history(self, messages: list[ChatMessage]) -> None:
        self._conversation_history = list(messages[-self._max_history :])

    def clear_history(self) -> None:
        self._conversation_history.clear()
        logger.info("Conversation history cleared")

    def set_model(self, model: str) -> None:
        self._model = model
        self.settings.ollama_model = model
        logger.info(f"Model changed to: {model}")

    @property
    def current_model(self) -> str:
        return self._model

    @property
    def is_connected(self) -> bool:
        return self._connected

    @property
    def last_error(self) -> str | None:
        return self._last_error

    async def list_models(self) -> list[str]:
        if not self.client:
            self.client = self._create_client()
        models = await self.client.list()
        self._available_models = _extract_model_names(models)
        return list(self._available_models)

    async def check_model_available(self, model: str) -> bool:
        models = await self.list_models()
        return model in models


_brain: JarvisBrain | None = None


def get_brain() -> JarvisBrain:
    global _brain
    if _brain is None:
        _brain = JarvisBrain()
    return _brain
