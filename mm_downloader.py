"""Civitai, HuggingFace, and threaded download queue in one flat module."""

import os
import re
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote, urlparse

import mm_logger as logger

CIVITAI_API = "https://civitai.com/api/v1"
CIVITAI_DOWNLOAD = "https://civitai.com/api/download/models"
_WIN_RESERVED = frozenset({
    "con", "prn", "aux", "nul",
    "com1", "com2", "com3", "com4", "com5", "com6", "com7", "com8", "com9",
    "lpt1", "lpt2", "lpt3", "lpt4", "lpt5", "lpt6", "lpt7", "lpt8", "lpt9",
})
_EXECUTOR = ThreadPoolExecutor(max_workers=3, thread_name_prefix="model-manager")
# NOTE: _PATH_LOCKS accumulates one lock per unique download target.
# This is acceptable for normal usage (hundreds of models, not millions).
_PATH_LOCKS = {}
_PATH_LOCKS_LOCK = threading.Lock()


def _get_path_lock(path):
    with _PATH_LOCKS_LOCK:
        if path not in _PATH_LOCKS:
            _PATH_LOCKS[path] = threading.Lock()
        return _PATH_LOCKS[path]


def _sanitize_error(value):
    msg = re.sub(r"([?&]token=)[^&\s]+", r"\1<redacted>", str(value))
    return re.sub(r"Authorization['\"]?:?\s*(Bearer\s+)?\S+", "Authorization: [REDACTED]", msg, flags=re.IGNORECASE)


def _requests():
    try:
        import requests

        return requests
    except Exception as exc:
        raise RuntimeError("The 'requests' package is required. Install this plugin's requirements.txt") from exc


def _headers(token=None):
    headers = {"User-Agent": "ComfyUI-Model-Manager/1.0"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _safe_hf_filename(filename):
    value = str(filename or "").strip().replace("\\", "/")
    if not value:
        raise ValueError("HuggingFace filename is required")
    parts = [p for p in value.split("/") if p]
    if not parts:
        raise ValueError("HuggingFace filename is required")
    if value.startswith("/") or len(value) >= 2 and value[1] == ":":
        raise ValueError("HuggingFace filename must be a relative path")
    for part in parts:
        if part in ("", ".", ".."):
            raise ValueError("HuggingFace filename must not contain . or .. components")
        stripped = part.strip(" .")
        if stripped != part or not stripped:
            raise ValueError("HuggingFace filename components must not have leading/trailing spaces or dots")
        stem = part.rsplit(".", 1)[0] if "." in part else part
        if stem.lower() in _WIN_RESERVED:
            raise ValueError("HuggingFace filename uses a Windows reserved name")
    return os.path.join(*parts) if len(parts) > 1 else parts[0]


def _stream_to_file(url, target_path, token=None, progress=None, job_id=None):
    requests = _requests()
    os.makedirs(os.path.dirname(target_path), exist_ok=True)
    tmp_path = target_path + "." + str(job_id or uuid.uuid4().hex[:8]) + ".part"
    try:
        with requests.get(url, headers=_headers(token), stream=True, allow_redirects=True, timeout=60) as response:
            response.raise_for_status()
            total = int(response.headers.get("content-length") or 0)
            downloaded = 0
            with open(tmp_path, "wb") as handle:
                for chunk in response.iter_content(chunk_size=1024 * 1024):
                    if not chunk:
                        continue
                    handle.write(chunk)
                    downloaded += len(chunk)
                    if progress:
                        progress(downloaded, total)
    except Exception as exc:
        raise RuntimeError(_sanitize_error(exc)) from exc
    lock = _get_path_lock(target_path)
    with lock:
        if os.path.exists(target_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass
            return target_path
        try:
            os.replace(tmp_path, target_path)
        except OSError:
            if os.path.exists(target_path):
                os.remove(target_path)
            os.replace(tmp_path, target_path)
    return target_path


def validate_civitai_token(token):
    if not token:
        return {"ok": False, "message": "No Civitai token saved."}
    requests = _requests()
    try:
        response = requests.get(f"{CIVITAI_API}/me", headers=_headers(token), timeout=30)
        if response.status_code == 200:
            data = response.json()
            if not isinstance(data, dict):
                return {"ok": False, "message": "Civitai returned an invalid token response."}
            return {"ok": True, "message": f"Signed in as {data.get('username') or data.get('name') or 'Civitai user'}", "data": data}
        return {"ok": False, "message": f"Civitai rejected the token ({response.status_code})."}
    except ValueError as exc:
        return {"ok": False, "message": "Civitai returned an invalid token response.", "error": _sanitize_error(exc)}
    except Exception as exc:
        return {"ok": False, "message": "Civitai token validation failed.", "error": _sanitize_error(exc)}


def validate_hf_token(token):
    if not token:
        return {"ok": False, "message": "No HuggingFace token saved."}
    try:
        from huggingface_hub import HfApi
    except Exception as exc:
        return {"ok": False, "message": "huggingface_hub is not installed. Run pip install -r requirements.txt", "error": str(exc)}
    try:
        data = HfApi(token=token).whoami()
        return {"ok": True, "message": f"Signed in as {data.get('name') or data.get('fullname') or 'HuggingFace user'}", "data": data}
    except Exception as exc:
        return {"ok": False, "message": f"HuggingFace token validation failed: {_sanitize_error(exc)}"}


def search_civitai(query, model_type=None, limit=20, token=None):
    requests = _requests()
    params = {"query": query or "", "limit": int(limit or 20), "sort": "Most Downloaded"}
    if model_type:
        params["types"] = model_type
    try:
        response = requests.get(f"{CIVITAI_API}/models", params=params, headers=_headers(token), timeout=45)
        response.raise_for_status()
        payload = response.json()
    except ValueError as exc:
        raise RuntimeError(f"Civitai returned an invalid search response: {_sanitize_error(exc)}") from exc
    except Exception as exc:
        raise RuntimeError(f"Civitai search failed: {_sanitize_error(exc)}") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
        raise RuntimeError("Civitai returned an invalid search response")
    items = []
    for model in payload.get("items", []):
        versions = model.get("modelVersions") or []
        version = versions[0] if versions else {}
        files = version.get("files") or []
        file_info = next((f for f in files if f.get("primary")), files[0] if files else {})
        items.append({
            "source": "civitai",
            "id": model.get("id"),
            "version_id": version.get("id"),
            "name": model.get("name"),
            "type": model.get("type"),
            "base_model": version.get("baseModel"),
            "filename": file_info.get("name"),
            "trigger_words": version.get("trainedWords") or [],
        })
    return items


def search_huggingface(query, limit=20, token=None):
    try:
        from huggingface_hub import HfApi
    except Exception as exc:
        raise RuntimeError("huggingface_hub is not installed. Run pip install -r requirements.txt") from exc
    api = HfApi(token=token or None)
    results = []
    models = api.list_models(search=query or "", limit=int(limit or 20), sort="downloads", full=True)
    for model in models:
        siblings = getattr(model, "siblings", None) or []
        files = [getattr(s, "rfilename", "") for s in siblings]
        model_files = [f for f in files if f.lower().endswith((".safetensors", ".ckpt", ".pt", ".pth", ".bin"))]
        # Prefer: root-level files > nested; files matching repo name > generic
        repo_id = getattr(model, "modelId", None) or getattr(model, "id", "")
        repo_stem = repo_id.split("/")[-1].lower() if "/" in repo_id else repo_id.lower()
        repo_norm = "".join(c for c in repo_stem if c.isalnum())
        sub_kw = ("vae", "ae.", "text_encoder", "safety", "tokenizer",
                  "clip", "t5xxl", "openclip", "scheduler")
        def _score(f):
            score = 0
            stem = f.split("/")[-1]  # basename without extension
            stem_lower = stem.lower()
            stem_noext = stem_lower.rsplit(".", 1)[0]
            # Root-level bonus
            if "/" not in f:
                score += 100
            # Repo name match (normalize: remove dots/dashes/underscores)
            file_norm = "".join(c for c in stem_noext if c.isalnum())
            if len(repo_norm) > 3 and repo_norm in file_norm:
                score += 80
            elif len(file_norm) > 3 and file_norm in repo_norm:
                score += 50
            # Penalize known sub-component patterns
            if any(kw in stem_lower for kw in sub_kw):
                score -= 40
            # Penalize very short single-word root files (likely components)
            if "/" not in f and len(stem_noext) < 5:
                score -= 30
            return score
        best = max(model_files, key=_score) if model_files else ""
        results.append({"source": "huggingface", "repo_id": repo_id, "name": repo_id, "filename": best})
    return results


def civitai_version_info(version_id, token=None):
    requests = _requests()
    response = requests.get(f"{CIVITAI_API}/model-versions/{version_id}", headers=_headers(token), timeout=45)
    response.raise_for_status()
    return response.json()


def download_preview(url, target_model_path):
    if not url:
        return None
    parsed = urlparse(url)
    if parsed.scheme not in ("https",):
        return None
    hostname = (parsed.hostname or "").lower()
    if not (hostname == "civitai.com" or hostname.endswith(".civitai.com")):
        return None
    ext = os.path.splitext(parsed.path)[1].lower() or ".jpg"
    if ext not in {".jpg", ".jpeg", ".png", ".webp"}:
        ext = ".jpg"
    preview_path = os.path.splitext(target_model_path)[0] + ".preview" + ext
    tmp_path = preview_path + "." + str(uuid.uuid4().hex[:8]) + ".part"
    try:
        requests = _requests()
        max_preview_size = 10 * 1024 * 1024
        os.makedirs(os.path.dirname(preview_path), exist_ok=True)
        # Civitai image redirects are trusted to resolve to Civitai-controlled CDN hosts.
        with requests.get(url, headers=_headers(None), stream=True, allow_redirects=True, timeout=60) as response:
            response.raise_for_status()
            content_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
            if not content_type.startswith("image/"):
                return None
            total = int(response.headers.get("content-length") or 0)
            if total > max_preview_size:
                return None
            downloaded = 0
            with open(tmp_path, "wb") as handle:
                for chunk in response.iter_content(chunk_size=1024 * 256):
                    if not chunk:
                        continue
                    downloaded += len(chunk)
                    if downloaded > max_preview_size:
                        return None
                    handle.write(chunk)
        os.replace(tmp_path, preview_path)
        return preview_path
    except Exception as exc:
        logger.warning("Preview download failed", url=url, error=str(exc))
        return None
    finally:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass


def write_trigger_words(target_model_path, words):
    if not words:
        return None
    path = os.path.splitext(target_model_path)[0] + ".trigger_words.txt"
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(", ".join([str(w) for w in words if w]))
    return path


def download_civitai(version_id, model_type="checkpoint", filename=None, base_model=None, token=None, progress=None, job_id=None):
    import mm_registry as registry

    info = civitai_version_info(version_id, token=token)
    files = info.get("files") or []
    if not files:
        raise RuntimeError("Civitai version has no downloadable files")
    primary = next((f for f in files if f.get("primary")), files[0] if files else {})
    if not primary.get("name"):
        raise RuntimeError("Civitai version file is missing a filename")
    filename = filename or primary.get("name")
    base_model = base_model or info.get("baseModel")
    target = registry.build_target_path(model_type, filename, base_model=base_model)
    if os.path.exists(target):
        return {"path": target, "skipped": True, "trigger_words": info.get("trainedWords") or []}
    url = primary.get("downloadUrl") or f"{CIVITAI_DOWNLOAD}/{version_id}"
    hostname = urlparse(url or "").hostname or ""
    if not (hostname == "civitai.com" or hostname.endswith(".civitai.com")):
        url = f"{CIVITAI_DOWNLOAD}/{version_id}"
    # Civitai download endpoint requires token as query param (not Bearer header)
    if token and "token=" not in url:
        url = f"{url}{'&' if '?' in url else '?'}token={quote(token, safe='')}"
    download_job_id = job_id or uuid.uuid4().hex[:8]
    tmp_path = target + "." + str(download_job_id) + ".part"
    try:
        _stream_to_file(url, target, token=None, progress=progress, job_id=download_job_id)
    except Exception as exc:
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except Exception:
            pass
        raise
    preview_url = ((info.get("images") or [{}])[0]).get("url")
    download_preview(preview_url, target)
    write_trigger_words(target, info.get("trainedWords") or [])
    return {"path": target, "skipped": False, "trigger_words": info.get("trainedWords") or []}


def download_huggingface(repo_id, filename, model_type="checkpoint", base_model=None, token=None, progress=None):
    import mm_registry as registry

    try:
        from huggingface_hub import hf_hub_download
        from huggingface_hub.utils import validate_repo_id
    except Exception as exc:
        raise RuntimeError("huggingface_hub is not installed. Run pip install -r requirements.txt") from exc
    validate_repo_id(repo_id)
    target_dir = registry.get_install_dir(model_type, base_model=base_model)
    filename = _safe_hf_filename(str(filename or ""))
    final_path = os.path.abspath(os.path.join(target_dir, filename))
    target_root = os.path.abspath(target_dir)
    if os.path.normcase(os.path.commonpath([target_root, final_path])) != os.path.normcase(target_root):
        raise ValueError("HuggingFace filename resolves outside the install directory")
    lock = _get_path_lock(final_path)
    with lock:
        if os.path.exists(final_path):
            return {"path": final_path, "skipped": True, "trigger_words": []}
        path = hf_hub_download(repo_id=repo_id, filename=filename, local_dir=target_dir, token=token or None)
        path = os.path.abspath(path)
        if path != final_path:
            os.replace(path, final_path)
            path = final_path
        if progress:
            try:
                progress(os.path.getsize(path), os.path.getsize(path))
            except Exception:
                pass
        return {"path": path, "skipped": False, "trigger_words": []}


class DownloadManager:
    def __init__(self):
        self.jobs = {}
        self.lock = threading.RLock()

    def enqueue(self, source, **kwargs):
        job_id = uuid.uuid4().hex[:12]
        params = dict(kwargs)
        params.pop("token", None)
        job = {"id": job_id, "source": source, "status": "queued", "progress": 0, "downloaded": 0, "total": 0, "created": time.time(), "result": None, "error": None, "params": params}
        with self.lock:
            self.jobs[job_id] = job
        _EXECUTOR.submit(self._run, job_id, source, kwargs)
        logger.info("Download queued", job_id=job_id, source=source)
        return job

    def _update(self, job_id, **changes):
        with self.lock:
            if job_id in self.jobs:
                self.jobs[job_id].update(changes)

    def _prune(self):
        """Keep at most 50 finished jobs (done/error/cancelled), expire oldest."""
        with self.lock:
            finished = sorted(
                (jid for jid, j in self.jobs.items() if j.get("status") in ("done", "error", "cancelled")),
                key=lambda jid: self.jobs[jid].get("finished") or self.jobs[jid].get("created") or 0,
            )
            if len(finished) > 50:
                for jid in finished[:-50]:
                    self.jobs.pop(jid, None)

    def _run(self, job_id, source, kwargs):
        def progress(done, total):
            pct = int((done / total) * 100) if total else 0
            self._update(job_id, progress=pct, downloaded=done, total=total)

        self._update(job_id, status="running", started=time.time())
        try:
            if source == "civitai":
                result = download_civitai(progress=progress, job_id=job_id, **kwargs)
            elif source in ("hf", "huggingface"):
                result = download_huggingface(progress=progress, **kwargs)
            else:
                raise ValueError(f"Unknown source: {source}")
            self._update(job_id, status="done", progress=100, result=result, finished=time.time())
            logger.info("Download finished", job_id=job_id, path=result.get("path"))
        except Exception as exc:
            error = _sanitize_error(exc)
            self._update(job_id, status="error", error=error, finished=time.time())
            logger.error("Download failed", job_id=job_id, error=error)
        finally:
            self._prune()

    def list_jobs(self):
        with self.lock:
            jobs = []
            for job in self.jobs.values():
                public_job = dict(job)
                public_params = dict(public_job.get("params") or {})
                public_params.pop("token", None)
                public_job["params"] = public_params
                jobs.append(public_job)
            return sorted(jobs, key=lambda j: j.get("created", 0), reverse=True)

manager = DownloadManager()
