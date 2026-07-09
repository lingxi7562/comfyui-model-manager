# ComfyUI Model Manager

Auto-detect missing models in your ComfyUI workflow and download them from **Civitai** or **HuggingFace** — all from a built-in sidebar panel.

## Features

- **Three-tier missing model detection** — hooks into `folder_paths` lookups, intercepts execution errors, and supports proactive workflow scanning
- **Sidebar panel** — search models on Civitai and HuggingFace, preview results, and download with one click
- **Download queue** — threaded downloads with progress tracking, `.part` temp files, and job history
- **Token management** — save/validate/delete API tokens for both platforms, with Google Colab secret support
- **Workflow scanner** — click "Scan Workflow" to find every missing model referenced in your current graph
- **Log trail** — JSON-lines log with export, auto-rotation (5 MB cap)

## Installation

```bash
cd ComfyUI/custom_nodes
git clone https://github.com/YOUR_USERNAME/comfyui-model-manager
cd comfyui-model-manager
pip install -r requirements.txt
```

Restart ComfyUI. The **Model Manager** tab appears in the sidebar.

> **Note:** `huggingface_hub` is optional. If you only use Civitai, you can skip it.

## Usage

### Download a model

1. Open the **Model Manager** panel
2. Select source (`Civitai` or `HuggingFace`) and model type
3. Enter a search query and click **Search**
4. Click **Download** on any result
5. Monitor progress in the **Download Queue** section

### Set up API tokens

- **Civitai**: Get your API key at [civitai.com/user/account](https://civitai.com/user/account)
- **HuggingFace**: Create a token at [huggingface.co/settings/tokens](https://huggingface.co/settings/tokens)
- Enter the token in the panel and click **Save**, then **Validate**

### Google Colab

On Colab, store your tokens as secrets (key icon in sidebar) with names `CIVITAI_TOKEN` and `HF_TOKEN`. The plugin auto-detects them on startup.

You can also click **Import from Colab** in the panel to import a secret by name.

### Find missing models

- Errors from failed model loads appear automatically in the **Missing Models** panel
- Click **Scan Workflow** to proactively check every model referenced in your current graph
- Each missing model shows a **Download** button that pre-fills the search

## Architecture

```
comfyui-model-manager/
├── __init__.py              # Entry point: NODE_CLASS_MAPPINGS, WEB_DIRECTORY, retry loop
├── model_manager_nodes.py   # 5 ComfyUI V1 download nodes
├── mm_downloader.py         # Civitai + HuggingFace search, download, queue manager
├── mm_registry.py           # Token storage, model path helpers, workflow scanner
├── mm_routes.py             # 16 REST endpoints for the sidebar panel
├── mm_error_hook.py         # Three-tier missing-model detection hooks
├── mm_logger.py             # JSON-lines logger with rotation
├── web/js/panel.js          # Sidebar panel UI (CSS inlined)
├── pyproject.toml
├── requirements.txt
└── .gitignore
```

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET | `/model-manager/status` | Plugin status (hooks, routes, logs) |
| GET | `/model-manager/tokens` | Token status (saved/not saved) |
| POST | `/model-manager/tokens` | Save a token |
| DELETE | `/model-manager/tokens/{provider}` | Delete a token |
| POST | `/model-manager/tokens/validate` | Validate a token against the API |
| POST | `/model-manager/tokens/import-colab` | Import a token from Google Colab secret |
| GET | `/model-manager/search` | Search models (query, source, type, limit) |
| POST | `/model-manager/downloads` | Enqueue a download |
| GET | `/model-manager/downloads` | List download jobs |
| GET | `/model-manager/missing` | List detected missing models |
| DELETE | `/model-manager/missing` | Clear missing models list |
| POST | `/model-manager/scan-workflow` | Scan current workflow for missing models |
| GET | `/model-manager/logs` | Read logs (limit param) |
| DELETE | `/model-manager/logs` | Clear logs |
| GET | `/model-manager/logs/export` | Download log file |

## ComfyUI Nodes

| Node | Description |
|------|-------------|
| Download Checkpoint | Download a checkpoint from Civitai or HuggingFace |
| Download LoRA | Download a LoRA |
| Download VAE | Download a VAE |
| Download ControlNet | Download a ControlNet |
| Download UNET | Download a UNET/diffusion model |

## Requirements

- Python ≥ 3.10
- ComfyUI (V1 custom node API)
- `requests` ≥ 2.28.0
- `huggingface_hub` ≥ 0.23.0 (optional, for HuggingFace downloads)

## License

MIT
