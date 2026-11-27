#!/usr/bin/env python3
"""
JARVIS AI - Personal Desktop Voice & AI Assistant for macOS
Main entry point for the application.
"""
import sys
import os
import asyncio
from pathlib import Path

# Add project root to path and normalize working directory
PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT))
os.chdir(PROJECT_ROOT)

from app.core.config import get_settings
from app.utils.logger import setup_logging, get_logger

logger = get_logger(__name__)


def setup_environment():
    """Setup environment and configuration."""
    env_file = PROJECT_ROOT / ".env"
    if env_file.exists():
        from dotenv import load_dotenv
        load_dotenv(env_file)
        logger.info(f"Loaded environment from {env_file}")
    else:
        example_file = PROJECT_ROOT / ".env.example"
        if example_file.exists():
            import shutil
            shutil.copy(example_file, env_file)
            logger.info(f"Created .env from example at {env_file}")


def check_dependencies():
    """Check if required core dependencies are available."""
    missing = []

    if sys.version_info < (3, 10):
        missing.append("Python 3.10+ required")

    required_packages = [
        "PySide6",
        "ollama",
        "psutil",
        "pydantic",
        "pydantic_settings",
        "dotenv",
        "aiosqlite",
    ]
    optional_voice_packages = ["faster_whisper", "sounddevice", "openwakeword"]

    for pkg in required_packages:
        try:
            __import__(pkg.replace("-", "_"))
        except ImportError:
            missing.append(pkg)

    for pkg in optional_voice_packages:
        try:
            __import__(pkg.replace("-", "_"))
        except ImportError:
            logger.warning(f"Optional voice package missing: {pkg} (text chat remains available)")

    return missing


def install_dependencies(packages: list):
    """Install missing dependencies via pip."""
    import subprocess
    for pkg in packages:
        logger.info(f"Installing {pkg}...")
        result = subprocess.run(
            [sys.executable, "-m", "pip", "install", pkg],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            logger.error(f"Failed to install {pkg}: {result.stderr}")
            return False
    return True


def check_ollama():
    """Check if Ollama CLI is installed."""
    import subprocess
    try:
        result = subprocess.run(["ollama", "--version"], capture_output=True, text=True, timeout=5)
        if result.returncode == 0:
            logger.info(f"Ollama found: {result.stdout.strip()}")
            return True
    except (FileNotFoundError, subprocess.SubprocessError):
        pass
    logger.warning("Ollama not found. Please install from https://ollama.ai")
    return False


async def run_cli_mode():
    """Run JARVIS in CLI mode (text-only)."""
    from app.core.assistant import get_assistant
    from app.voice.text_to_speech import get_text_to_speech

    print("\n" + "=" * 60)
    print("  JARVIS AI - CLI Mode")
    print("  Type 'exit' or 'quit' to exit")
    print("  Type 'help' for available commands")
    print("=" * 60 + "\n")

    assistant = get_assistant()
    tts = get_text_to_speech()

    print("Initializing JARVIS...")
    try:
        await assistant.initialize()
        print("JARVIS initialized successfully!\n")
    except Exception as e:
        print(f"Initialization failed: {e}")
        return

    while True:
        try:
            user_input = input("You: ").strip()
            if user_input.lower() in ("exit", "quit", "q"):
                print("Goodbye!")
                break
            if user_input.lower() in ("help", "h"):
                print("\nAvailable commands:")
                commands = assistant.get_available_commands()
                for cmd, info in commands.items():
                    print(f"  {cmd}: {info['description']} ({info['level']})")
                print()
                continue
            if not user_input:
                continue

            print("JARVIS: ", end="", flush=True)
            response = await assistant.process_text(user_input)
            print(response.text)

            if response.text and get_settings().tts_enabled:
                await tts.speak(response.text)

        except KeyboardInterrupt:
            print("\nGoodbye!")
            break
        except EOFError:
            break
        except Exception as e:
            print(f"Error: {e}")


def run_gui_mode() -> int:
    """Run JARVIS in GUI mode (redesigned desktop assistant)."""
    from app.ui.dashboard import run_dashboard
    return run_dashboard()


def main():
    """Main entry point."""
    setup_environment()
    settings = get_settings()
    setup_logging()

    logger.info("=" * 60)
    logger.info("JARVIS AI Starting")
    logger.info(f"Version: {settings.app_version}")
    logger.info(f"Python: {sys.version}")
    logger.info("=" * 60)

    missing = check_dependencies()
    if missing:
        logger.warning(f"Missing dependencies: {missing}")
        print(f"\nMissing core dependencies: {missing}")
        print("Install with: pip install -r requirements.txt")

        if len(sys.argv) > 1 and sys.argv[1] == "--install-deps":
            if install_dependencies(missing):
                print("Dependencies installed successfully!")
            else:
                print("Failed to install some dependencies")
                return 1
        else:
            return 1

    if not check_ollama():
        print("\n⚠ Ollama CLI not found. Local AI will show offline until Ollama is started.")
        print("Install from: https://ollama.ai")
        print("Then run: ollama pull llama3.2:3b\n")

    if len(sys.argv) > 1 and sys.argv[1] in ("--cli", "-c"):
        asyncio.run(run_cli_mode())
        return 0
    else:
        return run_gui_mode()


if __name__ == "__main__":
    sys.exit(main())
