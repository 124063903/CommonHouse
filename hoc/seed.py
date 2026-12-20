"""首次启动载入内置知识库。

素材在 knowledge_seed/*.md，全部是原创的程序性常识与决策方法，
不引用版权文本；只在知识库为空时导入，避免重复。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from . import config as cfgmod
from .knowledge import KnowledgeBase
from .storage import Storage

TAG = "默认知识库"


def _title_of(text: str, fallback: str) -> str:
    match = re.search(r"^#\s+(.+)$", text, flags=re.MULTILINE)
    title = match.group(1).strip() if match else fallback
    # 兼容早期素材在标题里写死的标记
    return re.sub(r"[（(]内置默认知识库[)）]\s*$", "", title).strip()


def seed_default_knowledge(
    kb: KnowledgeBase, storage: Storage, cfg: dict[str, Any], force: bool = False
) -> list[str]:
    if not cfg.get("knowledge", {}).get("seed_on_first_run", True) and not force:
        return []
    if storage.list_documents() and not force:
        return []
    seed_dir = cfgmod.SEED_DIR
    if not seed_dir.exists():
        return []
    imported: list[str] = []
    for path in sorted(seed_dir.glob("*.md")):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        title = _title_of(text, path.stem)
        if storage.list_documents() and any(
            d["title"] == title for d in storage.list_documents()
        ):
            continue
        kb.add_text(
            title,
            text,
            scope="global",
            tags=[TAG, "议事程序"] if "议事" in path.name else [TAG],
            source=f"内置:{path.name}",
        )
        imported.append(title)
    return imported
