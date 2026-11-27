"""JARVIS V3 Assistant - Action-Planning Coordinator connecting Voice, Planner, Router, Tools & LLM"""
import asyncio
import json
import re
from dataclasses import dataclass, field
from typing import Optional, Callable, Any
from app.core.brain import get_brain, ChatMessage
from app.core.command_router import get_command_router, CommandResult
from app.core.permissions import get_permission_manager
from app.core.planner import get_action_planner, ExecutionPlan, ActionStep, strip_wake_prefix
from app.utils.logger import get_logger
from app.utils.error_handler import JarvisError, AIError

logger = get_logger(__name__)


@dataclass
class AssistantResponse:
    """Response from the assistant."""

    text: str
    spoken: bool = False
    spoken_text: str = ""
    command_executed: bool = False
    command_result: Optional[CommandResult] = None
    state: str = "idle"
    error: Optional[str] = None
    ollama_offline: bool = False
    plan_steps: list[dict[str, Any]] = field(default_factory=list)


class JarvisAssistant:
    """Main JARVIS V3 coordinator: Intent -> Plan -> Permission Check -> Execute -> Verify -> Speak."""

    def __init__(self):
        self.brain = get_brain()
        self.router = get_command_router()
        self.permission_manager = get_permission_manager()
        self.planner = get_action_planner()
        self._listening = False
        self._processing = False
        self._current_state = "idle"
        self._handlers_registered = False
        self._recent_commands: list[str] = []

    @property
    def state(self) -> str:
        return self._current_state

    @property
    def recent_commands(self) -> list[str]:
        return list(self._recent_commands)

    def _set_state(self, state: str) -> None:
        self._current_state = state
        logger.debug(f"Assistant state changed to: {state}")

    async def initialize(self) -> bool:
        """Initialize all components and register every real macOS/assistant tool handler."""
        if not self._handlers_registered:
            await self._register_automation_handlers()

        try:
            await self.brain.initialize()
            logger.info("JARVIS Assistant initialized successfully")
            return True
        except Exception as e:
            logger.error(f"Assistant initialization failed: {e}")
            raise JarvisError(f"Initialization failed: {e}")

    async def _register_automation_handlers(self) -> None:
        """Register all real tool handlers on the authoritative CommandRouter."""
        from app.automation.applications import get_application_manager
        from app.automation.files import get_file_manager
        from app.automation.system_monitor import get_system_monitor
        from app.automation.mac_controls import get_mac_controls
        from app.automation.browser import get_browser_manager
        from app.automation.personal import get_personal_assistant
        from app.automation.developer import get_developer_assistant

        self.app_manager = get_application_manager()
        self.file_manager = get_file_manager()
        self.system_monitor = get_system_monitor()
        self.mac_controls = get_mac_controls()
        self.browser_manager = get_browser_manager()
        self.personal = get_personal_assistant()
        self.developer = get_developer_assistant()

        # Applications
        self.router.register_handler("open_app", self.app_manager.open_app)
        self.router.register_handler("check_app_running", self.app_manager.check_app_running)
        self.router.register_handler("switch_app", self.app_manager.switch_app)
        self.router.register_handler("close_app", self.app_manager.close_app)
        self.router.register_handler("get_running_apps", self.mac_controls.get_running_apps)

        # System & macOS Controls
        self.router.register_handler("get_system_info", self.system_monitor.get_system_info)
        self.router.register_handler("get_battery_info", self.system_monitor.get_battery_info)
        self.router.register_handler("get_cpu_info", self.system_monitor.get_cpu_info)
        self.router.register_handler("get_memory_info", self.system_monitor.get_memory_info)
        self.router.register_handler("get_disk_info", self.system_monitor.get_disk_info)
        self.router.register_handler("get_time", self.system_monitor.get_time)
        self.router.register_handler("calculate", self.system_monitor.calculate)
        self.router.register_handler("get_volume", self.mac_controls.get_volume)
        self.router.register_handler("set_volume", self.mac_controls.set_volume)
        self.router.register_handler("adjust_volume", self.mac_controls.adjust_volume)
        self.router.register_handler("mute_audio", self.mac_controls.mute_audio)
        self.router.register_handler("play_pause_media", self.mac_controls.play_pause_media)
        self.router.register_handler("next_track", self.mac_controls.next_track)
        self.router.register_handler("get_network_status", self.mac_controls.get_network_status)
        self.router.register_handler("take_screenshot", self.mac_controls.take_screenshot)

        # Files
        self.router.register_handler("search_files", self.file_manager.search_files)
        self.router.register_handler("read_file", self.file_manager.read_file)
        self.router.register_handler("list_directory", self.file_manager.list_directory)
        self.router.register_handler("open_folder", self.mac_controls.open_folder)
        self.router.register_handler("create_file", self.file_manager.create_file)
        self.router.register_handler("modify_file", self.file_manager.modify_file)
        self.router.register_handler("create_folder", self.file_manager.create_folder)
        self.router.register_handler("move_file", self.file_manager.move_file)

        # Browser Assistant
        self.router.register_handler("search_web", self.browser_manager.search_web)
        self.router.register_handler("open_url", self.browser_manager.open_url)
        self.router.register_handler("fetch_webpage_text", self.browser_manager.fetch_webpage_text)

        # Personal Assistant
        self.router.register_handler("add_reminder", self.personal.add_reminder)
        self.router.register_handler("list_reminders", self.personal.list_reminders)
        self.router.register_handler("complete_reminder", self.personal.complete_reminder)
        self.router.register_handler("add_note", self.personal.add_note)
        self.router.register_handler("list_notes", self.personal.list_notes)
        self.router.register_handler("delete_note", self.personal.delete_note)
        self.router.register_handler("send_notification", self.personal.send_notification)

        # Developer Assistant
        self.router.register_handler("inspect_project", self.developer.inspect_project)
        self.router.register_handler("check_dev_servers", self.developer.check_dev_servers)

        self._handlers_registered = True

    def _parse_ai_response(self, response: str) -> tuple[str, Optional[dict]]:
        json_pattern = r"```json\s*(\{.*?\})\s*```"
        match = re.search(json_pattern, response, re.DOTALL)
        if match:
            try:
                command_data = json.loads(match.group(1))
                clean_text = re.sub(json_pattern, "", response, flags=re.DOTALL).strip()
                if isinstance(command_data, dict) and "action" in command_data:
                    return clean_text, command_data
            except json.JSONDecodeError:
                pass

        stripped = response.strip()
        if stripped.startswith("{") and stripped.endswith("}"):
            try:
                command_data = json.loads(stripped)
                if isinstance(command_data, dict) and "action" in command_data:
                    return "", command_data
            except json.JSONDecodeError:
                pass

        return stripped, None

    def _format_jarvis_result(self, action: str, result: CommandResult) -> tuple[str, str]:
        """Return (display_markdown, concise_spoken_text) in authentic JARVIS tone."""
        if not result.success:
            if isinstance(result.data, dict) and result.data.get("requires_confirmation"):
                return (
                    f"That operation (`{action}`) requires your approval before I proceed.",
                    "That operation requires your approval.",
                )
            if result.permission_level == "restricted":
                return (
                    f"That operation (`{action}`) is restricted under security policy and was blocked.",
                    "I cannot perform that action. It is restricted under security policy.",
                )
            return result.message, result.message

        d = result.data if isinstance(result.data, dict) else {}

        if action == "open_app":
            app = d.get("app", "the application")
            msg = f"Certainly. Opening {app} now."
            return msg, msg

        if action == "switch_app":
            app = d.get("app", "the application")
            msg = f"Switching to {app}."
            return msg, msg

        if action == "get_battery_info":
            pct = d.get("percent")
            if pct is None:
                return "Battery telemetry is not available on this power source.", "Battery telemetry is unavailable."
            state = "and charging" if d.get("charging") else "on battery power"
            msg = f"Your battery is currently at {pct:.0f} percent, {state}."
            return msg, msg

        if action == "get_cpu_info":
            pct = d.get("percent", 0)
            cores = d.get("count", 0)
            msg = f"CPU usage is currently at {pct:.1f} percent across {cores} cores."
            return msg, msg

        if action == "get_memory_info":
            used = d.get("used_gb", 0)
            total = d.get("total_gb", 0)
            pct = d.get("percent", 0)
            msg = f"Memory usage is at {pct:.1f} percent ({used:.1f} of {total:.1f} GB used)."
            return msg, msg

        if action == "get_disk_info":
            free = d.get("free_gb", 0)
            total = d.get("total_gb", 0)
            pct = d.get("percent", 0)
            msg = f"You have {free:.1f} GB free out of {total:.1f} GB ({pct:.1f} percent used)."
            return msg, msg

        if action == "get_system_info":
            ram_used = d.get("ram_used", 0) / (1024**3)
            ram_total = d.get("ram_total", 0) / (1024**3)
            disk_free = d.get("disk_free", 0) / (1024**3)
            disk_total = d.get("disk_total", 0) / (1024**3)
            bat = d.get("battery_percent")
            bat_str = f"{bat:.0f}% ({'Charging' if d.get('battery_charging') else 'On Battery'})" if bat is not None else "N/A"
            display = (
                f"**System Telemetry**\n"
                f"- **CPU:** {d.get('cpu_percent', 0):.1f}% ({d.get('cpu_count', 0)} cores)\n"
                f"- **Memory:** {ram_used:.2f} / {ram_total:.2f} GB ({d.get('ram_percent', 0):.1f}%)\n"
                f"- **Disk:** {disk_free:.1f} GB free of {disk_total:.1f} GB ({d.get('disk_percent', 0):.1f}% used)\n"
                f"- **Battery:** {bat_str}"
            )
            spoken = (
                f"All systems are operational. CPU is at {d.get('cpu_percent', 0):.0f} percent, "
                f"memory at {d.get('ram_percent', 0):.0f} percent, with {disk_free:.0f} gigabytes of free disk space"
                + (f", and battery at {bat:.0f} percent." if bat is not None else ".")
            )
            return display, spoken

        if action == "search_files":
            files = d.get("files", [])
            query = d.get("query", "")
            if not files:
                msg = f"I found no matching files for '{query}' in your approved directories."
                return msg, msg
            lines = [f"I found **{len(files)}** matching item(s) for `{query}`:"]
            for item in files[:12]:
                icon = "📁" if item.get("is_directory") else "📄"
                lines.append(f"- {icon} `{item.get('path')}`")
            if len(files) > 12:
                lines.append(f"- *…and {len(files) - 12} more*")
            spoken = (
                f"I found {len(files)} matching document{'s' if len(files) != 1 else ''} for {query}. "
                f"The first match is {files[0].get('name')}. Would you like me to read or open it?"
            )
            return "\n".join(lines), spoken

        if action == "list_directory":
            items = d.get("items", [])
            lines = [f"**Directory `{d.get('path')}`** ({len(items)} items):"]
            for item in items[:20]:
                icon = "📁" if item.get("is_directory") else "📄"
                lines.append(f"- {icon} {item.get('name')}")
            if len(items) > 20:
                lines.append(f"- *…and {len(items) - 20} more*")
            spoken = f"Listed {len(items)} items in {d.get('path', 'the folder')}."
            return "\n".join(lines), spoken

        if action == "read_file":
            content = d.get("content", "")
            display = f"**{result.message}** (`{d.get('path')}`)\n\n```\n{content[:3000]}\n```"
            return display, f"I've loaded {result.message} on screen."

        if action == "search_web":
            results = d.get("results", [])
            if results:
                spoken = f"I found {len(results)} web results for {d.get('query')}. Top result: {results[0].get('title')}."
            else:
                spoken = result.message
            return result.message, spoken

        return result.message, result.message

    async def execute_plan(
        self,
        plan: ExecutionPlan,
        on_step_update: Optional[Callable[[ActionStep], None]] = None,
    ) -> AssistantResponse:
        """Execute a single- or multi-step ExecutionPlan through CommandRouter with live step updates."""
        if not self._handlers_registered:
            await self._register_automation_handlers()

        display_parts: list[str] = []
        spoken_parts: list[str] = []
        last_result: Optional[CommandResult] = None
        step_dicts: list[dict[str, Any]] = []

        for step in plan.steps:
            step.status = "running"
            if on_step_update:
                on_step_update(step)

            res = await self.router.route(step.command, step.args)
            last_result = res
            step.permission_level = res.permission_level

            if isinstance(res.data, dict) and res.data.get("requires_confirmation"):
                step.status = "needs_confirmation"
                step.result_message = res.message
                if on_step_update:
                    on_step_update(step)
                disp, spk = self._format_jarvis_result(step.command, res)
                display_parts.append(disp)
                spoken_parts.append(spk)
                step_dicts.append(vars(step).copy())
                break

            if res.permission_level == "restricted":
                step.status = "blocked"
                step.result_message = res.message
            elif res.success:
                step.status = "done"
                step.result_message = res.message
            else:
                step.status = "failed"
                step.result_message = res.message

            # Optional LLM summarization step (e.g. "search web for X and summarize" or "summarize file Y")
            if res.success and step.post_summarize:
                raw_to_sum = ""
                if isinstance(res.data, dict):
                    if "content" in res.data:
                        raw_to_sum = str(res.data["content"])
                    elif "results" in res.data and res.data["results"]:
                        raw_to_sum = "\n".join(
                            f"{r.get('title')}: {r.get('snippet')}" for r in res.data["results"][:5]
                        )
                if raw_to_sum:
                    summary = await self.brain.summarize_text(step.title, raw_to_sum)
                    disp = f"**Summary — {step.title}**\n\n{summary}"
                    if step.command == "search_web" and res.message:
                        disp += f"\n\n{res.message}"
                    spk = summary
                else:
                    disp, spk = self._format_jarvis_result(step.command, res)
            else:
                disp, spk = self._format_jarvis_result(step.command, res)

            display_parts.append(disp)
            spoken_parts.append(spk)
            step_dicts.append(vars(step).copy())

            if on_step_update:
                on_step_update(step)

            # Record context for follow-up conversation continuity
            self.brain._conversation_history.append(
                ChatMessage(role="system", content=f"Action '{step.command}' ({step.status}): {res.message[:240]}")
            )

        if plan.follow_up_offer and all(s.get("status") == "done" for s in step_dicts):
            display_parts.append(plan.follow_up_offer)
            spoken_parts.append(plan.follow_up_offer)

        final_display = "\n\n".join(p for p in display_parts if p)
        final_spoken = " ".join(p for p in spoken_parts if p)

        self._set_state("speaking")
        return AssistantResponse(
            text=final_display,
            spoken_text=final_spoken,
            command_executed=True,
            command_result=last_result,
            state="speaking",
            plan_steps=step_dicts,
        )

    async def process_text(self, user_input: str) -> AssistantResponse:
        return await self.process_text_stream(user_input, on_token=None, on_step_update=None)

    async def process_text_stream(
        self,
        user_input: str,
        on_token: Optional[Callable[[str], None]] = None,
        on_step_update: Optional[Callable[[ActionStep], None]] = None,
    ) -> AssistantResponse:
        """Full V3 Pipeline: Intent -> ActionPlan -> Permission Check -> Execute -> Verify -> Speak (or LLM Stream)."""
        if self._processing:
            return AssistantResponse(
                text="I'm already processing a request. One moment.",
                spoken_text="One moment, please.",
                state="processing",
            )

        self._set_state("processing")
        self._processing = True
        cleaned_input = strip_wake_prefix(user_input)

        if cleaned_input:
            self._recent_commands = [cleaned_input] + [c for c in self._recent_commands if c != cleaned_input]
            self._recent_commands = self._recent_commands[:12]

        try:
            # 1. Fast-Path Real Action Planning (instant, deterministic, 100% security-checked!)
            plan = self.planner.plan(cleaned_input)
            if plan is not None and plan.steps:
                self._set_state("executing")
                self.brain._conversation_history.append(ChatMessage(role="user", content=cleaned_input))
                resp = await self.execute_plan(plan, on_step_update=on_step_update)
                self.brain._conversation_history.append(ChatMessage(role="assistant", content=resp.text))
                return resp

            # 2. Conversational / Reasoning / Coding / Unmatched requests -> Ollama llama3.2:3b
            self._set_state("thinking")
            if on_token is not None:
                stream_gen = await self.brain.chat(cleaned_input, stream=True)
                full_raw = ""
                prefix_buf = ""
                decided = False
                is_json_command = False

                async for token in stream_gen:
                    full_raw += token
                    if not decided:
                        prefix_buf += token
                        stripped = prefix_buf.lstrip()
                        if len(stripped) >= 12 or ("\n" in stripped and len(stripped) >= 3):
                            decided = True
                            if stripped.startswith("```json") or stripped.startswith("{"):
                                is_json_command = True
                            else:
                                on_token(prefix_buf)
                    else:
                        if not is_json_command:
                            on_token(token)

                if not decided and prefix_buf:
                    stripped = prefix_buf.lstrip()
                    if not (stripped.startswith("```json") or stripped.startswith("{")):
                        on_token(prefix_buf)

                raw_reply = full_raw
            else:
                ai_response = await self.brain.chat(cleaned_input, stream=False)
                raw_reply = ai_response.message

            # Check if LLM emitted a structured JSON tool action
            clean_text, cmd_data = self._parse_ai_response(raw_reply)
            if cmd_data and "action" in cmd_data:
                action = cmd_data.get("action")
                args = cmd_data.get("args", {}) or {}
                if action != "answer_question":
                    llm_plan = ExecutionPlan(
                        goal=cleaned_input,
                        steps=[ActionStep(1, f"Execute {action}", action, args)],
                    )
                    return await self.execute_plan(llm_plan, on_step_update=on_step_update)

            final_text = clean_text or raw_reply
            self._set_state("speaking")
            return AssistantResponse(
                text=final_text,
                spoken_text=final_text,
                state="speaking",
            )

        except AIError as e:
            logger.error(f"AI error during processing: {e}")
            self._set_state("error")
            return AssistantResponse(
                text=f"Ollama AI is currently unavailable: {e}\n\nNote: Direct system commands (apps, battery, volume, reminders, files) still work locally. Start Ollama (`ollama serve`) and click **Retry Connection** for full AI chat.",
                spoken_text="The local language model is offline, though direct system commands remain operational.",
                state="error",
                error=str(e),
                ollama_offline=True,
            )
        except Exception as e:
            logger.error(f"Text processing failed: {e}")
            self._set_state("error")
            return AssistantResponse(
                text=f"I encountered an error: {e}",
                spoken_text="I encountered an error executing that request.",
                state="error",
                error=str(e),
            )
        finally:
            self._processing = False
            if self._current_state not in ("error", "speaking"):
                self._set_state("idle")

    async def process_command_with_confirmation(
        self, command: str, args: dict, confirmed: bool
    ) -> CommandResult:
        if not self._handlers_registered:
            await self._register_automation_handlers()
        if not confirmed:
            return CommandResult(
                success=False,
                message=f"Understood. Action '{command}' was cancelled.",
                requires_tts=False,
            )
        return await self.router.route(command, args, confirmed=True)

    def set_listening(self, listening: bool) -> None:
        self._listening = listening
        if listening:
            self._set_state("listening")
        elif self._current_state == "listening":
            self._set_state("idle")

    def is_listening(self) -> bool:
        return self._listening

    def clear_conversation(self) -> None:
        self.brain.clear_history()

    def get_available_commands(self) -> dict:
        return self.router.get_available_commands()


_assistant: JarvisAssistant | None = None


def get_assistant() -> JarvisAssistant:
    global _assistant
    if _assistant is None:
        _assistant = JarvisAssistant()
    return _assistant
