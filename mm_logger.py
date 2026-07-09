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


class LogFileError(RuntimeError):
    pass


def _default_data_dir():
    try:
        import folder_paths
        temp_dir = getattr(folder_paths, "get_temp_directory", lambda: None)()
    except Exception:
        try:
            import comfy.folder_paths as folder_paths
            temp_dir = getattr(folder_paths, "get_temp_directory", lambda: None)()
        except Exception:
            temp_dir = None
    if temp_dir:
        return os.path.join(temp_dir, "comfyui-model-manager")
    return os.path.join(PLUGIN_DIR, "data")


DATA_DIR = _default_data_dir()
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
    try:
        too_large = os.path.exists(LOG_FILE) and os.path.getsize(LOG_FILE) > MAX_LOG_SIZE
    except OSError:
        return
    if not too_large:
        return
    try:
        with open(LOG_FILE, "r", encoding="utf-8") as handle:
            keep = deque(handle, maxlen=1000)
        with open(LOG_FILE, "w", encoding="utf-8") as handle:
            handle.writelines(keep)
    except OSError:
        pass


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
                _rotate_log_if_needed()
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
    try:
        limit = int(limit or 300)
    except (TypeError, ValueError):
        limit = 300
    limit = max(1, min(limit, 1000))
    entries = []
    try:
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
    except OSError as exc:
        entries = [{"time": "", "level": "ERROR", "message": "Failed to read logs", "details": {"error": str(exc)}}]
    return entries


def export_logs():
    try:
        _ensure_dir()
        if not _DIR_OK:
            raise LogFileError(f"Unable to create log directory: {DATA_DIR}")
        if not os.path.exists(LOG_FILE):
            open(LOG_FILE, "a", encoding="utf-8").close()
        return LOG_FILE
    except OSError as exc:
        raise LogFileError(str(exc)) from exc


def clear_logs():
    try:
        _ensure_dir()
        if not _DIR_OK:
            raise LogFileError(f"Unable to create log directory: {DATA_DIR}")
        with _LOCK:
            _BUFFER.clear()
            open(LOG_FILE, "w", encoding="utf-8").close()
        return True
    except OSError as exc:
        raise LogFileError(str(exc)) from exc
