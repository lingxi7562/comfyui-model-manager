"""Small persistent logger used by Python routes, nodes, and downloads.

Writes to both a JSON-lines log file (for the frontend panel) and Python's
`logging` module (for ComfyUI's console output).  The file-based ring buffer
powers the /model-manager/logs API route.
"""

import json
import logging as _pylogging
import os
import threading
import time
from collections import deque

PLUGIN_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(PLUGIN_DIR, "data")
LOG_FILE = os.path.join(DATA_DIR, "model_manager.log")
MAX_LOG_SIZE = 5 * 1024 * 1024
_LOCK = threading.RLock()
_BUFFER = deque(maxlen=1000)
_DIR_OK = False

# Logger name registered with Python's logging → forwarded to ComfyUI console
_CONSOLE = _pylogging.getLogger("Model Manager")


def _ensure_dir():
    global _DIR_OK
    if _DIR_OK:
        return
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        _DIR_OK = True
    except Exception:
        pass   # non-fatal — we still forward to Python logging


def _rotate_log_if_needed():
    if not os.path.exists(LOG_FILE) or os.path.getsize(LOG_FILE) <= MAX_LOG_SIZE:
        return
    with open(LOG_FILE, "r", encoding="utf-8") as handle:
        keep = deque(handle, maxlen=1000)
    with open(LOG_FILE, "w", encoding="utf-8") as handle:
        handle.writelines(keep)


def _emit(level, message, **details):
    entry = {
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "level": str(level).upper(),
        "message": str(message),
        "details": details or {},
    }
    line = json.dumps(entry, ensure_ascii=False)
    try:
        with _LOCK:
            _BUFFER.append(entry)
            _ensure_dir()
            if _DIR_OK:
                _rotate_log_if_needed()
                with open(LOG_FILE, "a", encoding="utf-8") as handle:
                    handle.write(line + "\n")
    except Exception:
        pass

    # Forward to Python's logging so it appears in ComfyUI's terminal output.
    # ComfyUI 0.27+ redirects stdout/stderr; only logging calls are visible.
    try:
        lvl = str(level).upper()
        if lvl in ("ERROR", "CRITICAL"):
            _CONSOLE.error(message)
        elif lvl == "WARNING":
            _CONSOLE.warning(message)
        else:
            _CONSOLE.info(message)
    except Exception:
        pass

    return entry


def log(level, message, **details):
    return _emit(level, message, **details)


def info(message, **details):
    return log("info", message, **details)


def warning(message, **details):
    return log("warning", message, **details)


def error(message, **details):
    return log("error", message, **details)


def get_logs(limit=300):
    limit = max(1, int(limit or 300))
    entries = []
    if os.path.exists(LOG_FILE):
        with _LOCK, open(LOG_FILE, "r", encoding="utf-8") as handle:
            lines = deque(handle, maxlen=limit)
        for line in lines:
            try:
                entries.append(json.loads(line))
            except Exception:
                entries.append({"time": "", "level": "INFO", "message": line.strip(), "details": {}})
    else:
        entries = list(_BUFFER)[-limit:]
    return entries


def export_logs():
    _ensure_dir()
    if not os.path.exists(LOG_FILE):
        open(LOG_FILE, "a", encoding="utf-8").close()
    return LOG_FILE


def clear_logs():
    _ensure_dir()
    with _LOCK:
        _BUFFER.clear()
        open(LOG_FILE, "w", encoding="utf-8").close()
    return True
