"""Five plain ComfyUI V1 workflow nodes."""


class _BaseDownloadNode:
    MODEL_TYPE = "checkpoint"
    CATEGORY = "Model Manager"
    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("model_path",)
    FUNCTION = "download"

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "source": (["civitai", "huggingface"], {"default": "civitai"}),
                "civitai_version_id": ("INT", {"default": 0, "min": 0}),
                "hf_repo_id": ("STRING", {"default": ""}),
                "hf_filename": ("STRING", {"default": ""}),
            },
            "optional": {
                "filename": ("STRING", {"default": ""}),
                "base_model": ("STRING", {"default": ""}),
            },
        }

    def download(self, source, civitai_version_id, hf_repo_id, hf_filename, filename="", base_model=""):
        import mm_registry as registry
        import mm_downloader as downloader

        source = str(source or "civitai").lower()
        if source == "civitai":
            if not civitai_version_id:
                raise ValueError("civitai_version_id is required for Civitai downloads.")
            result = downloader.download_civitai(
                version_id=int(civitai_version_id),
                model_type=self.MODEL_TYPE,
                filename=filename or None,
                base_model=base_model or None,
                token=registry.get_token("civitai"),
            )
        elif source in ("hf", "huggingface"):
            if not hf_repo_id or not hf_filename:
                raise ValueError("hf_repo_id and hf_filename are required for HuggingFace downloads.")
            result = downloader.download_huggingface(
                repo_id=hf_repo_id,
                filename=hf_filename,
                model_type=self.MODEL_TYPE,
                base_model=base_model or None,
                token=registry.get_token("huggingface"),
            )
        else:
            raise ValueError(f"Unknown source: {source!r}. Must be 'civitai', 'hf', or 'huggingface'")
        return (result.get("path", ""),)


class DownloadCheckpoint(_BaseDownloadNode):
    MODEL_TYPE = "checkpoint"


class DownloadLora(_BaseDownloadNode):
    MODEL_TYPE = "lora"


class DownloadVAE(_BaseDownloadNode):
    MODEL_TYPE = "vae"


class DownloadControlNet(_BaseDownloadNode):
    MODEL_TYPE = "controlnet"


class DownloadUNET(_BaseDownloadNode):
    MODEL_TYPE = "unet"
