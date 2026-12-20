"""议员 Agent 的图片能力：生成与阅读。

生成默认走 Pollinations（无需密钥，失败会返回明确错误）；也可以把
`skills.image.provider` 改成 `openai`，用 OpenAI 兼容的 images 接口。
阅读优先使用配置的视觉模型；没有视觉后端时退回本机 OCR（可选依赖）。
"""

from __future__ import annotations

import base64
import json
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote

import requests

from . import config as cfgmod
from .llm import LLMClient


def _slug(text: str, limit: int = 28) -> str:
    cleaned = re.sub(r"[\\/:*?\"<>|\s]+", "_", text or "image").strip("_")
    return (cleaned or "image")[:limit]


def generate_image(prompt: str, cfg: dict[str, Any]) -> Path:
    """按提示词生成图片并保存到 outputs/，返回路径。"""
    cfg_image = dict((cfg.get("skills", {}) or {}).get("image", {}) or {})
    provider = str(cfg_image.get("provider", "pollinations")).lower()
    width = int(cfg_image.get("width", 1024))
    height = int(cfg_image.get("height", 1024))
    timeout = int(cfg_image.get("timeout", 90))
    out_dir = cfgmod.output_dir(cfg)
    base = f"{time.strftime('%Y%m%d-%H%M%S')}_image_{_slug(prompt)}"
    if provider == "openai":
        backend = cfgmod.get_backend(cfg, cfg_image.get("backend") or cfg.get("default_backend"))
        key = cfgmod.resolve_api_key(backend)
        if not key:
            raise RuntimeError("图片生成使用 openai 时需要配置 API Key")
        base_url = (cfg_image.get("base_url") or backend.get("base_url") or "").rstrip("/")
        model = cfg_image.get("model") or "gpt-image-1"
        resp = requests.post(
            f"{base_url}/images/generations",
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json={
                "model": model,
                "prompt": prompt,
                "size": f"{width}x{height}",
                "n": 1,
            },
            timeout=timeout,
        )
        resp.raise_for_status()
        data = resp.json()
        item = (data.get("data") or [{}])[0]
        if item.get("b64_json"):
            raw = base64.b64decode(item["b64_json"])
        elif item.get("url"):
            raw = requests.get(item["url"], timeout=timeout).content
        else:
            raise RuntimeError("图片接口没有返回 b64_json 或 url")
        path = out_dir / f"{base}.png"
        path.write_bytes(raw)
        return path

    # Pollinations：公开的无密钥文生图端点，适合本地个人工具作为默认方案
    url = (
        "https://image.pollinations.ai/prompt/"
        + quote(prompt[:900], safe="")
        + f"?width={width}&height={height}&model={quote(str(cfg_image.get('model', 'flux')))}&nologo=true"
    )
    resp = requests.get(
        url,
        timeout=timeout,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 Chrome/122.0 Safari/537.36",
            "Accept": "image/*,*/*",
        },
    )
    resp.raise_for_status()
    content_type = (resp.headers.get("Content-Type") or "").lower()
    if "image" not in content_type and not resp.content.startswith((b"\x89PNG", b"\xff\xd8")):
        raise RuntimeError(f"图片服务没有返回图片（{content_type or '未知类型'}）")
    suffix = ".png"
    if "jpeg" in content_type or "jpg" in content_type:
        suffix = ".jpg"
    path = out_dir / f"{base}{suffix}"
    path.write_bytes(resp.content)
    return path


def _data_uri(path: Path) -> str:
    suffix = path.suffix.lower().lstrip(".") or "png"
    mime = {"jpg": "jpeg", "jpeg": "jpeg", "png": "png", "webp": "webp", "gif": "gif"}.get(
        suffix, "png"
    )
    raw = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:image/{mime};base64,{raw}"


def _image_meta(path: Path) -> str:
    lines = [f"- 文件：{path}", f"- 大小：{path.stat().st_size / 1024:.1f} KB"]
    try:
        from PIL import Image  # type: ignore

        with Image.open(path) as img:
            lines += [f"- 尺寸：{img.width} × {img.height}", f"- 格式：{img.format or path.suffix}"]
    except Exception:
        pass
    return "\n".join(lines)


def read_image(
    path: str | Path,
    question: str,
    client: LLMClient,
    cfg: dict[str, Any],
) -> str:
    """读图：优先视觉模型，其次本机 OCR，最后给出可诊断的错误。"""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(str(p))
    vision_cfg = dict((cfg.get("skills", {}) or {}).get("vision", {}) or {})
    if vision_cfg.get("enabled"):
        override: dict[str, Any] = {}
        if vision_cfg.get("backend"):
            override["backend"] = vision_cfg["backend"]
        if vision_cfg.get("model"):
            override["model"] = vision_cfg["model"]
        messages = [
            {
                "role": "system",
                "content": "你是图像阅读助手。只描述图片中确实可见的内容；"
                "看不清或无法判断的地方明确说“不确定”，不要补全不存在的文字。",
            },
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": question or "请阅读这张图片，提取其中的文字、图表和数据要点。"},
                    {"type": "image_url", "image_url": {"url": _data_uri(p)}},
                ],
            },
        ]
        text = client.chat(messages, override).strip()
        if len(text) > 20:
            return f"# 图片阅读：{p.name}\n\n{_image_meta(p)}\n\n## 结果\n\n{text}"

    # 本机 OCR 兜底
    try:
        import pytesseract  # type: ignore
        from PIL import Image  # type: ignore

        with Image.open(p) as img:
            ocr = pytesseract.image_to_string(img, lang="chi_sim+eng").strip()
        if ocr:
            return (
                f"# 图片 OCR：{p.name}\n\n{_image_meta(p)}\n\n"
                f"> 未启用视觉模型，以下为本机 OCR 结果，可能有识别错误。\n\n## 文字\n\n{ocr}"
            )
    except Exception as exc:
        ocr_error = str(exc)
    else:
        ocr_error = "OCR 没有识别出文字"

    raise RuntimeError(
        "当前没有可用的图片阅读能力。请在 config.json 的 skills.vision 中启用视觉模型"
        "（backend/model 指向支持 image_url 的 OpenAI 兼容模型），"
        f"或安装 Pillow + pytesseract 与 tesseract-ocr。诊断：{ocr_error}"
    )
