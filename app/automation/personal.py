"""JARVIS AI Personal Assistant - Reminders, Notes, Task Lists, and macOS Notifications"""
import asyncio
import json
import uuid
from datetime import datetime
from typing import Optional

from app.core.command_router import CommandResult
from app.memory.database import get_database
from app.utils.logger import get_logger
from app.utils.error_handler import handle_async_errors

logger = get_logger(__name__)

NOTE_PREFIX = "note:"


class PersonalAssistant:
    """Manages reminders, notes, daily tasks, and macOS desktop notifications (schema-preserving SQLite)."""

    def __init__(self):
        self.db = get_database()

    # ---- Reminders (stored in existing `reminders` table) ----
    @handle_async_errors(default_return=CommandResult(success=False, message="Failed to create reminder"))
    async def add_reminder(self, title: str, description: str = "", due_at: Optional[str] = None) -> CommandResult:
        clean = (title or "").strip()
        if not clean:
            return CommandResult(success=False, message="Please tell me what you would like to be reminded about.")
        rid = await self.db.add_reminder(clean, description=description, due_at=due_at)
        due_note = f" for {due_at}" if due_at else ""
        return CommandResult(
            success=True,
            message=f"Reminder saved{due_note}: \"{clean}\".",
            data={"id": rid, "title": clean, "due_at": due_at},
        )

    @handle_async_errors(default_return=CommandResult(success=False, message="Failed to list reminders"))
    async def list_reminders(self, include_completed: bool = False) -> CommandResult:
        items = await self.db.get_reminders(include_completed=include_completed)
        if not items:
            return CommandResult(
                success=True,
                message="You have no active reminders right now.",
                data={"reminders": []},
            )
        lines = []
        for r in items[:20]:
            mark = "✓" if r.get("completed") else "•"
            due = f" (due {r['due_at']})" if r.get("due_at") else ""
            lines.append(f"{mark} [#{r['id']}] {r['title']}{due}")
        return CommandResult(
            success=True,
            message=f"You have {len(items)} reminder(s):\n" + "\n".join(lines),
            data={"reminders": items},
        )

    @handle_async_errors(default_return=CommandResult(success=False, message="Failed to complete reminder"))
    async def complete_reminder(self, reminder_id: int) -> CommandResult:
        ok = await self.db.complete_reminder(int(reminder_id))
        if ok:
            return CommandResult(
                success=True,
                message=f"Marked reminder #{reminder_id} as completed.",
                data={"id": int(reminder_id), "completed": True},
            )
        return CommandResult(success=False, message=f"Reminder #{reminder_id} was not found.")

    # ---- Personal Notes (stored in existing `preferences` table under `note:<id>`) ----
    @handle_async_errors(default_return=CommandResult(success=False, message="Failed to save note"))
    async def add_note(self, title: str, content: str = "") -> CommandResult:
        clean_title = (title or "").strip() or f"Note {datetime.now().strftime('%H:%M')}"
        clean_content = (content or "").strip() or clean_title
        nid = uuid.uuid4().hex[:8]
        payload = {
            "id": nid,
            "title": clean_title,
            "content": clean_content,
            "updated_at": datetime.now().isoformat(timespec="seconds"),
        }
        await self.db.set_preference(f"{NOTE_PREFIX}{nid}", json.dumps(payload))
        return CommandResult(
            success=True,
            message=f"Note saved: \"{clean_title}\".",
            data=payload,
        )

    @handle_async_errors(default_return=CommandResult(success=False, message="Failed to list notes"))
    async def list_notes(self) -> CommandResult:
        prefs = await self.db.get_all_preferences()
        notes = []
        for k, v in prefs.items():
            if k.startswith(NOTE_PREFIX):
                try:
                    notes.append(json.loads(v))
                except Exception:
                    continue
        notes.sort(key=lambda n: n.get("updated_at", ""), reverse=True)
        if not notes:
            return CommandResult(success=True, message="You have no saved notes yet.", data={"notes": []})
        lines = [f"- **{n['title']}**: {n['content'][:80]}" for n in notes[:15]]
        return CommandResult(
            success=True,
            message=f"You have {len(notes)} saved note(s):\n" + "\n".join(lines),
            data={"notes": notes},
        )

    @handle_async_errors(default_return=CommandResult(success=False, message="Failed to delete note"))
    async def delete_note(self, note_id: str) -> CommandResult:
        ok = await self.db.delete_preference(f"{NOTE_PREFIX}{note_id}")
        if ok:
            return CommandResult(success=True, message=f"Deleted note {note_id}.", data={"id": note_id})
        return CommandResult(success=False, message=f"Note {note_id} not found.")

    # ---- macOS Desktop Notification ----
    @handle_async_errors(default_return=CommandResult(success=False, message="Notification failed"))
    async def send_notification(self, title: str, message: str) -> CommandResult:
        safe_title = title.replace('"', '\\"')
        safe_msg = message.replace('"', '\\"')
        script = f'display notification "{safe_msg}" with title "{safe_title}"'
        proc = await asyncio.create_subprocess_exec(
            "osascript",
            "-e",
            script,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await proc.communicate()
        if proc.returncode == 0:
            return CommandResult(
                success=True,
                message=f"Notification displayed: {title}",
                data={"title": title, "message": message},
            )
        return CommandResult(success=False, message=f"Notification error: {stderr.decode(errors='replace').strip()}")


_personal_assistant: PersonalAssistant | None = None


def get_personal_assistant() -> PersonalAssistant:
    global _personal_assistant
    if _personal_assistant is None:
        _personal_assistant = PersonalAssistant()
    return _personal_assistant
