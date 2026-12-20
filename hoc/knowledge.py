"""知识库：分块、向量化、检索。

- 分块：按段落聚合到 chunk_size，带 overlap，尽量不把一句话切断。
- 向量化：三种后端可切（local 离线哈希 / ollama / openai 兼容）。
  local 不需要任何外部服务，保证断网也能跑；换成语义向量时旧向量会自动失效并提示重建。
- 检索：余弦相似度 + 关键词兜底，返回带文件名和标签的片段，直接进 prompt。
"""

from __future__ import annotations

import hashlib
import math
import re
from pathlib import Path
from typing import Any

import requests

from . import config as cfgmod
from .storage import Storage


# ---------------------------------------------------------------- 分块
def split_text(text: str, chunk_size: int = 400, overlap: int = 80) -> list[str]:
    text = (text or "").replace("\r\n", "\n").strip()
    if not text:
        return []
    # 先按段落，段落过长再按句子切开
    blocks: list[str] = []
    for para in re.split(r"\n\s*\n", text):
        para = para.strip()
        if not para:
            continue
        if len(para) <= chunk_size:
            blocks.append(para)
            continue
        sentences = re.split(r"(?<=[。！？!?；;\.])\s*", para)
        buf = ""
        for sent in sentences:
            if len(buf) + len(sent) <= chunk_size:
                buf += sent
            else:
                if buf:
                    blocks.append(buf)
                buf = sent if len(sent) <= chunk_size else sent[:chunk_size]
        if buf:
            blocks.append(buf)

    chunks: list[str] = []
    buf = ""
    for block in blocks:
        if not buf:
            buf = block
        elif len(buf) + len(block) + 1 <= chunk_size:
            buf = f"{buf}\n{block}"
        else:
            chunks.append(buf)
            tail = buf[-overlap:] if overlap else ""
            buf = (tail + "\n" + block).strip() if tail else block
    if buf:
        chunks.append(buf)
    return [c.strip() for c in chunks if c.strip()]


# ---------------------------------------------------------------- 向量后端
class LocalHashEmbedder:
    """离线哈希向量：字/词 n-gram 哈希到固定维度，做 L2 归一。

    不追求语义泛化，但同主题词汇重合度高时召回稳定，且零依赖零配置。
    """

    def __init__(self, dim: int = 768) -> None:
        self.dim = dim
        self.backend = "local"

    @staticmethod
    def _tokens(text: str) -> list[str]:
        text = text.lower()
        tokens: list[str] = []
        for word in re.findall(r"[a-z0-9_]+", text):
            tokens.append(word)
        han = re.findall(r"[\u4e00-\u9fff]", text)
        tokens.extend(han)
        tokens.extend(han[i] + han[i + 1] for i in range(len(han) - 1))
        return tokens

    def embed_one(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        tokens = self._tokens(text)
        if not tokens:
            return vec
        for token in tokens:
            digest = hashlib.md5(token.encode("utf-8")).digest()
            idx = int.from_bytes(digest[:4], "big") % self.dim
            sign = 1.0 if digest[4] % 2 == 0 else -1.0
            vec[idx] += sign
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self.embed_one(t) for t in texts]


class OllamaEmbedder:
    def __init__(self, base_url: str, model: str, timeout: int = 60) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout
        self.backend = f"ollama:{model}"

    def embed(self, texts: list[str]) -> list[list[float]]:
        # 新版本 /api/embed 支持批量，旧版本回落到 /api/embeddings
        try:
            resp = requests.post(
                f"{self.base_url}/api/embed",
                json={"model": self.model, "input": texts},
                timeout=self.timeout,
            )
            if resp.status_code == 200:
                data = resp.json()
                if data.get("embeddings"):
                    return data["embeddings"]
        except requests.RequestException:
            pass
        vectors: list[list[float]] = []
        for text in texts:
            resp = requests.post(
                f"{self.base_url}/api/embeddings",
                json={"model": self.model, "prompt": text},
                timeout=self.timeout,
            )
            if resp.status_code != 200:
                raise RuntimeError(f"Ollama embedding 失败：{resp.text[:200]}")
            vectors.append(resp.json().get("embedding") or [])
        return vectors


class OpenAIEmbedder:
    def __init__(self, base_url: str, api_key: str, model: str, timeout: int = 60):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self.backend = f"openai:{model}"

    def embed(self, texts: list[str]) -> list[list[float]]:
        resp = requests.post(
            f"{self.base_url}/embeddings",
            json={"model": self.model, "input": texts},
            headers={"Authorization": f"Bearer {self.api_key}"},
            timeout=self.timeout,
        )
        if resp.status_code != 200:
            raise RuntimeError(f"Embedding 接口失败：{resp.text[:200]}")
        data = resp.json().get("data") or []
        return [item.get("embedding") or [] for item in data]


def build_embedder(cfg: dict[str, Any]):
    emb_cfg = cfg.get("embedding", {})
    kind = (emb_cfg.get("backend") or "local").lower()
    if kind == "ollama":
        return OllamaEmbedder(
            emb_cfg.get("base_url", "http://127.0.0.1:11434"),
            emb_cfg.get("model", "nomic-embed-text"),
            int(emb_cfg.get("timeout", 60)),
        )
    if kind == "openai":
        backend = cfgmod.get_backend(cfg, cfg.get("default_backend"))
        return OpenAIEmbedder(
            emb_cfg.get("base_url") or backend.get("base_url", ""),
            cfgmod.resolve_api_key(
                {"api_key_env": emb_cfg.get("api_key_env", ""), "api_key": ""}
            )
            or backend.get("api_key", ""),
            emb_cfg.get("model", "text-embedding-3-small"),
            int(emb_cfg.get("timeout", 60)),
        )
    return LocalHashEmbedder(int(emb_cfg.get("dim", 768)))


# ---------------------------------------------------------------- 知识库服务
class KnowledgeBase:
    def __init__(self, storage: Storage, cfg: dict[str, Any]) -> None:
        self.storage = storage
        self.cfg = cfg
        self._embedder = None

    @property
    def embedder(self):
        if self._embedder is None:
            self._embedder = build_embedder(self.cfg)
        return self._embedder

    # ---------------------------------------------------------- 入库
    def add_text(
        self,
        title: str,
        text: str,
        scope: str = "global",
        tags: list[str] | None = None,
        source: str = "",
    ) -> dict[str, Any]:
        kb_cfg = self.cfg.get("knowledge", {})
        pieces = split_text(
            text,
            int(kb_cfg.get("chunk_size", 400)),
            int(kb_cfg.get("chunk_overlap", 80)),
        )
        if not pieces:
            raise ValueError("内容为空，未入库")
        doc_id = self.storage.add_document(title, text, scope, tags, source)
        self._index_document(doc_id, scope, pieces)
        return {"doc_id": doc_id, "chunks": len(pieces)}

    def add_file(
        self,
        path: str | Path,
        scope: str = "global",
        tags: list[str] | None = None,
        title: str | None = None,
    ) -> dict[str, Any]:
        p = Path(path)
        if not p.exists():
            raise FileNotFoundError(str(p))
        suffix = p.suffix.lower()
        if suffix in (".txt", ".md", ".markdown", ".csv", ".log", ".json"):
            text = p.read_text(encoding="utf-8", errors="ignore")
        elif suffix == ".pdf":
            try:
                from pypdf import PdfReader  # type: ignore
            except ImportError as exc:
                raise RuntimeError("读取 PDF 需先安装 pypdf：pip install pypdf") from exc
            reader = PdfReader(str(p))
            text = "\n\n".join((page.extract_text() or "") for page in reader.pages)
        elif suffix == ".docx":
            try:
                from docx import Document  # type: ignore
            except ImportError as exc:
                raise RuntimeError("读取 DOCX 需先安装 python-docx：pip install python-docx") from exc
            doc = Document(str(p))
            parts = [para.text for para in doc.paragraphs if para.text.strip()]
            for table in doc.tables:
                for row in table.rows:
                    parts.append(" | ".join(cell.text.strip() for cell in row.cells))
            text = "\n".join(parts)
        else:
            raise RuntimeError(f"暂不支持的文件类型：{suffix}（支持 txt/md/csv/json/pdf/docx）")
        return self.add_text(title or p.stem, text, scope, tags, source=str(p))

    def _index_document(self, doc_id: str, scope: str, pieces: list[str]) -> None:
        try:
            vectors = self.embedder.embed(pieces)
            backend = getattr(self.embedder, "backend", "local")
            dim = len(vectors[0]) if vectors else 0
        except Exception:
            # 向量化失败也不阻塞入库：留空向量，检索时走关键词兜底
            vectors = [[] for _ in pieces]
            backend, dim = "", 0
        chunks = [
            {"text": piece, "scope": scope, "embedding": vec, "dim": dim}
            for piece, vec in zip(pieces, vectors)
        ]
        self.storage.replace_chunks(doc_id, chunks, backend, dim)

    def reindex_all(self) -> int:
        """切换 embedding 后端后重建全部向量，返回重建的分块数。"""
        total = 0
        kb_cfg = self.cfg.get("knowledge", {})
        for doc in self.storage.list_documents():
            raw = self.storage.get_document(doc["doc_id"])
            if not raw:
                continue
            pieces = split_text(
                raw.get("text", ""),
                int(kb_cfg.get("chunk_size", 400)),
                int(kb_cfg.get("chunk_overlap", 80)),
            )
            self._index_document(doc["doc_id"], doc["scope"], pieces)
            total += len(pieces)
        return total

    # ---------------------------------------------------------- 检索
    def search(
        self,
        query: str,
        scopes: list[str],
        top_k: int | None = None,
        min_score: float | None = None,
    ) -> list[dict[str, Any]]:
        kb_cfg = self.cfg.get("knowledge", {})
        top_k = int(top_k or kb_cfg.get("top_k", 4))
        min_score = float(
            kb_cfg.get("min_score", 0.12) if min_score is None else min_score
        )
        rows = self.storage.iter_chunks(scopes)
        if not rows or not query.strip():
            return []

        vector_scores: dict[str, float] = {}
        try:
            qvec = self.embedder.embed([query])[0]
        except Exception:
            qvec = []
        if qvec:
            qdim = len(qvec)
            for row in rows:
                vec = row["embedding"]
                if not vec or len(vec) != qdim:
                    continue  # 维度不一致（换过后端）→ 交给关键词兜底
                score = sum(a * b for a, b in zip(qvec, vec))
                vector_scores[row["chunk_id"]] = score

        # 关键词兜底分数：查询词在片段的覆盖率
        qterms = set(self._terms(query))
        keyword_scores = {}
        for row in rows:
            terms = set(self._terms(row["text"]))
            if not qterms:
                keyword_scores[row["chunk_id"]] = 0.0
            else:
                keyword_scores[row["chunk_id"]] = len(qterms & terms) / len(qterms)

        scored = []
        for row in rows:
            cid = row["chunk_id"]
            vec_score = vector_scores.get(cid)
            kw_score = keyword_scores.get(cid, 0.0)
            if vec_score is not None:
                score = 0.75 * max(vec_score, 0.0) + 0.25 * kw_score
            else:
                score = kw_score * 0.6
            if score >= min_score:
                scored.append((score, row))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [
            {
                "score": round(score, 4),
                "text": row["text"],
                "doc_id": row["doc_id"],
                "doc_title": row["doc_title"],
                "scope": row["scope"],
                "tags": row["tags"],
            }
            for score, row in scored[:top_k]
        ]

    @staticmethod
    def _terms(text: str) -> list[str]:
        text = text.lower()
        words = re.findall(r"[a-z0-9_]{2,}", text)
        han = re.findall(r"[\u4e00-\u9fff]", text)
        grams = [han[i] + han[i + 1] for i in range(len(han) - 1)]
        return words + grams
