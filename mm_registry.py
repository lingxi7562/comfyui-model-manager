"""Token storage and model registry helpers.

ComfyUI imports are intentionally inside functions so this module can be safely
compiled or imported outside ComfyUI.
"""

import json
import os
import re
import threading

PLUGIN_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(PLUGIN_DIR, "data")
TOKEN_FILE = os.path.join(DATA_DIR, "tokens.json")
_TOKEN_LOCK = threading.RLock()

# Allowlisted model types → ComfyUI folder keys
MODEL_TYPES = {
    "checkpoint": "checkpoints",
    "checkpoints": "checkpoints",
    "lora": "loras",
    "loras": "loras",
    "vae": "vae",
    "controlnet": "controlnet",
    "controlnets": "controlnet",
    "unet": "diffusion_models",
    "unets": "diffusion_models",
    "diffusion_models": "diffusion_models",
}

# Windows reserved names (case-insensitive) — cannot be used as filenames
_WIN_RESERVED = frozenset({
    "con", "prn", "aux", "nul",
    "com1", "com2", "com3", "com4", "com5", "com6", "com7", "com8", "com9",
    "lpt1", "lpt2", "lpt3", "lpt4", "lpt5", "lpt6", "lpt7", "lpt8", "lpt9",
})


def _import_folder_paths():
    """Import folder_paths, trying both root and comfy/ subdirectory."""
    try:
        import folder_paths
        return folder_paths
    except ImportError:
        import comfy.folder_paths as folder_paths
        return folder_paths


def _ensure_data_dir():
    os.makedirs(DATA_DIR, exist_ok=True)


def _safe_name(value):
    value = str(value or "model").strip().replace("\\", "_").replace("/", "_")
    value = re.sub(r"[^A-Za-z0-9._ -]+", "_", value).strip(" .") or "model"
    # Reject Windows reserved device names (case-insensitive)
    stem = value.rsplit(".", 1)[0] if "." in value else value
    if stem.lower() in _WIN_RESERVED:
        value = "_" + value
    return value


def _get_colab_secret(name):
    """Try to read a secret from Google Colab userdata.
    Returns the secret string, or None if not running in Colab or secret not found."""
    try:
        from google.colab import userdata
        return userdata.get(name)
    except Exception:
        return None


def _save_tokens_atomic(tokens):
    _ensure_data_dir()
    tmp_path = f"{TOKEN_FILE}.{os.getpid()}.{threading.get_ident()}.tmp"
    if os.name == "posix":
        fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(tokens, handle, indent=2)
    else:
        with open(tmp_path, "w", encoding="utf-8") as handle:
            json.dump(tokens, handle, indent=2)
        try:
            os.chmod(tmp_path, 0o600)
        except Exception:
            pass  # Windows doesn't support POSIX chmod reliably; accept the risk.
    os.replace(tmp_path, TOKEN_FILE)
    try:
        os.chmod(TOKEN_FILE, 0o600)
    except Exception:
        pass


def normalize_model_type(model_type):
    """Map a user-facing model type name to the corresponding ComfyUI folder key.

    Raises ValueError for unknown / unsupported model types (security: prevents
    path manipulation via user-controlled type strings).
    """
    key = str(model_type or "checkpoint").lower()
    mapped = MODEL_TYPES.get(key)
    if mapped is None:
        raise ValueError(f"Unknown model type: {model_type!r}. Supported: {', '.join(sorted(set(MODEL_TYPES.values())))}")
    return mapped


def load_tokens():
    _ensure_data_dir()
    with _TOKEN_LOCK:
        if not os.path.exists(TOKEN_FILE):
            return {"civitai": "", "huggingface": ""}
        try:
            with open(TOKEN_FILE, "r", encoding="utf-8") as handle:
                data = json.load(handle)
        except Exception:
            data = {}
    return {"civitai": data.get("civitai", ""), "huggingface": data.get("huggingface", "")}


def save_token(provider, token):
    provider = "huggingface" if provider in ("hf", "huggingface") else "civitai"
    with _TOKEN_LOCK:
        data = load_tokens()
        data[provider] = str(token or "").strip()
        _save_tokens_atomic(data)
    return True


def delete_token(provider):
    provider = "huggingface" if provider in ("hf", "huggingface") else "civitai"
    with _TOKEN_LOCK:
        data = load_tokens()
        data[provider] = ""
        _save_tokens_atomic(data)
    return True


def get_token(provider):
    provider = "huggingface" if provider in ("hf", "huggingface") else "civitai"
    env_name = "HF_TOKEN" if provider == "huggingface" else "CIVITAI_TOKEN"
    # Colab auto-discovery is intentional for startup; mm_routes also supports
    # explicit import so users can refresh tokens on demand.
    return os.environ.get(env_name) or _get_colab_secret(env_name) or load_tokens().get(provider, "")


def get_model_dirs(model_type):
    folder_paths = _import_folder_paths()
    key = normalize_model_type(model_type)
    if key in folder_paths.folder_names_and_paths:
        return list(folder_paths.folder_names_and_paths[key][0])
    base = getattr(folder_paths, "models_dir", os.path.join(os.getcwd(), "models"))
    fallback = os.path.join(base, key)
    os.makedirs(fallback, exist_ok=True)
    return [fallback]


def get_install_dir(model_type, base_model=None):
    dirs = get_model_dirs(model_type)
    root = dirs[0]
    if base_model:
        root = os.path.join(root, _safe_name(base_model))
    os.makedirs(root, exist_ok=True)
    return root


def build_target_path(model_type, filename, base_model=None):
    filename = _safe_name(filename)
    target_dir = get_install_dir(model_type, base_model)
    final_path = os.path.abspath(os.path.join(target_dir, filename))
    target_root = os.path.abspath(target_dir)
    if os.path.commonpath([target_root, final_path]) != target_root:
        raise ValueError("Civitai filename resolves outside the install directory")
    return final_path


# ── Proactive workflow scanning ──

# Maps ComfyUI node class names → (input_field, model_folder_key)
NODE_MODEL_INPUTS = {
    "CheckpointLoader": ("ckpt_name", "checkpoints"),
    "CheckpointLoaderSimple": ("ckpt_name", "checkpoints"),
    "unCLIPCheckpointLoader": ("ckpt_name", "checkpoints"),
    "VAELoader": ("vae_name", "vae"),
    "LoraLoader": ("lora_name", "loras"),
    "LoraLoaderModelOnly": ("lora_name", "loras"),
    "ControlNetLoader": ("control_net_name", "controlnet"),
    "DiffControlNetLoader": ("control_net_name", "controlnet"),
    "UNETLoader": ("unet_name", "diffusion_models"),
    "CLIPLoader": ("clip_name", "text_encoders"),
    "DualCLIPLoader": ("clip_name", "text_encoders"),
    "CLIPVisionLoader": ("clip_name", "clip_vision"),
    "StyleModelLoader": ("style_model_name", "style_models"),
    "GLIGENLoader": ("gligen_name", "gligen"),
    "UpscaleModelLoader": ("model_name", "upscale_models"),
}

_MODEL_LIKE_EXTS = frozenset({".safetensors", ".ckpt", ".pt", ".pth", ".bin", ".gguf", ".onnx", ".tensor"})
_ALL_FOLDERS = ("checkpoints", "loras", "vae", "controlnet", "diffusion_models",
                "text_encoders", "clip_vision", "style_models", "upscale_models", "gligen")


def scan_workflow_for_missing(workflow):
    """Proactively scan a workflow dict and list every referenced model that
    does not exist on disk.  Supports both the prompt format {"1": {"class_type": ...}}
    and the node-list format {"nodes": [{"class_type": ...}]}.
    """
    missing = []
    nodes = []
    folder_paths = _import_folder_paths()

    # Normalise to node-list form
    if isinstance(workflow, dict):
        if "nodes" in workflow:
            nodes = workflow["nodes"]
        else:
            for key, value in workflow.items():
                if isinstance(value, dict) and "class_type" in value:
                    node_with_id = dict(value)
                    node_with_id["_id"] = key
                    nodes.append(node_with_id)

    for node in nodes:
        if not isinstance(node, dict):
            continue
        class_type = node.get("class_type", "")
        node_inputs = node.get("inputs", {})
        node_id = node.get("id") or node.get("_id", "?")

        if not isinstance(node_inputs, dict):
            continue

        # 1) Known mapping
        mapping = NODE_MODEL_INPUTS.get(class_type)
        if mapping:
            field, folder_key = mapping
            filename = node_inputs.get(field, "")
            if isinstance(filename, str) and filename.strip():
                if folder_key in folder_paths.folder_names_and_paths:
                    try:
                        full_path = folder_paths.get_full_path(folder_key, filename)
                    except Exception:
                        full_path = None
                else:
                    full_path = None
                if full_path is None:
                    missing.append({
                        "name": filename,
                        "type": folder_key,
                        "node_id": str(node_id),
                        "node_type": class_type,
                    })
            continue   # mapped node handled — skip generic fallback

        # 2) Generic fallback: scan any input that looks like a model filename
        for field, value in node_inputs.items():
            if not isinstance(value, str) or not value.strip():
                continue
            if not any(value.lower().endswith(ext) for ext in _MODEL_LIKE_EXTS):
                continue
            # Check if this filename exists in any known model folder
            found = False
            for folder_key in _ALL_FOLDERS:
                if folder_key not in folder_paths.folder_names_and_paths:
                    continue
                try:
                    if folder_paths.get_full_path(folder_key, value):
                        found = True
                        break
                except Exception:
                    continue
            if not found:
                missing.append({
                    "name": value,
                    "type": "unknown",
                    "node_id": str(node_id),
                    "node_type": class_type,
                })

    # Also record into global missing-model list so auto-polling picks them up.
    try:
        import mm_error_hook as error_hook
        for item in missing:
            error_hook.record_missing(
                item["name"],
                source=f"scan:{item['type']}",
                details={"node_type": item.get("node_type", ""), "node_id": item.get("node_id", "")},
            )
    except Exception as exc:
        import mm_logger as logger
        logger.warning(f"Failed to persist scan results: {exc.__class__.__name__}: {exc}")

    return missing
