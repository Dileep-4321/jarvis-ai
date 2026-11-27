"""JARVIS V3 Action Planner - Natural-Language Intent Recognition & Multi-Step Execution Planning"""
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional


@dataclass
class ActionStep:
    """Single executable step inside an ExecutionPlan."""

    step_id: int
    title: str
    command: str
    args: dict[str, Any] = field(default_factory=dict)
    status: str = "pending"  # pending, running, done, needs_confirmation, blocked, failed
    result_message: str = ""
    permission_level: str = "safe"
    post_summarize: bool = False


@dataclass
class ExecutionPlan:
    """Ordered single- or multi-step plan generated from a user request."""

    goal: str
    steps: list[ActionStep] = field(default_factory=list)
    follow_up_offer: str = ""


_WAKE_PREFIX_RE = re.compile(r"^\s*(?:hey\s+|ok\s+|okay\s+|hello\s+)?jarvis[\s,:\-]*", re.IGNORECASE)

_APP_ALIASES = {
    "vs code": "Visual Studio Code",
    "vscode": "Visual Studio Code",
    "visual studio code": "Visual Studio Code",
    "code": "Visual Studio Code",
    "chrome": "Google Chrome",
    "google chrome": "Google Chrome",
    "safari": "Safari",
    "terminal": "Terminal",
    "finder": "Finder",
    "calculator": "Calculator",
    "calc": "Calculator",
    "system settings": "System Settings",
    "system preferences": "System Settings",
    "settings": "System Settings",
    "notes": "Notes",
    "music": "Music",
    "mail": "Mail",
    "messages": "Messages",
    "xcode": "Xcode",
}

_FOLDER_ALIASES = {
    "desktop": "~/Desktop",
    "documents": "~/Documents",
    "docs": "~/Documents",
    "downloads": "~/Downloads",
    "projects": "~/Projects",
}

_SITE_ALIASES = {
    "youtube", "google", "github", "gmail", "reddit", "wikipedia",
    "stackoverflow", "chatgpt", "linkedin", "twitter", "x",
}


def strip_wake_prefix(text: str) -> str:
    """Remove leading 'Hey JARVIS,' wake prefix if present."""
    cleaned = _WAKE_PREFIX_RE.sub("", text.strip())
    return cleaned.strip() if cleaned.strip() else text.strip()


def _resolve_app_name(raw: str) -> str:
    cleaned = raw.strip().strip(".?!\"'")
    low = cleaned.lower()
    if low in _APP_ALIASES:
        return _APP_ALIASES[low]
    for alias, canonical in _APP_ALIASES.items():
        if low == alias or low.startswith(alias + " "):
            return canonical
    return cleaned


def _resolve_folder(raw: str) -> str:
    low = raw.strip().lower().strip(".?!\"'")
    for key, path in _FOLDER_ALIASES.items():
        if key in low:
            return path
    return raw.strip().strip(".?!\"'")


class ActionPlanner:
    """Converts voice/text utterances into structured, validated single- or multi-step ExecutionPlans."""

    def plan(self, raw_input: str) -> Optional[ExecutionPlan]:
        """Return an ExecutionPlan if actionable, or None to route to conversational LLM."""
        text = strip_wake_prefix(raw_input)
        if not text:
            return None
        low = text.lower().strip().rstrip(".?!")

        # ------------------------------------------------------------------
        # 1. Multi-step Workflow: Prepare Coding Workspace
        # ------------------------------------------------------------------
        if any(
            phrase in low
            for phrase in (
                "prepare my workspace",
                "prepare workspace",
                "setup my workspace",
                "set up my workspace",
                "workspace for coding",
                "coding workspace",
                "ready for coding",
            )
        ):
            project_match = re.search(r"(?:for|in|folder|project)\s+([~/\w.\-]+)$", text, re.IGNORECASE)
            proj_args: dict[str, Any] = {}
            if project_match and project_match.group(1).lower() not in ("coding", "development", "work"):
                proj_args["path"] = project_match.group(1)

            return ExecutionPlan(
                goal="Prepare coding workspace",
                steps=[
                    ActionStep(1, "Open Visual Studio Code", "open_app", {"app_name": "Visual Studio Code"}),
                    ActionStep(2, "Inspect approved project directory", "inspect_project", proj_args),
                    ActionStep(3, "Check local development servers", "check_dev_servers", {}),
                ],
                follow_up_offer="Would you like me to open Terminal or inspect any specific file?",
            )

        # ------------------------------------------------------------------
        # 2. Compound Requests ("X and Y") — only split when both halves are actionable
        # ------------------------------------------------------------------
        if " and " in low and not any(k in low for k in ("search", "remind", "create file", "note", "summarize")):
            parts = [p.strip() for p in re.split(r"\s+and\s+", text, maxsplit=1) if p.strip()]
            if len(parts) == 2:
                s1 = self._plan_single(parts[0])
                s2 = self._plan_single(parts[1])
                if s1 and s2:
                    s1.step_id = 1
                    s2.step_id = 2
                    return ExecutionPlan(goal=text, steps=[s1, s2])

        # ------------------------------------------------------------------
        # 3. Single-step Action Plan
        # ------------------------------------------------------------------
        step = self._plan_single(text)
        if step is not None:
            step.step_id = 1
            return ExecutionPlan(goal=text, steps=[step])

        return None

    def _plan_single(self, text: str) -> Optional[ActionStep]:
        clean = text.strip().rstrip(".?!")
        low = clean.lower()

        # ---- Restricted / Dangerous actions (always route to PermissionManager so it blocks & audits!) ----
        m_del = re.match(r"^(?:delete|remove|erase)\s+(?:the\s+)?(?:file|document)\s+(.+)$", clean, re.IGNORECASE)
        if m_del:
            return ActionStep(1, f"Delete file {m_del.group(1)}", "delete_file", {"path": m_del.group(1).strip()})

        m_delf = re.match(r"^(?:delete|remove)\s+(?:the\s+)?(?:folder|directory)\s+(.+)$", clean, re.IGNORECASE)
        if m_delf:
            return ActionStep(1, f"Delete folder {m_delf.group(1)}", "delete_folder", {"path": m_delf.group(1).strip()})

        m_shell = re.match(r"^(?:run\s+shell|execute\s+shell|shell\s+command)\s+(.+)$", clean, re.IGNORECASE)
        if m_shell:
            return ActionStep(1, "Execute shell command", "shell_execute", {"command": m_shell.group(1).strip()})

        # ---- Web Search & Summarize ----
        m_websum = re.match(
            r"^(?:search\s+(?:the\s+)?(?:web|google|duckduckgo|online|internet)\s+for|google|look\s+up)\s+(.+?)(?:\s+and\s+summarize(?:\s+(?:it|the\s+results?|a\s+result))?)?$",
            clean,
            re.IGNORECASE,
        )
        if m_websum:
            query = m_websum.group(1).strip()
            wants_summary = "summar" in low
            provider = "google" if low.startswith("google ") or "google" in low.split(" for ")[0] else "duckduckgo"
            return ActionStep(
                1,
                f"Search web for '{query}'",
                "search_web",
                {"query": query, "provider": provider, "open_browser": not wants_summary},
                post_summarize=wants_summary,
            )

        m_url_sum = re.match(r"^summarize\s+(?:the\s+)?(?:page|webpage|website|url)\s+(https?://\S+|\S+\.\S+)$", clean, re.IGNORECASE)
        if m_url_sum:
            return ActionStep(
                1,
                f"Fetch and summarize {m_url_sum.group(1)}",
                "fetch_webpage_text",
                {"url": m_url_sum.group(1).strip()},
                post_summarize=True,
            )

        # ---- Reminders & Personal Assistant ----
        m_rem = re.match(
            r"^(?:remind\s+me\s+to|create\s+(?:a\s+)?reminder(?:\s+to|\s+for)?|add\s+(?:a\s+)?reminder(?:\s+to|\s+for)?|set\s+(?:a\s+)?reminder(?:\s+to|\s+for)?)\s+(.+)$",
            clean,
            re.IGNORECASE,
        )
        if m_rem:
            body = m_rem.group(1).strip()
            due_at = None
            m_due = re.search(r"\s+(?:at|by|on|for)\s+((?:tomorrow|today|tonight|\d{1,2}(?::\d{2})?\s*(?:am|pm)?).*)$", body, re.IGNORECASE)
            if m_due:
                due_at = m_due.group(1).strip()
                body = body[: m_due.start()].strip()
            return ActionStep(1, f"Create reminder: {body}", "add_reminder", {"title": body, "due_at": due_at})

        if any(k in low for k in ("list reminders", "show reminders", "my reminders", "upcoming reminders", "what are my reminders")):
            return ActionStep(1, "List upcoming reminders", "list_reminders", {})

        m_note = re.match(r"^(?:take\s+(?:a\s+)?note|add\s+(?:a\s+)?note|save\s+(?:a\s+)?note|note\s+down)[\s:]+(.+)$", clean, re.IGNORECASE)
        if m_note:
            content = m_note.group(1).strip()
            title = content[:42] + ("…" if len(content) > 42 else "")
            return ActionStep(1, f"Save note: {title}", "add_note", {"title": title, "content": content})

        if any(k in low for k in ("show my notes", "list notes", "my notes", "read my notes")):
            return ActionStep(1, "List saved notes", "list_notes", {})

        # ---- Volume & Media Controls ----
        m_vol = re.search(r"(?:set\s+)?volume\s+(?:to\s+)?(\d{1,3})\s*%?", low)
        if m_vol:
            lvl = int(m_vol.group(1))
            return ActionStep(1, f"Set volume to {lvl}%", "set_volume", {"level": lvl})

        if any(k in low for k in ("volume up", "increase volume", "turn up the volume", "louder", "raise volume")):
            return ActionStep(1, "Increase volume", "adjust_volume", {"delta": 15})

        if any(k in low for k in ("volume down", "decrease volume", "turn down the volume", "lower volume", "quieter")):
            return ActionStep(1, "Decrease volume", "adjust_volume", {"delta": -15})

        if low in ("mute", "mute audio", "mute sound", "mute volume", "silence audio"):
            return ActionStep(1, "Mute system audio", "mute_audio", {"muted": True})

        if low in ("unmute", "unmute audio", "unmute sound", "unmute volume"):
            return ActionStep(1, "Unmute system audio", "mute_audio", {"muted": False})

        if any(k in low for k in ("what is the volume", "current volume", "check volume")):
            return ActionStep(1, "Check volume level", "get_volume", {})

        if any(k in low for k in ("pause music", "play music", "play pause", "resume music", "toggle music")):
            return ActionStep(1, "Toggle media playback", "play_pause_media", {})

        if any(k in low for k in ("next track", "next song", "skip song", "skip track")):
            return ActionStep(1, "Skip to next track", "next_track", {})

        # ---- System Diagnostics & Telemetry ----
        if any(k in low for k in ("battery", "charge level", "power level")) and len(low.split()) <= 10:
            return ActionStep(1, "Check battery status", "get_battery_info", {})

        if any(k in low for k in ("cpu usage", "cpu status", "processor usage")) and "ram" not in low and "battery" not in low:
            return ActionStep(1, "Check CPU usage", "get_cpu_info", {})

        if any(k in low for k in ("ram usage", "memory usage", "how much ram", "how much memory")) and "cpu" not in low:
            return ActionStep(1, "Check memory usage", "get_memory_info", {})

        if any(k in low for k in ("disk space", "disk usage", "storage space", "free space")) and "cpu" not in low:
            return ActionStep(1, "Check disk storage", "get_disk_info", {})

        if any(
            k in low
            for k in (
                "system status",
                "system info",
                "system performance",
                "run diagnostics",
                "diagnostics",
                "check system",
                "status report",
            )
        ):
            return ActionStep(1, "Run full system telemetry scan", "get_system_info", {})

        if any(k in low for k in ("network status", "wifi status", "ip address", "internet status")):
            return ActionStep(1, "Check network status", "get_network_status", {})

        if any(k in low for k in ("what apps are running", "running apps", "active applications", "list running apps")):
            return ActionStep(1, "Check running applications", "get_running_apps", {})

        if any(k in low for k in ("what time", "current time", "tell me the time", "what is the date", "today's date")):
            return ActionStep(1, "Check current date & time", "get_time", {})

        if any(k in low for k in ("take a screenshot", "take screenshot", "capture screen", "screenshot")):
            return ActionStep(1, "Capture desktop screenshot", "take_screenshot", {})

        m_calc = re.match(r"^(?:calculate|compute|what\s+is)\s+([0-9+\-*/().%\s]+)$", clean, re.IGNORECASE)
        if m_calc and any(op in m_calc.group(1) for op in "+-*/%"):
            expr = m_calc.group(1).strip()
            return ActionStep(1, f"Calculate {expr}", "calculate", {"expression": expr})

        # ---- File Assistant (Create, Folder, Search, List, Read, Summarize) ----
        m_cfile = re.match(
            r"^create\s+(?:a\s+)?(?:text\s+)?file\s+(?:called\s+|named\s+)?([^\s]+)(?:\s+(?:in|on|at)\s+([~/\w.\-]+))?(?:\s+with\s+(?:content|text)\s+(.+))?$",
            clean,
            re.IGNORECASE,
        )
        if m_cfile:
            fname = m_cfile.group(1).strip().strip("\"'")
            loc = m_cfile.group(2)
            content = (m_cfile.group(3) or "").strip().strip("\"'")
            if loc:
                base = _resolve_folder(loc)
                target_path = f"{base.rstrip('/')}/{fname}"
            elif "/" in fname or fname.startswith("~"):
                target_path = fname
            else:
                target_path = f"~/Documents/{fname}"
            return ActionStep(
                1,
                f"Create file {target_path}",
                "create_file",
                {"path": target_path, "content": content},
            )

        m_cfold = re.match(
            r"^create\s+(?:a\s+)?(?:folder|directory)\s+(?:called\s+|named\s+)?(.+?)(?:\s+(?:in|on)\s+(desktop|documents|downloads|projects))?$",
            clean,
            re.IGNORECASE,
        )
        if m_cfold:
            folder_name = m_cfold.group(1).strip().strip("\"'")
            loc = m_cfold.group(2)
            if loc:
                target = f"{_resolve_folder(loc)}/{folder_name}"
            elif "/" in folder_name or folder_name.startswith("~"):
                target = folder_name
            else:
                target = f"~/Documents/{folder_name}"
            return ActionStep(1, f"Create folder {target}", "create_folder", {"path": target})

        m_find = re.match(
            r"^(?:find|search\s+for|locate)\s+(?:the\s+)?(?:file|document|files)?\s*(?:called\s+|named\s+)?(.+?)(?:\s+in\s+(?:my\s+)?(desktop|documents|downloads|projects|[~/\w.\-]+))?$",
            clean,
            re.IGNORECASE,
        )
        if m_find and not low.startswith("search the web") and not low.startswith("search google"):
            query = m_find.group(1).strip().strip("\"'")
            if query and query.lower() not in ("my approved files", "files"):
                args: dict[str, Any] = {"query": query}
                if m_find.group(2):
                    args["directory"] = _resolve_folder(m_find.group(2))
                return ActionStep(1, f"Search approved files for '{query}'", "search_files", args)

        m_list = re.match(
            r"^(?:list|show)\s+(?:the\s+)?(?:files|contents|items)?\s*(?:in\s+)?(?:my\s+)?(desktop|documents|downloads|projects|[~/][/\w.\-]+)(?:\s+folder)?$",
            clean,
            re.IGNORECASE,
        )
        if m_list:
            target = _resolve_folder(m_list.group(1))
            return ActionStep(1, f"List directory {target}", "list_directory", {"path": target})

        m_sum_file = re.match(r"^summarize\s+(?:the\s+)?(?:file|document)\s+(.+)$", clean, re.IGNORECASE)
        if m_sum_file:
            fpath = m_sum_file.group(1).strip().strip("\"'")
            return ActionStep(1, f"Read and summarize {fpath}", "read_file", {"path": fpath}, post_summarize=True)

        m_read = re.match(r"^read\s+(?:the\s+)?(?:file|document)\s+(.+)$", clean, re.IGNORECASE)
        if m_read:
            fpath = m_read.group(1).strip().strip("\"'")
            return ActionStep(1, f"Read file {fpath}", "read_file", {"path": fpath})

        # ---- Developer Assistant ----
        if any(k in low for k in ("check dev server", "is dev server running", "check local server", "check servers")):
            return ActionStep(1, "Check local development servers", "check_dev_servers", {})

        m_insp = re.match(r"^inspect\s+(?:the\s+)?(?:project|workspace|directory)\s*(.*)$", clean, re.IGNORECASE)
        if m_insp:
            p = m_insp.group(1).strip()
            return ActionStep(1, "Inspect approved project directory", "inspect_project", {"path": p} if p else {})

        # ---- Applications & Folders & Websites ----
        m_open_folder = re.match(
            r"^open\s+(?:my\s+)?(desktop|documents|downloads|projects)\s+folder$",
            clean,
            re.IGNORECASE,
        )
        if m_open_folder:
            folder_path = _resolve_folder(m_open_folder.group(1))
            return ActionStep(1, f"Open {m_open_folder.group(1).title()} folder", "open_folder", {"path": folder_path})

        m_open = re.match(r"^(?:open|launch|start)\s+(?:the\s+)?(?:app\s+|application\s+|website\s+)?(.+)$", clean, re.IGNORECASE)
        if m_open:
            target = m_open.group(1).strip().strip("\"'")
            t_low = target.lower()
            if t_low in _SITE_ALIASES or target.startswith(("http://", "https://")) or ("." in target and " " not in target):
                return ActionStep(1, f"Open website {target}", "open_url", {"url": target})
            app_name = _resolve_app_name(target)
            return ActionStep(1, f"Open {app_name}", "open_app", {"app_name": app_name})

        m_switch = re.match(r"^switch\s+to\s+(.+)$", clean, re.IGNORECASE)
        if m_switch:
            app_name = _resolve_app_name(m_switch.group(1))
            return ActionStep(1, f"Switch to {app_name}", "switch_app", {"app_name": app_name})

        m_close = re.match(r"^(?:close|quit|exit)\s+(?:the\s+)?(?:app\s+|application\s+)?(.+)$", clean, re.IGNORECASE)
        if m_close:
            app_name = _resolve_app_name(m_close.group(1))
            return ActionStep(1, f"Close {app_name}", "close_app", {"app_name": app_name})

        m_chk = re.match(r"^is\s+(.+?)\s+running$", clean, re.IGNORECASE)
        if m_chk:
            app_name = _resolve_app_name(m_chk.group(1))
            return ActionStep(1, f"Check if {app_name} is running", "check_app_running", {"app_name": app_name})

        return None


_planner: ActionPlanner | None = None


def get_action_planner() -> ActionPlanner:
    global _planner
    if _planner is None:
        _planner = ActionPlanner()
    return _planner
