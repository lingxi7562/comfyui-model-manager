"""Missing model detection with safe, lightweight hooks."""

import os
import re
import sys
import threading
import time

import mm_logger as logger

_LOCK = threading.RLock()
_MISSING = []
_EXCEPTHOOK_OK = False
_GET_FULL_PATH_OK = False  # Exported — read by /model-manager/status
_SEND_SYNC_OK = False
_OLD_EXCEPTHOOK = None
_OLD_GET_FULL_PATH = None
_OLD_GET_FULL_PATH_OR_RAISE = None
_OLD_SEND_SYNC = None

PATTERNS = [
    re.compile(r"(?:model|checkpoint|lora|vae|controlnet|unet)[^\n]*(?:not found|missing|does not exist)[: ]+([^\n\r]+)", re.I),
    re.compile(r"No such file or directory: ['\"]([^'\"]+)['\"]", re.I),
]

# Broader patterns for execution_error interceptor
_EXEC_ERROR_PATTERNS = [
    re.compile(r"with filename ['\"]([^'\"]+)['\"] not found", re.I),
    re.compile(r"Model in folder .*? filename ['\"]([^'\"]+)['\"]", re.I),
    re.compile(r"No such file or directory: ['\"]([^'\"]+)['\"]", re.I),
    re.compile(r"(?:model|checkpoint|lora|vae|controlnet)[^\n]*:?\s*['\"]?([^\s'\"]+\.(?:safetensors|ckpt|pt|pth|bin|gguf|onnx))['\"]?\s*(?:not found|missing|could not|does not exist)", re.I),
]

_MODEL_EXTS = frozenset({".safetensors", ".ckpt", ".pt", ".pth", ".bin", ".gguf", ".onnx"})


def record_missing(name, source="runtime", details=None):
    name = str(name or "").strip().strip('"\'')
    if not name:
        return None
    # Case-insensitive dedup (Windows paths are case-insensitive)
    item = {"name": name, "source": source, "details": details or {}, "time": time.strftime("%Y-%m-%d %H:%M:%S")}
    with _LOCK:
        # Use lowercase name for dedup comparison on all platforms
        existing = next((x for x in _MISSING if x.get("name", "").lower() == name.lower()), None)
        if existing:
            # Update if new source is more specific
            old_source = existing.get("source", "")
            new_is_better = (
                source.startswith("scan:") or
                (old_source == "runtime" and not source.startswith("scan:")) or
                (old_source.startswith("folder_paths:") and source.startswith("scan:")) or
                (not old_source and source)
            )
            if new_is_better:
                existing["source"] = source
                existing["details"] = details or {}
                existing["time"] = time.strftime("%Y-%m-%d %H:%M:%S")
        else:
            _MISSING.append(item)
            del _MISSING[:-100]
            logger.warning("Missing model detected", name=name, source=source)
    return item


def scan_text(text, source="runtime"):
    found = []
    for pattern in PATTERNS:
        for match in pattern.finditer(str(text or "")):
            found.append(record_missing(match.group(1), source=source))
    return [x for x in found if x]


def get_missing():
    with _LOCK:
        return [dict(item) for item in _MISSING]


def clear_missing():
    with _LOCK:
        _MISSING.clear()
    return True


def _capture_execution_error(data):
    """Extract missing-model filenames from a ComfyUI execution_error payload."""
    if not isinstance(data, dict):
        return
    msg = str(data.get("exception_message", ""))
    tb = data.get("traceback", [])
    if isinstance(tb, list):
        msg += "\n" + "\n".join(str(line) for line in tb[-10:])  # last 10 frames

    for pattern in _EXEC_ERROR_PATTERNS:
        for match in pattern.finditer(msg):
            candidate = match.group(1).strip().strip('"\'')
            if candidate and _is_model_filename(candidate):
                record_missing(
                    os.path.basename(candidate),
                    source="execution_error",
                    details={"node_type": data.get("node_type", ""),
                             "candidate": candidate,
                             "prompt_id": data.get("prompt_id", "")},
                )
                return   # one good match per error is enough


def _is_model_filename(name):
    """True if the string looks like a model filepath (not a generic path fragment)."""
    if not name:
        return False
    ext = os.path.splitext(name)[1].lower()
    return ext in _MODEL_EXTS or (("/" in name or "\\" in name) and len(name) > 4)


def install_error_hook():
    global _EXCEPTHOOK_OK, _GET_FULL_PATH_OK, _SEND_SYNC_OK
    global _OLD_EXCEPTHOOK, _OLD_GET_FULL_PATH, _OLD_GET_FULL_PATH_OR_RAISE, _OLD_SEND_SYNC

    with _LOCK:
        # Install sys.excepthook (always retryable — just scan text)
        if not _EXCEPTHOOK_OK:
            current_excepthook = sys.excepthook
            if getattr(current_excepthook, "_mm_hooked", False):
                _OLD_EXCEPTHOOK = getattr(current_excepthook, "_mm_original", current_excepthook)
                _EXCEPTHOOK_OK = True
            else:
                _OLD_EXCEPTHOOK = current_excepthook

                def hook(exc_type, exc, tb):
                    scan_text(exc, source="exception")
                    return _OLD_EXCEPTHOOK(exc_type, exc, tb)

                hook._mm_hooked = True
                hook._mm_original = _OLD_EXCEPTHOOK
                sys.excepthook = hook
                _EXCEPTHOOK_OK = True
                logger.info("sys.excepthook installed")

        # Install folder_paths hooks (retryable — skip if already done)
        if not _GET_FULL_PATH_OK:
            try:
                try:
                    import folder_paths
                except ImportError:
                    import comfy.folder_paths as folder_paths

                # ── Hook 1: get_full_path (returns None for missing files) ──
                current_get_full_path = folder_paths.get_full_path
                if getattr(current_get_full_path, "_mm_hooked", False):
                    _OLD_GET_FULL_PATH = getattr(current_get_full_path, "_mm_original", current_get_full_path)
                else:
                    _OLD_GET_FULL_PATH = current_get_full_path

                    def get_full_path_hook(folder_name, filename, *args, **kwargs):
                        result = _OLD_GET_FULL_PATH(folder_name, filename, *args, **kwargs)
                        if result is None and filename:
                            record_missing(filename, source=f"folder_paths:{folder_name}")
                        return result

                    get_full_path_hook._mm_hooked = True
                    get_full_path_hook._mm_original = _OLD_GET_FULL_PATH
                    folder_paths.get_full_path = get_full_path_hook

                # ── Hook 2: get_full_path_or_raise (primary API used by nodes) ──
                try:
                    current_get_full_path_or_raise = folder_paths.get_full_path_or_raise
                    if getattr(current_get_full_path_or_raise, "_mm_hooked", False):
                        _OLD_GET_FULL_PATH_OR_RAISE = getattr(current_get_full_path_or_raise, "_mm_original", current_get_full_path_or_raise)
                    else:
                        _OLD_GET_FULL_PATH_OR_RAISE = current_get_full_path_or_raise

                        def get_full_path_or_raise_hook(folder_name, filename, *args, **kwargs):
                            try:
                                return _OLD_GET_FULL_PATH_OR_RAISE(folder_name, filename, *args, **kwargs)
                            except FileNotFoundError:
                                record_missing(filename, source=f"folder_paths:{folder_name}",
                                               details={"folder": folder_name})
                                raise

                        get_full_path_or_raise_hook._mm_hooked = True
                        get_full_path_or_raise_hook._mm_original = _OLD_GET_FULL_PATH_OR_RAISE
                        folder_paths.get_full_path_or_raise = get_full_path_or_raise_hook
                        logger.info("get_full_path_or_raise hook installed")
                except AttributeError:
                    logger.info("get_full_path_or_raise not available — using get_full_path hook only")

                _GET_FULL_PATH_OK = True
                logger.info("Missing-model detection enabled")
            except Exception as exc:
                logger.warning(f"folder_paths hooks failed (will retry): {exc.__class__.__name__}: {exc}")

        # ── Hook 3: send_sync execution_error interceptor ──
        # Catches ALL execution errors regardless of ComfyUI's internal
        # model-resolution path.  This is the most reliable capture point because it
        # sits at the user-visible failure boundary.
        if not _SEND_SYNC_OK:
            try:
                try:
                    from server import PromptServer
                except ImportError:
                    from comfy.server import PromptServer

                if PromptServer.instance is None:
                    return True   # server not ready — background thread will retry

                send_sync = getattr(PromptServer.instance, "send_sync", None)
                if send_sync is None:
                    return True

                # Guard against double-installation across retries
                if getattr(send_sync, "_mm_hooked", False):
                    _OLD_SEND_SYNC = getattr(send_sync, "_mm_original", send_sync)
                    _SEND_SYNC_OK = True
                    return True

                _OLD_SEND_SYNC = send_sync

                def send_sync_hook(event, data, *args, **kwargs):
                    # Capture BEFORE forwarding so forwarding failure cannot
                    # prevent us from recording the missing model.
                    if event == "execution_error":
                        try:
                            _capture_execution_error(data)
                        except Exception as exc:
                            logger.warning(f"execution_error capture failed: {exc.__class__.__name__}: {exc}")
                    return _OLD_SEND_SYNC(event, data, *args, **kwargs)

                send_sync_hook._mm_hooked = True
                send_sync_hook._mm_original = _OLD_SEND_SYNC
                PromptServer.instance.send_sync = send_sync_hook
                _SEND_SYNC_OK = True
                logger.info("send_sync execution_error interceptor installed")
            except Exception as exc:
                logger.warning(f"send_sync hook failed (will retry): {exc.__class__.__name__}: {exc}")

    return True
