"""网页抓取入库。

只做“把一篇可读的正文拿回来交给知识库”，不做整站镜像：
- 单页 / 有限多页（默认 8 页），同域名、间隔 1.2s、默认遵守 robots；
- 用 HTMLParser 去掉脚本、样式、导航，保留标题、段落、列表；
- 抓不到正文或超时只跳过该页，不影响整批。
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from html import unescape
from html.parser import HTMLParser
from typing import Iterable
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import requests

USER_AGENT = "HouseOfCommonBot/2.0 (+local personal research; contact: local user)"
SKIP_TAGS = {
    "script",
    "style",
    "noscript",
    "svg",
    "canvas",
    "form",
    "nav",
    "footer",
    "header",
    "aside",
    "iframe",
    "template",
}
BLOCK_TAGS = {
    "p",
    "div",
    "section",
    "article",
    "li",
    "br",
    "h1",
    "h2",
    "h3",
    "h4",
    "tr",
    "blockquote",
    "pre",
}


@dataclass
class Page:
    url: str
    title: str
    text: str


class _Extractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title_parts: list[str] = []
        self.body_parts: list[str] = []
        self.links: list[str] = []
        self._skip_depth = 0
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in SKIP_TAGS:
            self._skip_depth += 1
            return
        if tag == "title":
            self._in_title = True
        if tag == "a":
            href = dict(attrs).get("href")
            if href:
                self.links.append(href)
        if tag in BLOCK_TAGS:
            self.body_parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in SKIP_TAGS and self._skip_depth:
            self._skip_depth -= 1
            return
        if tag == "title":
            self._in_title = False
        if tag in BLOCK_TAGS:
            self.body_parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth:
            return
        text = data.strip()
        if not text:
            return
        if self._in_title:
            self.title_parts.append(text)
        else:
            self.body_parts.append(text)


def extract(html: str, base_url: str = "") -> tuple[str, str, list[str]]:
    """返回 (标题, 正文, 绝对链接列表)。"""
    parser = _Extractor()
    try:
        parser.feed(html)
    except Exception:
        pass
    title = " ".join(parser.title_parts).strip()
    raw = "".join(parser.body_parts)
    raw = unescape(raw)
    raw = re.sub(r"[ \t\u00a0]+", " ", raw)
    raw = re.sub(r"\n{3,}", "\n\n", raw)
    lines = [line.strip() for line in raw.splitlines()]
    # 丢掉过短的导航行，但保留正常短句
    text = "\n".join(line for line in lines if len(line) >= 2)
    links = [urljoin(base_url, href) for href in parser.links if href]
    return title, text.strip(), links


def _same_domain(a: str, b: str) -> bool:
    return urlparse(a).netloc == urlparse(b).netloc


def _robots_allowed(url: str, cache: dict[str, RobotFileParser | None]) -> bool:
    parsed = urlparse(url)
    host = f"{parsed.scheme}://{parsed.netloc}"
    if host not in cache:
        parser = RobotFileParser()
        try:
            parser.set_url(f"{host}/robots.txt")
            parser.read()
            cache[host] = parser
        except Exception:
            cache[host] = None
    parser = cache[host]
    if parser is None:
        return True
    try:
        return parser.can_fetch(USER_AGENT, url)
    except Exception:
        return True


def fetch(url: str, timeout: int = 20) -> tuple[str, str]:
    resp = requests.get(
        url,
        timeout=timeout,
        headers={"User-Agent": USER_AGENT, "Accept-Language": "zh-CN,zh;q=0.9"},
        allow_redirects=True,
    )
    resp.raise_for_status()
    ctype = resp.headers.get("Content-Type", "")
    if "html" not in ctype and "text" not in ctype:
        raise RuntimeError(f"不是网页文本：{ctype or '未知类型'}")
    resp.encoding = resp.apparent_encoding or resp.encoding
    return resp.url, resp.text


def crawl(
    start_url: str,
    max_pages: int = 8,
    same_domain: bool = True,
    delay: float = 1.2,
    timeout: int = 20,
    respect_robots: bool = True,
    max_chars: int = 20000,
    on_page=None,
) -> list[Page]:
    """广度优先抓取，返回含正文的页面列表。on_page(page) 可用于进度显示。"""
    start_url = start_url.strip()
    if not start_url.startswith(("http://", "https://")):
        start_url = "https://" + start_url
    queue: list[str] = [start_url]
    seen: set[str] = set()
    pages: list[Page] = []
    robots_cache: dict[str, RobotFileParser | None] = {}

    while queue and len(pages) < max_pages:
        url = queue.pop(0)
        url = url.split("#")[0]
        if url in seen:
            continue
        seen.add(url)
        if urlparse(url).scheme not in ("http", "https"):
            continue
        if same_domain and not _same_domain(url, start_url):
            continue
        if respect_robots and not _robots_allowed(url, robots_cache):
            continue
        try:
            final_url, html = fetch(url, timeout)
        except Exception as exc:
            if on_page:
                on_page({"url": url, "error": str(exc)})
            continue
        title, text, links = extract(html, final_url)
        if len(text) < 80:
            if on_page:
                on_page({"url": final_url, "error": "正文过短，疑似脚本渲染页"})
        else:
            page = Page(final_url, title or final_url, text[:max_chars])
            pages.append(page)
            if on_page:
                on_page(page)
        for link in links:
            link = link.split("#")[0]
            if link in seen or link in queue:
                continue
            if same_domain and not _same_domain(link, start_url):
                continue
            if re.search(r"\.(jpg|jpeg|png|gif|zip|rar|exe|mp4|mp3|pdf|docx?|xlsx?)$", link, re.I):
                continue
            queue.append(link)
        if queue:
            time.sleep(max(0.0, delay))
    return pages


def pages_to_text(pages: Iterable[Page]) -> str:
    blocks = []
    for page in pages:
        blocks.append(f"# {page.title}\n来源：{page.url}\n\n{page.text}")
    return "\n\n---\n\n".join(blocks)
