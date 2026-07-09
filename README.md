# ComfyUI Model Manager

ComfyUI 模型管理器 —— 自动检测缺失模型，从 **Civitai** 或 **HuggingFace** 一键下载，集成在侧边栏面板中。

## 功能

- **三层缺失模型检测** — 拦截 `folder_paths` 查找、捕获执行错误、支持主动扫描工作流
- **侧边栏面板** — 搜索 Civitai / HuggingFace 模型，预览结果，一键下载
- **下载队列** — 多线程下载，进度实时显示，`.part` 临时文件防损坏，历史记录自动清理
- **令牌管理** — Civitai / HuggingFace 双平台 API Key 保存、验证、删除，支持 Google Colab Secret 导入
- **工作流扫描器** — 点击「Scan Workflow」自动发现当前图中引用的所有缺失模型
- **日志系统** — JSON Lines 格式日志，支持导出，5MB 自动轮转

## 安装

```bash
cd ComfyUI/custom_nodes
git clone https://github.com/YOUR_USERNAME/comfyui-model-manager
cd comfyui-model-manager
pip install -r requirements.txt
```

重启 ComfyUI，侧边栏出现 **Model Manager** 标签页。

> `huggingface_hub` 为可选依赖。如果仅使用 Civitai 下载，无需安装。

## 使用指南

### 下载模型

1. 打开 **Model Manager** 面板
2. 选择来源（Civitai / HuggingFace）和模型类型
3. 输入搜索关键词，点击 **Search**
4. 在结果中点击 **Download**
5. 在 **Download Queue** 区域查看下载进度

### 配置 API 令牌

- **Civitai**：在 [civitai.com/user/account](https://civitai.com/user/account) 获取 API Key
- **HuggingFace**：在 [huggingface.co/settings/tokens](https://huggingface.co/settings/tokens) 创建 Token
- 在面板中输入令牌，点击 **Save**，然后 **Validate** 验证

### Google Colab 使用

在 Colab 侧边栏的「密钥」中创建 `CIVITAI_TOKEN` 和 `HF_TOKEN`，插件启动时自动读取。

也可以在面板中点击 **Import from Colab**，手动输入密钥名导入。

### 查找缺失模型

- 模型加载失败时自动出现在 **Missing Models** 面板
- 点击 **Scan Workflow** 主动扫描当前工作流中的所有模型引用
- 每个缺失模型旁边有 **Download** 按钮，点击自动填充搜索

## 文件结构

```
comfyui-model-manager/
├── __init__.py              # 入口：NODE_CLASS_MAPPINGS、WEB_DIRECTORY、后台重试
├── model_manager_nodes.py   # 5 个 ComfyUI V1 下载节点
├── mm_downloader.py         # Civitai / HuggingFace 搜索、下载、队列管理
├── mm_registry.py           # 令牌存储、模型路径、工作流扫描器
├── mm_routes.py             # 16 个 REST 接口
├── mm_error_hook.py         # 三层缺失模型检测钩子
├── mm_logger.py             # JSON Lines 日志（自动轮转）
├── web/js/panel.js          # 侧边栏面板 UI（CSS 内联）
├── pyproject.toml
├── requirements.txt
└── .gitignore
```

## API 接口

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/model-manager/status` | 插件状态（路由、钩子、日志） |
| GET | `/model-manager/tokens` | 令牌状态 |
| POST | `/model-manager/tokens` | 保存令牌 |
| DELETE | `/model-manager/tokens/{provider}` | 删除令牌 |
| POST | `/model-manager/tokens/validate` | 验证令牌 |
| POST | `/model-manager/tokens/import-colab` | 从 Google Colab 密钥导入令牌 |
| GET | `/model-manager/search` | 搜索模型 |
| POST | `/model-manager/downloads` | 创建下载任务 |
| GET | `/model-manager/downloads` | 查看下载队列 |
| GET | `/model-manager/missing` | 查看缺失模型列表 |
| DELETE | `/model-manager/missing` | 清空缺失模型列表 |
| POST | `/model-manager/scan-workflow` | 扫描当前工作流 |
| GET | `/model-manager/logs` | 读取日志 |
| DELETE | `/model-manager/logs` | 清空日志 |
| GET | `/model-manager/logs/export` | 导出日志文件 |

## ComfyUI 节点

| 节点 | 说明 |
|------|------|
| Download Checkpoint | 下载 Checkpoint 模型 |
| Download LoRA | 下载 LoRA |
| Download VAE | 下载 VAE |
| Download ControlNet | 下载 ControlNet |
| Download UNET | 下载 UNET / 扩散模型 |

## 环境要求

- Python ≥ 3.10
- ComfyUI（V1 自定义节点 API）
- `requests` ≥ 2.28.0
- `huggingface_hub` ≥ 0.23.0（可选，仅 HuggingFace 下载需要）

## 许可证

MIT
