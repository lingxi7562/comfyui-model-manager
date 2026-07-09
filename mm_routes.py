"""All PromptServer routes for the Model Manager panel."""

_ROUTES_READY = False
_REGISTERED_PATHS = set()


async def _json(request):
    try:
        data = await request.json()
    except Exception:
        return {}
    if not isinstance(data, dict):
        raise ValueError("Request body must be a JSON object")
    return data


def _parse_int(value, default, minimum=None, maximum=None):
    if value is None or value == "":
        number = default
    else:
        number = int(value)
    if minimum is not None:
        number = max(minimum, number)
    if maximum is not None:
        number = min(maximum, number)
    return number


def setup_routes():
    global _ROUTES_READY
    if _ROUTES_READY:
        return True
    _ROUTES_FAILED = []

    from aiohttp import web
    try:
        from server import PromptServer
    except ImportError:
        from comfy.server import PromptServer

    routes = PromptServer.instance.routes

    def _register(method, path):
        """Idempotent route registration — skips if already registered."""
        key = (method, path)
        if key in _REGISTERED_PATHS:
            return lambda fn: fn   # no-op: route already exists
        try:
            decorator = getattr(routes, method)(path)
            _REGISTERED_PATHS.add(key)
            return decorator
        except Exception as exc:
            _log_route_error = __import__("logging").getLogger("Model Manager")
            _log_route_error.warning("Failed to register route %s %s: %s", method, path, exc)
            _ROUTES_FAILED.append(key)
            return lambda fn: fn

    def _mutation_endpoint(handler):
        """Wrap a handler with basic CSRF/guard checks."""
        async def wrapper(request):
            ct = request.headers.get("Content-Type", "")
            if request.method in ("POST", "PUT", "PATCH", "DELETE") and "application/json" not in ct:
                return web.json_response({"ok": False, "error": {"message": "Content-Type must be application/json"}}, status=415)
            if request.headers.get("X-ComfyUI-Model-Manager") != "1":
                return web.json_response({"ok": False, "error": {"message": "Missing required header X-ComfyUI-Model-Manager"}}, status=403)
            return await handler(request)
        return wrapper

    def error_response(message, status=500, error=None):
        payload = {"ok": False, "error": {"message": str(message)}}
        if error:
            payload["error"]["type"] = error.__class__.__name__
        return web.json_response(payload, status=status)

    @_register("get", "/model-manager/status")
    async def status(request):
        try:
            import mm_error_hook as error_hook
            import mm_logger as logger

            hooks_ok = error_hook._GET_FULL_PATH_OK if hasattr(error_hook, "_GET_FULL_PATH_OK") else False
            send_sync_ok = error_hook._SEND_SYNC_OK if hasattr(error_hook, "_SEND_SYNC_OK") else False
            logs_ok = bool(logger._BUFFER) if hasattr(logger, "_BUFFER") else False
            return web.json_response({
                "ok": True,
                "routes": True,
                "hooks_installed": hooks_ok,
                "send_sync_installed": send_sync_ok,
                "has_logs": logs_ok,
            })
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)})

    @_register("get", "/model-manager/tokens")
    async def tokens_get(request):
        try:
            import mm_registry as registry

            return web.json_response({"civitai": bool(registry.get_token("civitai")), "huggingface": bool(registry.get_token("huggingface"))})
        except Exception as exc:
            return error_response("Failed to read token status", error=exc)

    @_register("post", "/model-manager/tokens")
    @_mutation_endpoint
    async def tokens_save(request):
        try:
            import mm_registry as registry

            try:
                data = await _json(request)
            except ValueError as exc:
                return error_response(str(exc), status=400)
            provider = data.get("provider")
            if provider not in ("civitai", "hf", "huggingface"):
                return error_response("provider must be civitai or huggingface", status=400)
            registry.save_token(provider, data.get("token"))
            return web.json_response({"ok": True})
        except Exception as exc:
            return error_response("Failed to save token", error=exc)

    @_register("delete", "/model-manager/tokens/{provider}")
    @_mutation_endpoint
    async def tokens_delete(request):
        try:
            import mm_registry as registry

            provider = request.match_info["provider"]
            if provider not in ("civitai", "hf", "huggingface"):
                return error_response("provider must be civitai or huggingface", status=400)
            registry.delete_token(provider)
            return web.json_response({"ok": True})
        except Exception as exc:
            return error_response("Failed to delete token", error=exc)

    @_register("post", "/model-manager/tokens/validate")
    @_mutation_endpoint
    async def tokens_validate(request):
        try:
            import mm_registry as registry
            import mm_downloader as downloader

            try:
                data = await _json(request)
            except ValueError as exc:
                return error_response(str(exc), status=400)
            provider = data.get("provider")
            if provider not in ("civitai", "hf", "huggingface"):
                return error_response("provider must be civitai or huggingface", status=400)
            token = data.get("token") or registry.get_token(provider)
            if provider in ("hf", "huggingface"):
                result = downloader.validate_hf_token(token)
            else:
                result = downloader.validate_civitai_token(token)
            return web.json_response(result)
        except RuntimeError as exc:
            return error_response(str(exc), status=503, error=exc)
        except Exception as exc:
            return error_response("Failed to validate token", error=exc)

    @_register("post", "/model-manager/tokens/import-colab")
    @_mutation_endpoint
    async def tokens_import_colab(request):
        """Import a token from a Google Colab secret by name."""
        try:
            import mm_registry as registry
            import mm_downloader as downloader

            try:
                data = await _json(request)
            except ValueError as exc:
                return error_response(str(exc), status=400)
            secret_name = str(data.get("secret_name", "")).strip()
            provider = data.get("provider", "civitai")
            if not secret_name:
                return error_response("secret_name is required", status=400)
            if provider not in ("civitai", "hf", "huggingface"):
                return error_response("provider must be civitai or huggingface", status=400)
            try:
                from google.colab import userdata
            except ImportError:
                return error_response("Not running in Google Colab — userdata not available", status=500)
            try:
                token = userdata.get(secret_name)
            except Exception as exc:
                return error_response(f"Colab secret '{secret_name}' not found or inaccessible: {exc}", status=404)
            if not token:
                return error_response(f"Colab secret '{secret_name}' is empty", status=404)
            # Validate the token before saving
            if provider in ("hf", "huggingface"):
                result = downloader.validate_hf_token(token)
            else:
                result = downloader.validate_civitai_token(token)
            if not result.get("ok"):
                return web.json_response(result, status=401)
            registry.save_token(provider, token)
            return web.json_response({"ok": True, "message": f"Imported {provider} token from Colab secret '{secret_name}'"})
        except RuntimeError as exc:
            return error_response(str(exc), status=503, error=exc)
        except Exception as exc:
            return error_response(f"Failed to import from Colab: {exc}", error=exc)

    @_register("get", "/model-manager/search")
    async def search(request):
        try:
            import mm_registry as registry
            import mm_downloader as downloader

            source = request.query.get("source", "civitai")
            if source not in ("civitai", "hf", "huggingface"):
                return error_response("source must be civitai or huggingface", status=400)
            try:
                limit = _parse_int(request.query.get("limit"), 20, minimum=1, maximum=100)
            except (TypeError, ValueError):
                return error_response("limit must be an integer", status=400)
            query = request.query.get("q", "")
            if source in ("hf", "huggingface"):
                items = downloader.search_huggingface(query, limit=limit, token=registry.get_token("huggingface"))
            else:
                items = downloader.search_civitai(query, model_type=request.query.get("type"), limit=limit, token=registry.get_token("civitai"))
            return web.json_response({"items": items})
        except RuntimeError as exc:
            return error_response(str(exc), status=503, error=exc)
        except ValueError as exc:
            return error_response(str(exc), status=400, error=exc)
        except Exception as exc:
            return error_response("Search failed", error=exc)

    @_register("post", "/model-manager/downloads")
    @_mutation_endpoint
    async def downloads_create(request):
        try:
            import mm_registry as registry
            import mm_downloader as downloader

            try:
                data = await _json(request)
            except ValueError as exc:
                return error_response(str(exc), status=400)
            source = data.pop("source", "civitai")
            if source not in ("civitai", "hf", "huggingface"):
                return error_response("source must be civitai or huggingface", status=400)
            if source in ("hf", "huggingface"):
                if not data.get("repo_id") or not data.get("filename"):
                    return error_response("repo_id and filename are required for HuggingFace downloads", status=400)
                data["filename"] = downloader._safe_hf_filename(str(data.get("filename") or ""))
                try:
                    __import__("huggingface_hub")
                except Exception as exc:
                    raise RuntimeError("huggingface_hub is not installed. Run pip install -r requirements.txt") from exc
                data.setdefault("token", registry.get_token("huggingface"))
            else:
                if not data.get("version_id"):
                    return error_response("version_id is required for Civitai downloads", status=400)
                downloader._requests()
                data.setdefault("token", registry.get_token("civitai"))
            job = downloader.manager.enqueue(source, **data)
            return web.json_response(job)
        except RuntimeError as exc:
            return error_response(str(exc), status=503, error=exc)
        except ValueError as exc:
            return error_response(str(exc), status=400, error=exc)
        except Exception as exc:
            return error_response("Failed to create download", error=exc)

    @_register("get", "/model-manager/downloads")
    async def downloads_list(request):
        try:
            import mm_downloader as downloader

            return web.json_response({"jobs": downloader.manager.list_jobs()})
        except Exception as exc:
            return error_response("Failed to list downloads", error=exc)

    @_register("get", "/model-manager/missing")
    async def missing_get(request):
        try:
            import mm_error_hook as error_hook

            return web.json_response({"items": error_hook.get_missing()})
        except Exception as exc:
            return error_response("Failed to list missing models", error=exc)

    @_register("delete", "/model-manager/missing")
    @_mutation_endpoint
    async def missing_clear(request):
        try:
            import mm_error_hook as error_hook

            error_hook.clear_missing()
            return web.json_response({"ok": True})
        except Exception as exc:
            return error_response("Failed to clear missing models", error=exc)

    @_register("post", "/model-manager/scan-workflow")
    @_mutation_endpoint
    async def scan_workflow(request):
        try:
            import mm_registry as registry

            try:
                data = await _json(request)
            except ValueError as exc:
                return error_response(str(exc), status=400)
            workflow = data.get("workflow", {})
            missing = registry.scan_workflow_for_missing(workflow)
            return web.json_response({"missing": missing})
        except Exception as exc:
            return error_response("Failed to scan workflow", error=exc)

    @_register("get", "/model-manager/logs")
    async def logs_get(request):
        try:
            import mm_logger as logger

            try:
                limit = _parse_int(request.query.get("limit"), 300, minimum=1)
            except (TypeError, ValueError):
                return error_response("limit must be an integer", status=400)
            return web.json_response({"items": logger.get_logs(limit)})
        except Exception as exc:
            return error_response("Failed to read logs", error=exc)

    @_register("delete", "/model-manager/logs")
    @_mutation_endpoint
    async def logs_clear(request):
        try:
            import mm_logger as logger

            logger.clear_logs()
            return web.json_response({"ok": True})
        except Exception as exc:
            return error_response("Failed to clear logs", error=exc)

    @_register("get", "/model-manager/logs/export")
    async def logs_export(request):
        try:
            import mm_logger as logger

            return web.FileResponse(logger.export_logs(), headers={"Content-Disposition": "attachment; filename=model_manager.log"})
        except Exception as exc:
            return error_response("Failed to export logs", error=exc)

    if _ROUTES_FAILED:
        _log_route_error = __import__("logging").getLogger("Model Manager")
        _log_route_error.warning("%d routes failed to register, will retry", len(_ROUTES_FAILED))
        return False
    _ROUTES_READY = True
    return True
