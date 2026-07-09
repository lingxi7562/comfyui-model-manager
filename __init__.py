"""ComfyUI Model Manager - V1-first custom node package.

This file follows the classic ComfyUI V1 pattern: export plain Python node
classes and point WEB_DIRECTORY at the browser extension folder.  It avoids
any V3 API imports and uses a background retry loop for server-dependent
pieces (routes) that may not be ready when the custom node first loads.
"""

import logging as _logging
import os
import sys
import threading

try:
    _CONSOLE = _logging.getLogger("Model Manager")
    if not _CONSOLE.handlers and _CONSOLE.level == _logging.NOTSET:
        _CONSOLE.setLevel(_logging.INFO)
except Exception:
    _CONSOLE = None

PLUGIN_DIR = os.path.dirname(os.path.abspath(__file__))
if PLUGIN_DIR not in sys.path:
    sys.path.insert(0, PLUGIN_DIR)

def _log(msg, *args):
    """One-line wrapper that logs to ComfyUI console."""
    _CONSOLE.info(msg, *args) if _CONSOLE else None

_log("Loading from %s", PLUGIN_DIR)

from model_manager_nodes import (
    DownloadCheckpoint,
    DownloadControlNet,
    DownloadLora,
    DownloadUNET,
    DownloadVAE,
)

NODE_CLASS_MAPPINGS = {
    "ModelManagerDownloadCheckpoint": DownloadCheckpoint,
    "ModelManagerDownloadLora": DownloadLora,
    "ModelManagerDownloadVAE": DownloadVAE,
    "ModelManagerDownloadControlNet": DownloadControlNet,
    "ModelManagerDownloadUNET": DownloadUNET,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "ModelManagerDownloadCheckpoint": "Download Checkpoint",
    "ModelManagerDownloadLora": "Download LoRA",
    "ModelManagerDownloadVAE": "Download VAE",
    "ModelManagerDownloadControlNet": "Download ControlNet",
    "ModelManagerDownloadUNET": "Download UNET",
}

WEB_DIRECTORY = "./web/js"

# ── Service initialisation with immediate try + background retry ──

_HOOKS_OK = False
_ROUTES_OK = False


def _try_setup_hooks():
    """Install missing-model detection hooks.  Usually succeeds early."""
    global _HOOKS_OK
    if _HOOKS_OK:
        return
    try:
        import mm_error_hook as error_hook
        error_hook.install_error_hook()
        # Only mark OK when both hooks are actually installed
        _HOOKS_OK = getattr(error_hook, "_GET_FULL_PATH_OK", False) and getattr(error_hook, "_SEND_SYNC_OK", False)
        if _HOOKS_OK:
            _log("Error hooks installed OK")
        else:
            _log("Hook setup partial — get_full_path=%s send_sync=%s",
                 getattr(error_hook, "_GET_FULL_PATH_OK", False),
                 getattr(error_hook, "_SEND_SYNC_OK", False))
    except Exception as exc:
        _log("Hook setup failed (%s: %s)", exc.__class__.__name__, exc)


def _try_setup_routes():
    """Register PromptServer routes.  Needs server.instance to exist."""
    global _ROUTES_OK
    if _ROUTES_OK:
        return
    try:
        try:
            from server import PromptServer
        except ImportError:
            from comfy.server import PromptServer

        if PromptServer.instance is None:
            return   # server not started yet — background thread will retry
        import mm_routes as routes
        ok = routes.setup_routes()
        if ok and not _ROUTES_OK:
            _ROUTES_OK = True
            _log("API routes registered OK")
        else:
            _log("Route setup partial — some routes failed, will retry")
    except Exception as exc:
        _log("Route setup failed (%s: %s)", exc.__class__.__name__, exc)


def _attempt_all():
    """One pass at installing both hooks and routes."""
    _try_setup_hooks()
    _try_setup_routes()


# First try happens immediately during module load (hooks usually succeed)
_attempt_all()


# Background retry — PromptServer may start after custom nodes are loaded.
def _retry_loop():
    import time
    for attempt in range(1, 121):
        time.sleep(1)
        if _ROUTES_OK and _HOOKS_OK:
            break
        _attempt_all()
        if attempt % 15 == 0 and not _ROUTES_OK:
            _log("Still waiting for ComfyUI server (retry %d/120)", attempt)
    if not _ROUTES_OK:
        _log("*** Timed out after 120s — API routes NOT active ***")
    if not _HOOKS_OK:
        _log("*** Timed out after 120s — model detection NOT active ***")
    for late_attempt in range(1, 31):
        if _ROUTES_OK:
            break
        time.sleep(30)
        _try_setup_routes()
        if _ROUTES_OK:
            _log("API routes recovered on late retry")
            break
        if late_attempt % 5 == 0:
            _log("Still retrying API routes late (%d/30)", late_attempt)
    if not _ROUTES_OK:
        _log("*** Stopped late API route retries after 30 attempts ***")


_RETRY_THREAD = threading.Thread(target=_retry_loop, daemon=True, name="mm-setup-retry")
_RETRY_THREAD.start()


__all__ = [
    "NODE_CLASS_MAPPINGS",
    "NODE_DISPLAY_NAME_MAPPINGS",
    "WEB_DIRECTORY",
]
