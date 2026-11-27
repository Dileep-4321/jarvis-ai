"""Hardware-independent unit tests for JARVIS AI CI execution."""
import sys
import tempfile
from pathlib import Path

import numpy as np
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from app.automation.applications import ApplicationManager
from app.automation.files import FileManager
from app.automation.system_monitor import SystemMonitor
from app.core.brain import JarvisBrain
from app.core.command_router import CommandRouter
from app.core.permissions import PermissionLevel, PermissionManager
from app.core.planner import get_action_planner, strip_wake_prefix
from app.memory.database import MemoryDatabase
from app.voice.audio_manager import resample_audio
from app.voice.text_to_speech import clean_text_for_speech


class TestCISecurityAndPermissions:
    def test_three_tier_permission_levels(self):
        pm = PermissionManager()
        assert pm.check_permission("get_time", {}) == PermissionLevel.SAFE
        assert pm.check_permission("get_system_info", {}) == PermissionLevel.SAFE
        assert pm.check_permission("open_app", {"app_name": "Calculator"}) == PermissionLevel.SAFE

        allowed_file = str(Path("~/Documents/jarvis_ci_dummy.txt").expanduser())
        assert pm.check_permission("create_file", {"path": allowed_file}) == PermissionLevel.CONFIRMATION
        assert pm.check_permission("modify_file", {"path": allowed_file}) == PermissionLevel.CONFIRMATION
        assert pm.check_permission("close_app", {"app_name": "Calculator"}) == PermissionLevel.CONFIRMATION

        assert pm.check_permission("delete_file", {"path": allowed_file}) == PermissionLevel.RESTRICTED
        assert pm.check_permission("shell_execute", {"cmd": "rm -rf /"}) == PermissionLevel.RESTRICTED
        assert pm.check_permission("unknown_command", {}) == PermissionLevel.RESTRICTED

    def test_protected_and_system_paths_blocked(self):
        pm = PermissionManager()
        fm = FileManager()
        assert pm.check_permission("read_file", {"path": "/etc/passwd"}) == PermissionLevel.RESTRICTED
        assert not fm._is_path_allowed(Path("/etc/passwd"))

        nexora_path = Path("~/Desktop/NEXORA/secret.txt").expanduser()
        assert pm.check_permission("read_file", {"path": str(nexora_path)}) == PermissionLevel.RESTRICTED
        assert not fm._is_path_allowed(nexora_path)

    @pytest.mark.asyncio
    async def test_router_enforces_safe_confirm_and_restricted(self):
        router = CommandRouter()
        sm = SystemMonitor()
        router.register_handler("get_time", sm.get_time)

        res_safe = await router.route("get_time", {})
        assert res_safe.success is True
        assert res_safe.permission_level == "safe"

        docs_target = str(Path("~/Documents/_jarvis_ci_confirm.txt").expanduser())
        res_confirm = await router.route("create_file", {"path": docs_target, "content": "hi"}, confirmed=False)
        assert res_confirm.success is False
        assert res_confirm.data and res_confirm.data.get("requires_confirmation") is True

        res_restricted = await router.route("shell_execute", {"cmd": "echo hi"}, confirmed=True)
        assert res_restricted.success is False
        assert res_restricted.permission_level == "restricted"


class TestCIMemoryAndUtilities:
    @pytest.mark.asyncio
    async def test_isolated_sqlite_session_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_db = Path(tmpdir) / "jarvis_ci.db"
            db = MemoryDatabase()
            db.db_path = tmp_db
            await db.initialize()

            sid = "ci_session_01"
            await db.add_conversation("user", "Hello JARVIS", {"session_id": sid})
            await db.add_conversation("assistant", "Hello, how can I assist?", {"session_id": sid})
            await db.set_session_meta(sid, saved=True)
            await db.close()

            db2 = MemoryDatabase()
            db2.db_path = tmp_db
            await db2.initialize()
            restored = await db2.get_session_messages(sid)
            assert len(restored) == 2
            assert restored[0].content == "Hello JARVIS"
            assert restored[1].content == "Hello, how can I assist?"
            await db2.close()

    @pytest.mark.asyncio
    async def test_ollama_offline_graceful_fallback(self):
        brain = JarvisBrain()
        orig_host = brain.settings.ollama_host
        try:
            brain.settings.ollama_host = "http://127.0.0.1:19999"
            status = await brain.check_connection()
            assert status["connected"] is False
            assert status["model_available"] is False
            assert status["error"]
        finally:
            brain.settings.ollama_host = orig_host

    def test_audio_resampling_and_speech_cleaning(self):
        t = np.linspace(0, 1.0, 44100, dtype=np.float32)
        src = np.sin(2 * np.pi * 440.0 * t).astype(np.float32)
        resampled = resample_audio(src, 44100, 16000)
        assert resampled.dtype == np.float32
        assert abs(len(resampled) - 16000) <= 2

        cleaned = clean_text_for_speech("**Hello** `world` ```py\nx=1\n```")
        assert cleaned == "Hello world (code snippet omitted)"

    @pytest.mark.asyncio
    async def test_system_monitor_and_app_allowlist(self):
        sm = SystemMonitor()
        snap = sm.get_snapshot_fast()
        assert snap["ram_total_gb"] > 0.5
        assert 0.0 <= snap["ram_percent"] <= 100.0

        calc_ok = await sm.calculate("15 * 24")
        assert calc_ok.success is True
        assert calc_ok.data["result"] == 360

        calc_bad = await sm.calculate("__import__('os').system('id')")
        assert calc_bad.success is False

        am = ApplicationManager()
        assert am._is_allowed("Safari") is True
        assert am._is_allowed("UnauthorizedFakeApp123") is False


class TestCIActionPlanner:
    def test_strip_wake_prefix_variants(self):
        assert strip_wake_prefix("Hey JARVIS, open Safari") == "open Safari"
        assert strip_wake_prefix("ok jarvis: check battery") == "check battery"
        assert strip_wake_prefix("open Calculator") == "open Calculator"

    def test_multistep_coding_workspace_plan(self):
        planner = get_action_planner()
        plan = planner.plan("Hey JARVIS, prepare my workspace for coding")
        assert plan is not None
        assert len(plan.steps) == 3
        assert plan.steps[0].command == "open_app"
        assert plan.steps[0].args["app_name"] == "Visual Studio Code"
        assert plan.steps[1].command == "inspect_project"
        assert plan.steps[2].command == "check_dev_servers"

    def test_conversational_query_returns_none_for_llm_fallback(self):
        planner = get_action_planner()
        assert planner.plan("Explain quicksort time complexity") is None
