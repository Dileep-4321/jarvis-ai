#!/usr/bin/env bash
# ==============================================================================
# JARVIS AI - Graceful Shutdown Script
# ==============================================================================
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
echo "Stopping running JARVIS AI instances from: $SCRIPT_DIR"

PIDS=$(pgrep -f "$SCRIPT_DIR/main.py" || true)
if [ -z "$PIDS" ]; then
    echo "No running JARVIS AI process found."
    exit 0
fi

echo "Sending SIGTERM to PID(s): $PIDS"
kill -TERM $PIDS 2>/dev/null || true
sleep 1

REMAINING=$(pgrep -f "$SCRIPT_DIR/main.py" || true)
if [ -n "$REMAINING" ]; then
    echo "Waiting for clean shutdown..."
    sleep 2
fi

echo "✓ JARVIS AI shutdown signal sent."
