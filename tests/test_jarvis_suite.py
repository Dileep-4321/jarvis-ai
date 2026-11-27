"""Comprehensive Automated Verification Suite for JARVIS AI"""
import os
import sys
import wave
import sqlite3
import tempfile
import subprocess
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from app.core.config import get_settings, reset_settings
from app.core.permissions import PermissionManager, PermissionLevel
from app.core.command_router import CommandRouter
from app.core.brain import JarvisBrain
from app.core.assistant import JarvisAssistant
from app.automation.files import FileManager
from app.automation.system_monitor import SystemMonitor
from app.automation.applications import ApplicationManager
from app.memory.database import MemoryDatabase
from app.memory.conversation import ConversationManager
from app.voice.audio_manager import AudioManager, resample_audio
from app.voice.speech_to_text import SpeechToText
from app.voice.text_to_speech import TextToSpeech, clean_text_for_speech


# ==============================================================================
# 1. SECURITY & PERMISSION TESTS
# ==============================================================================
class TestSecurityPermissions:
    def test_three_tier_levels(self):
        pm = PermissionManager()
        assert pm.check_permission("get_time", {}) == PermissionLevel.SAFE
        assert pm.check_permission("get_system_info", {}) == PermissionLevel.SAFE
        assert pm.check_permission("open_app", {"app_name": "Calculator"}) == PermissionLevel.SAFE

        allowed_file = str(Path("~/Documents/jarvis_test_dummy.txt").expanduser())
        assert pm.check_permission("create_file", {"path": allowed_file}) == PermissionLevel.CONFIRMATION
        assert pm.check_permission("modify_file", {"path": allowed_file}) == PermissionLevel.CONFIRMATION
        assert pm.check_permission("close_app", {"app_name": "Calculator"}) == PermissionLevel.CONFIRMATION

        assert pm.check_permission("delete_file", {"path": allowed_file}) == PermissionLevel.RESTRICTED
        assert pm.check_permission("shell_execute", {"cmd": "rm -rf /"}) == PermissionLevel.RESTRICTED
        assert pm.check_permission("unknown_command", {}) == PermissionLevel.RESTRICTED

    def test_unauthorized_and_protected_folders_blocked(self):
        pm = PermissionManager()
        fm = FileManager()

        # Unauthorized system folder
        assert pm.check_permission("read_file", {"path": "/etc/passwd"}) == PermissionLevel.RESTRICTED
        assert not fm._is_path_allowed(Path("/etc/passwd"))

        # Protected NEXORA folder (even though ~/Desktop is in ALLOWED_DIRECTORIES!)
        nexora_path = Path("~/Desktop/NEXORA/secret.txt").expanduser()
        assert pm.check_permission("read_file", {"path": str(nexora_path)}) == PermissionLevel.RESTRICTED
        assert pm.check_permission("list_directory", {"path": str(nexora_path.parent)}) == PermissionLevel.RESTRICTED
        assert not fm._is_path_allowed(nexora_path)

        # Protected backup folder
        backup_path = Path("~/Desktop/JARVIS_Backup/main.py").expanduser()
        assert not fm._is_path_allowed(backup_path)

        # Approved folder allowed
        docs_dir = Path("~/Documents").expanduser()
        if docs_dir.exists():
            assert fm._is_path_allowed(docs_dir / "example_note.txt")

    @pytest.mark.asyncio
    async def test_router_enforces_confirmation_and_restricted(self):
        router = CommandRouter()
        sm = SystemMonitor()
        router.register_handler("get_time", sm.get_time)

        # SAFE succeeds
        res_safe = await router.route("get_time", {})
        assert res_safe.success is True
        assert res_safe.permission_level == "safe"

        # CONFIRMATION blocks without confirmed=True
        docs_target = str(Path("~/Documents/_jarvis_nonexistent_confirm_check.txt").expanduser())
        res_confirm = await router.route("create_file", {"path": docs_target, "content": "hi"}, confirmed=False)
        assert res_confirm.success is False
        assert res_confirm.data and res_confirm.data.get("requires_confirmation") is True

        # RESTRICTED always blocked even if confirmed=True
        res_restricted = await router.route("shell_execute", {"cmd": "echo hi"}, confirmed=True)
        assert res_restricted.success is False
        assert res_restricted.permission_level == "restricted"


# ==============================================================================
# 2. MEMORY & EXISTING DATABASE PRESERVATION TESTS
# ==============================================================================
class TestMemoryPersistence:
    @pytest.mark.asyncio
    async def test_existing_database_intact_and_session_roundtrip(self):
        # Verify production jarvis.db still has original rows and exact schema
        prod_db = PROJECT_ROOT / "data" / "jarvis.db"
        assert prod_db.exists()
        conn = sqlite3.connect(str(prod_db))
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"conversations", "preferences", "projects", "reminders"}.issubset(tables)
        count = conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0]
        conn.close()
        assert count >= 4  # Original 4 rows preserved!

        # Test isolated temp DB for full save -> close -> reopen -> restore roundtrip
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_db_path = Path(tmpdir) / "test_jarvis.db"
            db = MemoryDatabase()
            db.db_path = tmp_db_path
            await db.initialize()

            # Insert legacy row (no session_id) + new session rows
            await db.add_conversation("user", "Legacy hello", {})
            sid = "conv_test_roundtrip_01"
            await db.add_conversation("user", "What is Python?", {"session_id": sid})
            await db.add_conversation("assistant", "Python is a language.", {"session_id": sid})
            await db.set_session_meta(sid, saved=True)
            await db.close()

            # Reopen fresh instance (simulating application restart)
            db2 = MemoryDatabase()
            db2.db_path = tmp_db_path
            await db2.initialize()
            sessions = await db2.list_sessions()
            assert len(sessions) == 2
            saved_sessions = await db2.list_sessions(saved_only=True)
            assert len(saved_sessions) == 1
            assert saved_sessions[0].session_id == sid

            restored = await db2.get_session_messages(sid)
            assert len(restored) == 2
            assert restored[0].content == "What is Python?"
            assert restored[1].content == "Python is a language."
            await db2.close()


# ==============================================================================
# 3. AI / OLLAMA INTEGRATION & OFFLINE HANDLING TESTS
# ==============================================================================
class TestAIIntegration:
    @pytest.mark.asyncio
    async def test_ollama_connection_and_live_prompt(self):
        brain = JarvisBrain()
        status = await brain.check_connection()
        assert status["connected"] is True
        assert status["model"] == "llama3.2:3b"
        assert status["model_available"] is True

        assistant = JarvisAssistant()
        await assistant.initialize()
        tokens: list[str] = []
        resp = await assistant.process_text_stream(
            "Reply with exactly two words: System Ready.",
            on_token=lambda tok: tokens.append(tok),
        )
        assert resp.ollama_offline is False
        assert len(resp.text.strip()) > 0
        assert len(tokens) > 0

    @pytest.mark.asyncio
    async def test_ollama_offline_graceful_error(self):
        brain = JarvisBrain()
        brain.settings.ollama_host = "http://127.0.0.1:19999"
        status = await brain.check_connection()
        assert status["connected"] is False
        assert status["model_available"] is False
        assert status["error"]

        assistant = JarvisAssistant()
        assistant.brain = brain
        resp = await assistant.process_text("Hello?")
        assert resp.ollama_offline is True
        assert resp.state == "error"
        assert "unavailable" in resp.text.lower()
        # Restore host
        brain.settings.ollama_host = "http://localhost:11434"


# ==============================================================================
# 4. VOICE PIPELINE (MIC, RESAMPLING, WHISPER STT, TTS) TESTS
# ==============================================================================
class TestVoicePipeline:
    @pytest.mark.asyncio
    async def test_microphone_device_and_capture(self):
        am = AudioManager()
        devices = am.list_devices()
        assert len(devices) >= 1
        info = am.get_device_info()
        assert info["available"] is True

        res = await am.test_microphone(duration=0.6)
        assert res["success"] is True
        assert res["samples"] > 4000
        assert res["sample_rate"] == 16000

    def test_resampling_to_16k(self):
        t = np.linspace(0, 1.0, 44100, dtype=np.float32)
        sine = np.sin(2 * np.pi * 440.0 * t).astype(np.float32)
        out = resample_audio(sine, 44100, 16000)
        assert out.dtype == np.float32
        assert abs(len(out) - 16000) <= 2

    @pytest.mark.asyncio
    async def test_whisper_silence_rejected_honestly(self):
        stt = SpeechToText()
        # Pure silence -> must return empty text, never fabricate
        silence = np.zeros(16000 * 2, dtype=np.float32)
        res = await stt.transcribe(silence)
        assert res.text == ""
        assert res.error is not None

        # Very quiet white noise -> must not fabricate text
        rng = np.random.default_rng(42)
        quiet_noise = (rng.normal(0, 0.001, 16000 * 2)).astype(np.float32)
        res2 = await stt.transcribe(quiet_noise)
        assert res2.text == ""

    @pytest.mark.asyncio
    async def test_whisper_transcribes_clean_speech(self):
        stt = SpeechToText()
        await stt.initialize()
        phrase = "Open Visual Studio Code"
        with tempfile.NamedTemporaryFile(suffix=".aiff", delete=False) as f1, tempfile.NamedTemporaryFile(
            suffix=".wav", delete=False
        ) as f2:
            aiff_path, wav_path = f1.name, f2.name
        try:
            subprocess.run(["say", "-v", "Daniel", "-o", aiff_path, phrase], check=True)
            subprocess.run(
                ["afconvert", "-f", "WAVE", "-d", "LEI16@16000", "-c", "1", aiff_path, wav_path],
                check=True,
            )
            with wave.open(wav_path, "rb") as wf:
                raw = wf.readframes(wf.getnframes())
                audio = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
            res = await stt.transcribe(audio, sample_rate=16000)
            assert "visual studio code" in res.text.lower()
            assert res.rms > 0.01
        finally:
            for p in (aiff_path, wav_path):
                if os.path.exists(p):
                    os.unlink(p)

    @pytest.mark.asyncio
    async def test_tts_playback_and_stop(self):
        tts = TextToSpeech()
        status = tts.get_status()
        assert status["macos_available"] is True
        assert clean_text_for_speech("**Hello** `world` ```py\nx=1\n```") == "Hello world (code snippet omitted)"

        # Save-to-file test (non-intrusive audio verification) + stop_speaking check
        with tempfile.NamedTemporaryFile(suffix=".aiff", delete=False) as tmp:
            out_path = tmp.name
        try:
            res = await tts.save_to_file("JARVIS verification complete.", out_path)
            assert res.success is True
            assert Path(out_path).stat().st_size > 1000
        finally:
            if os.path.exists(out_path):
                os.unlink(out_path)

        # Start speaking then stop immediately
        task = pytest.importorskip("asyncio").create_task(
            tts.speak("This is a long test sentence that will be stopped immediately.", force=True)
        )
        await pytest.importorskip("asyncio").sleep(0.2)
        tts.stop_speaking()
        res_stop = await task
        assert res_stop is not None

        # Verify Piper TTS neural synthesis when model+config are present
        prev_engine = tts.settings.tts_engine
        try:
            tts.settings.tts_engine = "piper"
            p_status = tts.get_status()
            if p_status["piper_model_ready"]:
                with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as ptmp:
                    wav_out = ptmp.name
                try:
                    pres = await tts.save_to_file("Piper neural voice verified.", wav_out)
                    assert pres.success is True
                    assert pres.engine_used == "piper"
                    assert Path(wav_out).stat().st_size > 2000
                finally:
                    if os.path.exists(wav_out):
                        os.unlink(wav_out)
        finally:
            tts.settings.tts_engine = prev_engine


# ==============================================================================
# 5. AUTOMATION & SYSTEM MONITORING TESTS
# ==============================================================================
class TestAutomationAndTelemetry:
    @pytest.mark.asyncio
    async def test_system_monitor_real_values(self):
        sm = SystemMonitor()
        snap = sm.get_snapshot_fast()
        assert snap["ram_total_gb"] > 1.0
        assert snap["disk_total_gb"] > 10.0
        assert 0.0 <= snap["ram_percent"] <= 100.0

        calc_ok = await sm.calculate("15 * 24")
        assert calc_ok.success is True
        assert calc_ok.data["result"] == 360

        calc_bad = await sm.calculate("__import__('os').system('id')")
        assert calc_bad.success is False

    @pytest.mark.asyncio
    async def test_application_allowlist(self):
        am = ApplicationManager()
        assert am._is_allowed("Calculator") is True
        assert am._is_allowed("Safari") is True
        assert am._is_allowed("ArbitraryMaliciousApp") is False
        res = await am.open_app("ArbitraryMaliciousApp")
        assert res.success is False
        assert "not in the allowed list" in res.message.lower()


# ==============================================================================
# 6. GUI SMOKE & INTERACTION TESTS (PySide6 offscreen)
# ==============================================================================
class TestGUIWidgets:
    def test_dashboard_launch_navigation_and_panels(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from app.ui.dashboard import JarvisDashboard

        app = QApplication.instance() or QApplication([])
        win = JarvisDashboard()
        win.show()
        app.processEvents()

        # Verify main 3-part layout widgets exist
        assert win.left_sidebar is not None
        assert win.right_panel is not None
        assert win.chat_input is not None
        assert win.send_btn is not None
        assert win.voice_dock is not None
        assert win.welcome_screen is not None

        # Verify panel collapse/expand
        initial_left = win.left_sidebar.isVisible()
        win._toggle_sidebar()
        assert win.left_sidebar.isVisible() is (not initial_left)
        win._toggle_sidebar()

        initial_right = win.right_panel.isVisible()
        win._toggle_right_panel()
        assert win.right_panel.isVisible() is (not initial_right)
        win._toggle_right_panel()

        # Verify Settings & System Tools views open cleanly
        win._show_settings_screen()
        assert win.workspace_stack.currentIndex() == win.PAGE_SETTINGS
        win._show_tools_screen()
        assert win.workspace_stack.currentIndex() == win.PAGE_SYSTEM_CONTROL
        win._switch_page(win.PAGE_FILE_ASSISTANT)
        assert win.workspace_stack.currentIndex() == win.PAGE_FILE_ASSISTANT
        win._switch_page(win.PAGE_BROWSER_ASSISTANT)
        assert win.workspace_stack.currentIndex() == win.PAGE_BROWSER_ASSISTANT
        win._switch_page(win.PAGE_PERSONAL_ASSISTANT)
        assert win.workspace_stack.currentIndex() == win.PAGE_PERSONAL_ASSISTANT
        win._show_chat_screen()
        assert win.workspace_stack.currentIndex() == win.PAGE_CHAT
        win._switch_page(win.PAGE_COMMAND_CENTER)
        assert win.workspace_stack.currentIndex() == win.PAGE_COMMAND_CENTER

        # Verify message bubble rendering with code block
        bubble = win._append_message_bubble(
            "assistant",
            "Here is Python:\n```python\nprint('hello')\n```",
            prompt_for_retry="Say hello",
            permission_level="safe",
        )
        assert bubble is not None
        app.processEvents()

        # Clean close
        win.close()
        app.processEvents()
