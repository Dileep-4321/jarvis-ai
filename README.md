# JARVIS AI — Local-First Desktop Voice & AI Assistant for macOS

A privacy-first, voice-enabled personal desktop AI assistant for **macOS**, built with **Python**, **PySide6**, **Ollama (`llama3.2:3b`)**, **faster-whisper**, **openWakeWord**, and a backend-authoritative **3-tier security & permission architecture**.

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![PySide6](https://img.shields.io/badge/GUI-PySide6_(Qt6)-41CD52?style=flat-square&logo=qt&logoColor=white)
![Ollama](https://img.shields.io/badge/LLM-Local_Ollama-000000?style=flat-square)
![macOS](https://img.shields.io/badge/Platform-macOS-000000?style=flat-square&logo=apple&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-green?style=flat-square)
![CI](https://github.com/Dileep-4321/jarvis-ai/actions/workflows/ci.yml/badge.svg)

---

## Overview

JARVIS AI runs locally on macOS (tested on Apple Silicon) without sending private desktop context or microphone streams to cloud LLM APIs. It combines offline speech-to-text, local wake-word detection, local LLM reasoning via Ollama, deterministic single- and multi-step action planning, real macOS system/file/browser/developer automation, and a PySide6 desktop Command Center GUI.

## Problem Statement

Most voice assistants rely on cloud servers, lack real desktop integration, or execute system commands without clear safety boundaries. JARVIS AI solves this by running speech recognition, LLM inference, and speech synthesis locally while enforcing an explicit three-tier permission model before executing any operating system or filesystem action.

## Key Features

- **Offline Voice Pipeline (`app/voice/`):**
  - Local wake-word detection via `openWakeWord` (low-CPU ONNX inference) with hard microphone mute when disabled.
  - Push-to-talk (`Ctrl+L` or Arc Reactor core control) and interruptible speech playback.
  - Local speech-to-text using `faster-whisper` (`base.en`, `int8`) with silence rejection and 16 kHz audio resampling (`sounddevice` + `numpy`).
  - Dual Text-to-Speech: native macOS `say` voices (e.g., `Daniel`) and optional local `piper-tts` neural voices.
- **Action-Planning & Local LLM Core (`app/core/`):**
  - Connects to local **Ollama** (`llama3.2:3b` by default) with graceful offline error handling.
  - Intent routing and multi-step `planner.py` execution pipeline with honest outcome verification.
- **Authoritative 3-Tier Security Model (`app/core/permissions.py`):**
  - **Level 1 (`SAFE`):** Real-time system telemetry (`psutil`), allowlisted app launch, volume/media controls, read-only web search/summary, reminders/notes, and approved-directory file reading.
  - **Level 2 (`CONFIRM`):** File/folder creation or modification and closing applications require explicit confirmation before backend execution.
  - **Level 3 (`RESTRICTED`):** File deletion, arbitrary shell execution, credential access, and access to protected directories are hard-blocked and logged.
- **Modular macOS Automation (`app/automation/`):**
  - `applications.py` — Allowlisted macOS app control
  - `mac_controls.py` — Volume, mute, media, and explicit screenshot controls
  - `system_monitor.py` — Live CPU, RAM, battery, and disk telemetry (`psutil`)
  - `files.py` — Scoped approved-folder search, preview, and AI summarization
  - `browser.py` — Read-only web search and webpage summarization
  - `developer.py` — Coding workspace and local dev-port inspection
  - `personal.py` — SQLite-backed reminders and personal notes
- **PySide6 Command Center GUI & CLI Mode (`app/ui/`, `main.py`):**
  - Multi-panel desktop dashboard (Command Center with reactive Arc Reactor widget, Chat Transcript, System Control, File Assistant, Browser Assistant, Personal Assistant, and Settings & Security).
  - Persistent SQLite conversation memory (`aiosqlite` / `sqlite3` in `app/memory/`).

## Screenshots

| Arc Reactor Command Center | System Control Panel |
| :---: | :---: |
| ![Command Center](docs/screenshots/01_command_center.png) | ![System Control](docs/screenshots/02_system_control.png) |

| Settings & 3-Tier Security Policy | Chat Transcript |
| :---: | :---: |
| ![Settings & Security](docs/screenshots/03_settings_security.png) | ![Chat Transcript](docs/screenshots/04_chat_transcript.png) |

## Architecture

```mermaid
flowchart TD
    Input[Voice Mic / Wake Word / Text Input] --> STT[Speech-to-Text<br/>faster-whisper base.en]
    STT --> Router[Command Router & Planner<br/>app/core/]
    Router --> Brain[Local LLM Brain<br/>Ollama llama3.2:3b]
    Router --> Perm{3-Tier Permission Engine<br/>SAFE / CONFIRM / RESTRICTED}
    Perm -->|Allowed / Confirmed| Auto[macOS Automation Modules<br/>Apps, Files, Telemetry, Browser, Personal]
    Perm -->|Blocked| Audit[Security Block & Audit Log]
    Auto --> Memory[(SQLite Memory<br/>app/memory/)]
    Brain --> Memory
    Auto --> Output[PySide6 Command Center +<br/>macOS / Piper TTS Output]
    Brain --> Output
```

## Project Structure

```text
jarvis-ai/
├── main.py                      # Application entry point (GUI & CLI modes)
├── requirements.txt             # Python dependencies
├── .env.example                 # Configuration template (copy to .env)
├── Start JARVIS.command         # macOS one-click launcher
├── Stop JARVIS.command          # macOS graceful shutdown script
├── app/
│   ├── automation/              # macOS apps, controls, files, browser, developer, personal, telemetry
│   ├── core/                    # Assistant orchestrator, Ollama brain, planner, router, config, permissions
│   ├── memory/                  # SQLite conversation history & persistence
│   ├── ui/                      # PySide6 Command Center, Arc Reactor, waveform, chat & settings panels
│   ├── utils/                   # Logging and error handling
│   └── voice/                   # Audio manager, wake word, listener, STT, TTS
└── tests/
    └── test_jarvis_suite.py     # Automated pytest verification suite (14 tests)
```

## Prerequisites

- **macOS** (Apple Silicon or Intel)
- **Python 3.10+** (tested on Python 3.12)
- **[Ollama](https://ollama.com/)** installed locally with a pulled model (default: `llama3.2:3b`)
- macOS Privacy permissions (Microphone / Screen Recording / Automation) when prompted for voice or automation features

## Installation & Setup

### 1. Clone the repository
```bash
git clone https://github.com/Dileep-4321/jarvis-ai.git
cd jarvis-ai
```

### 2. Create a virtual environment and install dependencies
```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### 3. Configure environment variables
```bash
cp .env.example .env
```
Review `.env` to customize `OLLAMA_MODEL`, `TTS_ENGINE` (`macos` or `piper`), `ALLOWED_APPS`, and `ALLOWED_DIRECTORIES`. Never commit `.env`.

### 4. Start Ollama and pull the local model
```bash
ollama serve
ollama pull llama3.2:3b
```

*(Optional)* If using **Piper neural TTS** instead of macOS native `say`, download the Piper voice model (`en_US-lessac-medium.onnx` + `.onnx.json`) from the official Piper voices repository into `assets/voices/` (excluded from Git due to binary size/licensing).

## Execution

### Desktop GUI
```bash
source venv/bin/activate
python3 main.py
```
Or double-click `Start JARVIS.command` in Finder on macOS (stop with `Stop JARVIS.command`).

### CLI Mode
```bash
source venv/bin/activate
python3 main.py --cli
```

## Automated Testing

Verified test suite (**14 / 14 tests passing** on macOS Python 3.12 with `pytest`):

```bash
QT_QPA_PLATFORM=offscreen ./venv/bin/pytest tests/test_jarvis_suite.py -v
```

Test coverage includes:
- 3-tier security permission levels, protected folder blocking, and confirmation enforcement (`TestSecurityPermissions`)
- SQLite conversation memory roundtrip persistence (`TestMemoryPersistence`)
- Live Ollama integration and graceful offline fallback (`TestAIIntegration`)
- Audio capture, 16 kHz resampling, Whisper silence rejection & transcription, and TTS playback/stop (`TestVoicePipeline`)
- Real `psutil` system telemetry and application allowlist (`TestAutomationAndTelemetry`)
- PySide6 dashboard launch and panel navigation (`TestGUIWidgets`)

## Supported Languages & Recognition Limitations

- **Verified Language Support:** **English (`en`)** — tested using `faster-whisper` (`base.en`, `int8`), `openWakeWord` (`hey_jarvis_v0.1.onnx`), macOS `say` (`Daniel`), and optional Piper English neural TTS (`en_US-lessac-medium`).
- **Multilingual / Telugu Readiness (Honest Status):** Telugu and Telugu-English code-switched speech are **not currently supported or verified** in this codebase because the default checkpoint is the English-only `base.en` model and intent routing rules in `app/core/planner.py` are English-only. Supporting multilingual speech would require switching to a multilingual Whisper checkpoint (`small` or `medium`), expanding multilingual intent patterns, and validating against recorded audio benchmarks.
- **Fallback Behavior:** If local Ollama is offline, JARVIS reports the connection status clearly without crashing; if a microphone or wake-word model is unavailable, Push-to-Talk (`Ctrl+L`) and text command input remain fully functional.

## macOS Compatibility & Privacy Permissions

- **Supported OS:** macOS 13 (Ventura), macOS 14 (Sonoma), and macOS 15 (Sequoia) on Apple Silicon (tested on M3) and Intel Macs.
- **Required Permissions:** Grant **Microphone** access for voice commands, **Automation** for allowlisted app control, and **Screen Recording** only if using explicit screenshot capture under **System Settings -> Privacy & Security**.

## Feature Walkthrough

1. Launch JARVIS via `python3 main.py` or `Start JARVIS.command`.
2. In **Command Center**, click the glowing Arc Reactor Core (or press `Ctrl+L`) and say or type *"Prepare my workspace for coding"* to watch the multi-step `Action Execution Plan` open VS Code, inspect approved project folders, and check local dev server ports.
3. Open **Settings & Security** to verify the 3-tier security policy (`SAFE`, `CONFIRM`, `RESTRICTED`) and protected directory blocks.

## Troubleshooting

- **Ollama connection error:** Run `ollama serve` in a terminal and confirm `ollama list` includes `llama3.2:3b` (or update `OLLAMA_MODEL` in `.env`).
- **Microphone not capturing audio:** Check macOS Microphone permissions for Terminal/Python and verify `MICROPHONE_DEVICE_INDEX` in `.env`.
- **Piper voice missing:** JARVIS automatically falls back to macOS native `say` (`Daniel`). To enable Piper neural TTS, place `en_US-lessac-medium.onnx` and `.onnx.json` inside `assets/voices/`.

## Future Enhancements

- Add cross-platform backend adapters for Linux and Windows desktop automation.
- Add configurable protected-directory lists via `.env` rather than static defaults.
- Add plugin architecture for custom user-defined safe tools.

## Contributing

1. Fork the repository and create a branch (`git checkout -b feature/your-feature`).
2. Run `QT_QPA_PLATFORM=offscreen pytest -v` before opening a Pull Request.
3. Never commit `.env`, `data/`, `logs/`, `backups/`, or model weight binaries.

## License

This project is licensed under the [MIT License](LICENSE).
