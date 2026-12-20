"""集中配置层（v2）。

所有可变参数（LLM 后端、检索、记忆、议事规则、外观、爬虫、技能输出）都收敛在这里：
    data/config.json   用户可改的运行时配置（首次启动自动生成）
    .env               只放密钥，不进配置 JSON
代码里不再出现散落的魔法数字。
"""

from __future__ import annotations

import json
import os
from copy import deepcopy
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

# ---------------------------------------------------------------- 路径
BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
EXPORT_DIR = BASE_DIR / "exports"
MEMORY_DIR = BASE_DIR / "memory"
OUTPUT_DIR = BASE_DIR / "outputs"
SECRETARIAT_DIR = BASE_DIR / "secretariat"
PERSONA_DIR = BASE_DIR / "personas"
ARCHIVE_DIR = DATA_DIR / "archive"
SEED_DIR = BASE_DIR / "knowledge_seed"
DB_PATH = DATA_DIR / "house.db"
CONFIG_PATH = DATA_DIR / "config.json"
VERSION_FILE = DATA_DIR / ".version"

# .env 只用于密钥，路径固定
load_dotenv(BASE_DIR / ".env")


# ---------------------------------------------------------------- 默认配置
DEFAULT_CONFIG: dict[str, Any] = {
    # 议员未单独指定后端时使用的后端
    "default_backend": "deepseek",
    "backends": {
        "deepseek": {
            "label": "DeepSeek 官方 API",
            "type": "openai",  # OpenAI 兼容协议 /chat/completions
            "base_url": "https://api.deepseek.com",
            "api_key_env": "DEEPSEEK_API_KEY",
            "api_key": "",
            "model": "deepseek-chat",
            "temperature": 0.85,
            "max_tokens": 900,
            "timeout": 120,
            "thinking": False,
        },
        "ollama": {
            "label": "本地 Ollama",
            "type": "ollama",  # Ollama 原生 /api/chat
            "base_url": "http://127.0.0.1:11434",
            "api_key_env": "",
            "api_key": "",
            "model": "qwen2.5:7b-instruct",
            "temperature": 0.85,
            "max_tokens": 900,
            "timeout": 300,
            "thinking": False,
        },
    },
    # 知识库向量化方案：local（离线哈希向量）/ ollama / openai
    "embedding": {
        "backend": "local",
        "model": "nomic-embed-text",
        "dim": 768,
        "base_url": "http://127.0.0.1:11434",
        "api_key_env": "OPENAI_API_KEY",
        "timeout": 60,
    },
    "knowledge": {
        "chunk_size": 400,
        "chunk_overlap": 80,
        "top_k": 4,
        "min_score": 0.12,
        "seed_on_first_run": True,
    },
    "council": {
        "rounds": 2,
        "speech_max_chars": 600,
        "context_speeches": 6,
        "default_rule": "robert",
    },
    # 跨会议议员记忆
    "memory": {
        "enabled": True,
        "max_entries": 60,
        "inject_entries": 3,
        "summary_every": 1,  # 每 N 场会刷新一次长期立场摘要
    },
    # 网页抓取入库
    "crawler": {
        "max_pages": 8,
        "max_chars": 20000,
        "delay": 1.2,
        "timeout": 20,
        "same_domain_only": True,
        "respect_robots": True,
    },
    # 调研 Agent（搜索 + 百科 + 网页正文），替代裸爬虫
    "research": {
        "max_queries": 4,
        "max_pages": 6,
        "delay": 0.6,
        "timeout": 12,
        "fetch_budget": 120,
        "use_web": True,
        "use_wiki": True,
        "lang": "zh",
    },
    # 议员 Agent 技能
    "skills": {
        "output_dir": "outputs",
        "auto_docx": True,
        "inject_kb": True,
        "max_chars": 4000,
        "image": {
            "provider": "pollinations",
            "width": 1024,
            "height": 1024,
            "model": "flux",
            "timeout": 90,
        },
        "vision": {
            "enabled": False,
            "backend": "",
            "model": "",
        },
        "learning": {
            "import_kb": True,
            "max_notes": 12,
        },
    },
    # 秘书处：会议副产物、会中异步文书
    "secretariat": {
        "output_dir": "secretariat",
        "timeout": 60,
        "max_chars": 5000,
        "inject_chars": 2600,
        "after_meeting": True,
    },
    "ui": {
        "theme": "midnight",  # midnight / parchment / ocean / mono
        "stream_refresh_per_second": 12,
        "clear_on_menu": True,
        "onboarding_done": False,
    },
    # 数据库位置：空 = data/house.db；可指向任意 .db（设置页可切换）
    "database": {
        "path": "",
        "auto_backup_on_start": False,
    },
}


# ---------------------------------------------------------------- 读写
def _deep_merge(base: dict, override: dict) -> dict:
    """把用户配置合并到默认配置上，缺失键自动补齐（升级不炸配置）。"""
    result = deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def ensure_dirs() -> None:
    for path in (
        DATA_DIR,
        EXPORT_DIR,
        MEMORY_DIR,
        OUTPUT_DIR,
        SECRETARIAT_DIR,
        PERSONA_DIR,
        ARCHIVE_DIR,
    ):
        path.mkdir(parents=True, exist_ok=True)


def load_config() -> dict[str, Any]:
    ensure_dirs()
    user_cfg: dict[str, Any] = {}
    if CONFIG_PATH.exists():
        try:
            user_cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            user_cfg = {}
    cfg = _deep_merge(DEFAULT_CONFIG, user_cfg)
    if not CONFIG_PATH.exists():
        save_config(cfg)
    return cfg


def save_config(cfg: dict[str, Any]) -> None:
    ensure_dirs()
    CONFIG_PATH.write_text(
        json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8"
    )


# ---------------------------------------------------------------- 取值助手
def get_backend(cfg: dict[str, Any], name: str | None = None) -> dict[str, Any]:
    """取后端配置，找不到就回落到 default_backend。"""
    backends = cfg.get("backends", {})
    key = name or cfg.get("default_backend")
    if key not in backends:
        key = next(iter(backends))
    backend = dict(backends[key])
    backend["name"] = key
    return backend


def resolve_api_key(backend: dict[str, Any]) -> str:
    """密钥优先取环境变量，其次取配置里的 api_key 字段。"""
    env_name = (backend.get("api_key_env") or "").strip()
    if env_name and os.getenv(env_name):
        return os.getenv(env_name, "")
    return (backend.get("api_key") or "").strip()


def available_backends(cfg: dict[str, Any]) -> list[str]:
    return list(cfg.get("backends", {}).keys())


def output_dir(cfg: dict[str, Any]) -> Path:
    raw = (cfg.get("skills", {}) or {}).get("output_dir") or "outputs"
    path = Path(raw)
    if not path.is_absolute():
        path = BASE_DIR / path
    path.mkdir(parents=True, exist_ok=True)
    return path


def secretariat_dir(cfg: dict[str, Any]) -> Path:
    raw = (cfg.get("secretariat", {}) or {}).get("output_dir") or "secretariat"
    path = Path(raw)
    if not path.is_absolute():
        path = BASE_DIR / path
    path.mkdir(parents=True, exist_ok=True)
    return path


def persona_dir() -> Path:
    PERSONA_DIR.mkdir(parents=True, exist_ok=True)
    return PERSONA_DIR


def resolve_db_path(cfg: dict[str, Any] | None = None) -> Path:
    """当前数据库位置。空值回落到 data/house.db，相对路径按项目根解析。"""
    raw = ""
    if cfg:
        raw = str((cfg.get("database", {}) or {}).get("path") or "").strip()
    path = Path(raw) if raw else DB_PATH
    if not path.is_absolute():
        path = BASE_DIR / path
    return path


def save_env_key(name: str, value: str) -> Path:
    """把密钥写入项目 .env，保留其它行与注释。"""
    env_path = BASE_DIR / ".env"
    lines: list[str] = []
    if env_path.exists():
        try:
            lines = env_path.read_text(encoding="utf-8").splitlines()
        except OSError:
            lines = []
    prefix = f"{name}="
    replaced = False
    for i, line in enumerate(lines):
        if line.strip().startswith(prefix):
            lines[i] = f"{name}={value}"
            replaced = True
            break
    if not replaced:
        lines.append(f"{name}={value}")
    env_path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    os.environ[name] = value
    return env_path
