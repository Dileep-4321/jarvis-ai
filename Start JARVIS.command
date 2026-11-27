#!/usr/bin/env bash
# ==============================================================================
# JARVIS AI - One-Click macOS Launcher
# ==============================================================================
set -u

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR" || {
    echo "❌ Failed to switch to JARVIS directory: $SCRIPT_DIR"
    read -r -p "Press Enter to close..."
    exit 1
}

echo "============================================================"
echo "  JARVIS AI — Desktop Assistant Launcher"
echo "============================================================"
echo "Working directory: $SCRIPT_DIR"

# Ensure Homebrew paths are available when launched via Finder
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"

# 1. Activate existing Python virtual environment (do not reinstall)
VENV_PYTHON="$SCRIPT_DIR/venv/bin/python"
if [ ! -x "$VENV_PYTHON" ]; then
    echo ""
    echo "❌ Virtual environment not found at: $SCRIPT_DIR/venv"
    echo "Create it once with:"
    echo "  cd \"$SCRIPT_DIR\" && python3 -m venv venv && source venv/bin/activate && pip install -r requirements.txt"
    echo ""
    read -r -p "Press Enter to close..."
    exit 1
fi

# shellcheck disable=SC1091
source "$SCRIPT_DIR/venv/bin/activate"
echo "✓ Virtual environment activated ($("$VENV_PYTHON" --version 2>&1))"

# 2. Verify required Python dependencies without reinstalling
echo "Checking core dependencies..."
if ! "$VENV_PYTHON" -c "import PySide6, ollama, psutil, pydantic, pydantic_settings, dotenv, aiosqlite" 2>/tmp/jarvis_dep_err.log; then
    echo ""
    echo "❌ Missing required Python dependencies:"
    cat /tmp/jarvis_dep_err.log
    echo ""
    echo "Install missing packages with:"
    echo "  source \"$SCRIPT_DIR/venv/bin/activate\" && pip install -r requirements.txt"
    echo ""
    read -r -p "Press Enter to close..."
    exit 1
fi
echo "✓ Core Python dependencies verified"

# 3. Read configured Ollama host & model from .env (defaults preserved)
OLLAMA_HOST_CFG="http://localhost:11434"
OLLAMA_MODEL_CFG="llama3.2:3b"
if [ -f "$SCRIPT_DIR/.env" ]; then
    HOST_LINE=$(grep -E '^OLLAMA_HOST=' "$SCRIPT_DIR/.env" | tail -n 1 | cut -d '=' -f2- | tr -d '[:space:]')
    MODEL_LINE=$(grep -E '^OLLAMA_MODEL=' "$SCRIPT_DIR/.env" | tail -n 1 | cut -d '=' -f2- | tr -d '[:space:]')
    [ -n "$HOST_LINE" ] && OLLAMA_HOST_CFG="$HOST_LINE"
    [ -n "$MODEL_LINE" ] && OLLAMA_MODEL_CFG="$MODEL_LINE"
fi

# 4. Check Ollama availability
if ! command -v ollama >/dev/null 2>&1; then
    echo "⚠ Ollama CLI not found in PATH. JARVIS GUI will launch with an offline AI warning."
else
    echo "✓ Ollama CLI detected: $(ollama --version 2>&1)"
    if curl -sf "${OLLAMA_HOST_CFG}/api/tags" >/dev/null 2>&1; then
        echo "✓ Ollama server is running at ${OLLAMA_HOST_CFG}"
    else
        echo "⚠ Ollama server is not responding at ${OLLAMA_HOST_CFG}."
        echo "  Attempting to start Ollama in the background..."
        nohup ollama serve >/tmp/jarvis_ollama.log 2>&1 &
        sleep 2
        if curl -sf "${OLLAMA_HOST_CFG}/api/tags" >/dev/null 2>&1; then
            echo "✓ Ollama server started successfully"
        else
            echo "⚠ Could not start Ollama automatically. Start it with 'ollama serve' and click Retry Connection in JARVIS."
        fi
    fi

    # 5. Check configured model availability (do NOT download automatically)
    if ollama list 2>/dev/null | awk '{print $1}' | grep -qx "$OLLAMA_MODEL_CFG"; then
        echo "✓ Configured AI model available: ${OLLAMA_MODEL_CFG}"
    else
        echo "⚠ Configured model '${OLLAMA_MODEL_CFG}' was not found in 'ollama list'."
        echo "  To install it manually, run: ollama pull ${OLLAMA_MODEL_CFG}"
    fi
fi

# 6. Launch JARVIS GUI
echo ""
echo "Launching JARVIS AI Desktop Assistant..."
"$VENV_PYTHON" "$SCRIPT_DIR/main.py"
EXIT_CODE=$?

if [ $EXIT_CODE -ne 0 ]; then
    echo ""
    echo "❌ JARVIS exited with error code $EXIT_CODE."
    echo "Check logs at: $SCRIPT_DIR/logs/jarvis.log"
    read -r -p "Press Enter to close..."
fi
exit $EXIT_CODE
