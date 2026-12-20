"""调研 Agent（ReAct）：搜索 → 观察 → 再搜索 → 归纳，替代容易失败的裸爬虫。

搜索源：
    search_so(query)     360 搜索（中文结果相关性最好，国内可直连）
    search_bing(query)   Bing RSS（结构稳定，作为 360 的兜底）
    search_wiki(query)   维基百科 API（网络可达时补充；失败静默跳过）
    fetch_page(url)      浏览器 UA 抓正文（失败重试一次，再失败就用搜索摘要）

循环：
    Thought（模型判断还缺什么）→ Action（搜索 / 抓页 / 结束）
    → Observation（命中数、正文长度、关键词覆盖）→ 下一轮
最多 max_queries 轮，最终由模型写出带 [编号] 引用的调研简报；
模型不可用时退化为“计划查询 + 规则归纳”，流程仍然可用。
"""

from __future__ import annotations

import json
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime
from html import unescape
from typing import Any, Callable
from urllib.parse import quote_plus, urlparse

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .crawler import USER_AGENT, extract

StepCallback = Callable[[str, str], None]  # (kind, message)

# 搜索页/正文抓取用浏览器 UA：很多站点会直接 403 掉自报家门的爬虫 UA
BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)
# 这些站点要么反爬严格、要么只是词典释义，抓正文基本无收益
SKIP_HOSTS = (
    "baike.baidu.com",
    "hanyuguoxue.com",
    "cambridge.org",
    "dict.",
    "global.bing.com/dict",
    "ai.so.com",
)
MAX_HTML_BYTES = 4 * 1024 * 1024


# ---------------------------------------------------------------- 数据结构
@dataclass
class SearchHit:
    title: str
    url: str
    snippet: str
    provider: str = "bing"


@dataclass
class ResearchPage:
    title: str
    url: str
    text: str
    ok: bool = True
    error: str = ""
    status: int = 0


@dataclass
class ResearchResult:
    topic: str
    queries: list[str] = field(default_factory=list)
    hits: list[SearchHit] = field(default_factory=list)
    pages: list[ResearchPage] = field(default_factory=list)
    summary: str = ""
    steps: list[dict[str, str]] = field(default_factory=list)
    error: str = ""

    @property
    def evidence_count(self) -> int:
        return len(self.pages) + len(self.hits)


# ---------------------------------------------------------------- 基础工具
def _clean(text: str, limit: int = 400) -> str:
    text = re.sub(r"<[^>]+>", "", text or "")
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


def parse_bing_rss(xml_text: str, provider: str = "bing") -> list[SearchHit]:
    """解析 Bing RSS 搜索结果；离线可单测。"""
    hits: list[SearchHit] = []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return hits
    for item in root.iter("item"):
        title = _clean(item.findtext("title") or "", 160)
        link = (item.findtext("link") or "").strip()
        desc = _clean(item.findtext("description") or "", 400)
        if not link:
            continue
        # Bing 有时给跳转链接，取出真实地址
        if "bing.com/ck/a" in link:
            match = re.search(r"[?&]u=a1([^&]+)", link)
            if match:
                try:
                    from base64 import urlsafe_b64decode

                    raw = match.group(1)
                    link = urlsafe_b64decode(raw + "==").decode("utf-8", "ignore")
                except Exception:
                    pass
        hits.append(SearchHit(title=title or link, url=link, snippet=desc, provider=provider))
    return hits


def parse_so_results(html: str) -> list[SearchHit]:
    """解析 360 搜索结果页；离线可单测。"""
    hits: list[SearchHit] = []
    pattern = re.compile(
        r'<h3[^>]*class="[^"]*res-title[^"]*"[^>]*>\s*<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>',
        re.S,
    )
    for match in pattern.finditer(html or ""):
        url = unescape(match.group(1)).strip()
        title = _clean(match.group(2), 200)
        if not url.startswith("http") or not title:
            continue
        window = html[match.end() : match.end() + 3000]
        snippet = ""
        for desc_pattern in (
            r'<p[^>]*class="[^"]*res-desc[^"]*"[^>]*>(.*?)</p>',
            r'<span[^>]*class="[^"]*res-list-summary[^"]*"[^>]*>(.*?)</span>',
            r'<div[^>]*class="[^"]*res-comm-con[^"]*"[^>]*>(.*?)</div>',
        ):
            found = re.search(desc_pattern, window, re.S)
            if found:
                snippet = _clean(found.group(1), 400)
                if snippet:
                    break
        hits.append(SearchHit(title=title, url=url, snippet=snippet, provider="so"))
    return hits


def _is_junk(hit: SearchHit) -> bool:
    title = hit.title or ""
    url = hit.url or ""
    if any(word in title for word in ("汉语词语", "词典", "的意思", "翻译", "读音", "笔画")):
        return True
    return any(host in url for host in SKIP_HOSTS)


def _topic_terms(topic: str) -> list[str]:
    """把主题拆成用于相关度打分的词块（中文按空格/标点切，保留 2 字以上）。"""
    parts = re.split(r"[\s，。、；：,.;:/|（）()\[\]【】\"“”]+", topic or "")
    terms = [p for p in parts if len(p) >= 2]
    return terms or [topic.strip()] if topic.strip() else []


def _match_score(term: str, text: str) -> float:
    """完整命中得满分；长主题按 2 字片段覆盖率给部分分，避免整句不出现就判 0。"""
    if not term or not text:
        return 0.0
    if term in text:
        return 3.0
    if len(term) < 4:
        return 0.0
    grams = {term[i : i + 2] for i in range(len(term) - 1)}
    if not grams:
        return 0.0
    coverage = sum(1 for gram in grams if gram in text) / len(grams)
    return 2.0 * coverage if coverage >= 0.5 else 0.0


def rank_hits(hits: list[SearchHit], topic: str) -> list[SearchHit]:
    """按相关度排序并过滤噪声：标题命中权重更高，政府/新闻站点略加分。"""
    terms = _topic_terms(topic)

    def score(hit: SearchHit) -> float:
        title = hit.title or ""
        snippet = hit.snippet or ""
        value = 0.0
        for term in terms:
            value += _match_score(term, title)
            value += _match_score(term, snippet) * 0.4
        host = urlparse(hit.url).netloc
        if any(host.endswith(site) for site in ("gov.cn", "edu.cn", "news.cn", "people.com.cn")):
            value += 1.5
        if hit.provider == "wiki":
            value += 0.5
        return value

    scored = [(score(hit), hit) for hit in hits if not _is_junk(hit)]
    scored.sort(key=lambda pair: pair[0], reverse=True)
    # 有相关结果时丢掉完全不沾边的条目；全都不沾边则保留原顺序供人工判断
    positive = [hit for value, hit in scored if value > 0]
    return positive or [hit for _value, hit in scored]


def _session() -> requests.Session:
    """带连接/读取重试的会话：偶发超时、5xx、429 自动退避重试。"""
    session = requests.Session()
    retry = Retry(
        total=2,
        connect=2,
        read=2,
        status=2,
        backoff_factor=0.6,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset({"GET", "HEAD"}),
        raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retry, pool_connections=8, pool_maxsize=8)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    session.headers.update(
        {
            "User-Agent": BROWSER_UA,
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.6",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Cache-Control": "no-cache",
        }
    )
    return session


def _timeout(value: int | float) -> tuple[float, float]:
    """把单个超时拆成（连接, 读取），避免连接阶段卡死整轮调研。"""
    read = max(3.0, float(value))
    return (min(6.0, read), read)


def _canonical(url: str) -> str:
    """去掉锚点与常见跟踪参数，用于跨搜索源去重。"""
    if not url:
        return ""
    url = url.split("#")[0]
    parsed = urlparse(url)
    query = "&".join(
        part
        for part in parsed.query.split("&")
        if part and not part.lower().startswith(("utm_", "spm=", "from=", "ref="))
    )
    return parsed._replace(query=query, fragment="").geturl().rstrip("/")


def search_so(query: str, timeout: int = 12, session: requests.Session | None = None) -> list[SearchHit]:
    """360 搜索：中文长查询的相关性明显好于 Bing RSS，失败自动重试一次。"""
    sess = session or _session()
    url = f"https://www.so.com/s?q={quote_plus(query)}&ie=utf-8"
    for attempt in range(2):
        try:
            resp = sess.get(url, timeout=_timeout(timeout))
            resp.raise_for_status()
            resp.encoding = "utf-8"
            hits = parse_so_results(resp.text)
            if hits:
                return hits
        except Exception:
            if attempt == 0:
                time.sleep(0.5)
    return []


def search_bing(query: str, timeout: int = 12, session: requests.Session | None = None) -> list[SearchHit]:
    """Bing RSS 搜索：作为 360 的兜底，返回结构化结果。"""
    sess = session or _session()
    for host in ("https://www.bing.com", "https://cn.bing.com"):
        url = f"{host}/search?q={quote_plus(query)}&format=rss&count=10&mkt=zh-CN"
        try:
            resp = sess.get(url, timeout=_timeout(timeout))
            resp.raise_for_status()
            hits = parse_bing_rss(resp.text)
            if hits:
                return hits
        except Exception:
            continue
    return []


def search_web(query: str, timeout: int = 12, session: requests.Session | None = None) -> list[SearchHit]:
    """360 为主、Bing 为辅：360 结果偏少时合并 Bing，最后按 URL 去重。"""
    sess = session or _session()
    hits = search_so(query, timeout=timeout, session=sess)
    if len(hits) < 3:
        hits.extend(search_bing(query, timeout=timeout, session=sess))
    seen: set[str] = set()
    merged: list[SearchHit] = []
    for hit in hits:
        key = _canonical(hit.url)
        if not key or key in seen:
            continue
        seen.add(key)
        merged.append(hit)
    return merged


def search_wiki(query: str, lang: str = "zh", timeout: int = 8) -> list[SearchHit]:
    url = (
        f"https://{lang}.wikipedia.org/w/api.php?action=query&list=search"
        f"&srsearch={quote_plus(query)}&format=json&srlimit=5"
    )
    try:
        resp = requests.get(
            url,
            timeout=timeout,
            headers={"User-Agent": USER_AGENT, "Accept-Language": "zh-CN,zh;q=0.9"},
        )
        resp.raise_for_status()
        data = resp.json()
    except Exception:
        return []
    hits = []
    for item in (data.get("query", {}) or {}).get("search", []) or []:
        title = str(item.get("title") or "").strip()
        if not title:
            continue
        hits.append(
            SearchHit(
                title=title,
                url=f"https://{lang}.wikipedia.org/wiki/{quote_plus(title.replace(' ', '_'))}",
                snippet=_clean(item.get("snippet") or "", 300),
                provider="wiki",
            )
        )
    return hits


def _js_redirect(html: str) -> str:
    """360 的 /link 跳转页用 JS 跳转，取里面的真实地址。"""
    if not html:
        return ""
    for pattern in (
        r'window\.location\.replace\("([^"]+)"\)',
        r"window\.location\.replace\('([^']+)'\)",
        r'http-equiv="refresh"[^>]*URL=[\'"]?([^\'">]+)',
    ):
        match = re.search(pattern, html, re.I)
        if match:
            target = unescape(match.group(1)).strip()
            if target.startswith("http"):
                return target
    return ""


def _fallback_text(html: str) -> str:
    """HTMLParser 抽不出正文时的兜底：去脚本/样式后按块标签切行。"""
    html = re.sub(r"(?is)<(script|style|noscript|svg|canvas|template)[^>]*>.*?</\1>", " ", html)
    html = re.sub(r"(?is)<br\s*/?>|</p>|</div>|</li>|</h[1-6]>|</tr>", "\n", html)
    text = re.sub(r"(?s)<[^>]+>", " ", html)
    text = unescape(text)
    text = re.sub(r"[ \t\u00a0]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return "\n".join(line.strip() for line in text.splitlines() if len(line.strip()) >= 2).strip()


def _headers_for(url: str) -> dict[str, str]:
    host = urlparse(url).netloc
    referer = "https://www.so.com/" if "so.com" in host else (f"https://{host}/" if host else "https://www.so.com/")
    return {
        "User-Agent": BROWSER_UA,
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.6",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Referer": referer,
    }


def _read_limited(resp: requests.Response) -> bytes:
    raw = b""
    for chunk in resp.iter_content(64 * 1024):
        if not chunk:
            continue
        raw += chunk
        if len(raw) >= MAX_HTML_BYTES:
            break
    return raw


def _decode_html(resp: requests.Response, raw: bytes) -> str:
    """多编码尝试：优先响应头，但 ISO-8859-1 常是误报，用乱码比例挑最优。"""
    candidates: list[str] = []
    header_encoding = (resp.encoding or "").strip()
    if header_encoding and header_encoding.lower() not in ("iso-8859-1", "latin-1"):
        candidates.append(header_encoding)
    apparent = ""
    try:
        # 直接对已读取的字节做检测，避免 stream 响应再被完整读一遍
        from charset_normalizer import from_bytes

        best = from_bytes(raw).best()
        apparent = str(best.encoding) if best and best.encoding else ""
    except Exception:
        apparent = ""
    for encoding in (apparent, "utf-8", "gb18030"):
        if encoding and encoding not in candidates:
            candidates.append(encoding)

    best_text = ""
    best_score = float("inf")
    for encoding in candidates:
        try:
            text = raw.decode(encoding, errors="replace")
        except LookupError:
            continue
        # 替换符与典型 UTF-8 被当 Latin-1 解码后的乱码片段越少越好
        score = text.count("\ufffd") + sum(
            text.count(mark) for mark in ("Ã", "Â", "å", "æ", "ç", "è", "é", "¤")
        ) * 0.2
        if score < best_score:
            best_text, best_score = text, score
    return best_text or raw.decode("utf-8", errors="replace")


def fetch_page(
    url: str,
    timeout: int = 12,
    max_chars: int = 16000,
    session: requests.Session | None = None,
) -> ResearchPage:
    """抓正文：浏览器 UA + 重试 + 跟随 JS 跳转 + 限流限体积；失败返回 ok=False。"""
    if any(host in url for host in SKIP_HOSTS):
        return ResearchPage(title=url, url=url, text="", ok=False, error="站点在跳过名单中")

    sess = session or _session()
    target = url
    error = ""
    for attempt in range(2):
        try:
            resp = None
            html = ""
            final_url = target
            status_code = 0
            content_type = ""
            for _hop in range(4):
                resp = sess.get(
                    target,
                    timeout=_timeout(timeout),
                    headers=_headers_for(target),
                    allow_redirects=True,
                    stream=True,
                )
                status_code = resp.status_code
                final_url = resp.url
                content_type = (resp.headers.get("Content-Type") or "").lower()
                if status_code >= 400:
                    error = f"HTTP {status_code}"
                    resp.close()
                    resp = None
                    break
                raw = _read_limited(resp)
                html = _decode_html(resp, raw)
                redirect = _js_redirect(html)
                resp.close()
                if redirect and _canonical(redirect) != _canonical(target):
                    target = redirect
                    continue
                break
            if resp is None:
                # 4xx 一般不值得重试；其余错误退避后再来一次
                if error.startswith(("HTTP 401", "HTTP 403", "HTTP 404", "HTTP 410")):
                    break
                raise RuntimeError(error or "请求失败")

            if any(word in content_type for word in ("pdf", "image/", "octet-stream", "audio/", "video/")):
                return ResearchPage(
                    title=url,
                    url=final_url,
                    text="",
                    ok=False,
                    error=f"非网页内容：{content_type}",
                    status=status_code,
                )

            title, text, _links = extract(html, final_url)
            text = (text or "").strip()
            if len(text) < 160:
                fallback = _fallback_text(html)
                if len(fallback) > len(text):
                    text = fallback
            if len(text) >= 160:
                return ResearchPage(
                    title=title or url,
                    url=final_url,
                    text=text[:max_chars],
                    ok=True,
                    status=status_code,
                )
            error = f"正文过短（{len(text)} 字，可能是 JS 渲染页）"
        except Exception as exc:
            error = f"{type(exc).__name__}: {str(exc)[:120]}"
            # 连接层失败时尝试切换协议（http ↔ https）
            if attempt == 0:
                if target.startswith("http://"):
                    target = "https://" + target[len("http://") :]
                elif target.startswith("https://"):
                    target = "http://" + target[len("https://") :]
        time.sleep(0.5 * (attempt + 1))
    return ResearchPage(title=url, url=url, text="", ok=False, error=error or "抓取失败")


def _json_block(text: str) -> dict[str, Any]:
    cleaned = (text or "").strip().strip("`")
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end == -1:
        return {}
    try:
        data = json.loads(cleaned[start : end + 1])
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        return {}


# ---------------------------------------------------------------- ReAct Agent
class ResearchAgent:
    def __init__(
        self,
        client,
        cfg: dict[str, Any],
        on_step: StepCallback | None = None,
        llm_override: dict[str, Any] | None = None,
    ) -> None:
        self.client = client
        self.cfg = cfg
        self.research_cfg = dict(cfg.get("research", {}) or {})
        self.on_step = on_step
        self.llm_override = dict(llm_override or {})
        self.session = _session()
        self.max_queries = int(self.research_cfg.get("max_queries", 4))
        self.max_pages = int(self.research_cfg.get("max_pages", 6))
        self.delay = float(self.research_cfg.get("delay", 0.6))
        self.timeout = int(self.research_cfg.get("timeout", 12))
        self.use_wiki = bool(self.research_cfg.get("use_wiki", True))
        self.use_web = bool(self.research_cfg.get("use_web", True))
        self.lang = str(self.research_cfg.get("lang", "zh"))
        self.fetch_budget = float(self.research_cfg.get("fetch_budget", 120))
        self.steps: list[dict[str, str]] = []
        self.hits: list[SearchHit] = []
        self.pages: list[ResearchPage] = []
        self.queries: list[str] = []
        self.seen_urls: set[str] = set()
        self.failed_domains: dict[str, int] = {}

    # ------------------------------------------------------------ 观测
    def _emit(self, kind: str, message: str) -> None:
        self.steps.append(
            {"type": kind, "text": message, "at": datetime.now().strftime("%H:%M:%S")}
        )
        if self.on_step:
            try:
                self.on_step(kind, message)
            except Exception:
                pass

    def _chat(self, messages: list[dict[str, Any]], options: dict[str, Any]) -> str:
        """调研默认走默认后端；议员 Agent 可传入自己的 model 绑定。"""
        merged = dict(options)
        merged.update(self.llm_override)
        merged["max_tokens"] = max(
            int(options.get("max_tokens", 0) or 0),
            int(merged.get("max_tokens", 0) or 0),
        )
        return self.client.chat(messages, merged)

    # ------------------------------------------------------------ 思考
    def plan(self, topic: str) -> list[str]:
        prompt = (
            "你是调研助手。把下面的调研主题拆成 3~4 个互补的中文搜索查询，"
            "覆盖：政策/规范、真实案例、成本或数据、风险与争议。\n"
            "要求：每个查询 6~20 个字，像人在搜索引擎里输入的那样简短；"
            "不要加引号、不要写成问句；其中至少一个查询带上“政策”或“site:gov.cn”。\n"
            f"主题：{topic}\n"
            '只输出 JSON：{"queries": ["查询1", "查询2", "查询3"]}'
        )
        try:
            raw = self._chat(
                [
                    {"role": "system", "content": "你只输出 JSON，不要解释。"},
                    {"role": "user", "content": prompt},
                ],
                {"temperature": 0.3, "max_tokens": 300},
            )
            data = _json_block(raw)
            queries = []
            for item in data.get("queries") or []:
                query = str(item).strip().strip('"“”')
                if query and query not in queries:
                    queries.append(query)
            if queries:
                queries = queries[: self.max_queries]
                # 至少保留一个政府/官方来源查询，避免整份简报都来自自媒体与百科
                if not any("site:gov.cn" in q for q in queries):
                    gov_query = f"{topic} site:gov.cn"
                    if len(queries) >= self.max_queries:
                        queries[-1] = gov_query
                    else:
                        queries.append(gov_query)
                return queries[: self.max_queries]
        except Exception:
            pass
        fallback = [topic, f"{topic} 政策 规定", f"{topic} 案例 经验", f"{topic} 风险 争议"]
        fallback = fallback[: self.max_queries]
        if fallback:
            fallback[-1] = f"{topic} site:gov.cn"
        return fallback

    def decide(self, topic: str, used: list[str], observation: str) -> dict[str, Any]:
        """ReAct 的 Thought/Action：让模型决定继续搜什么或收尾。"""
        prompt = (
            "你在做资料调研，已执行以下查询：\n"
            + ("\n".join(f"- {q}" for q in used) or "（无）")
            + f"\n\n观察到的资料情况：{observation}\n\n"
            f"调研主题：{topic}\n"
            "如果信息已经够写一份有依据的简报，输出 {\"action\":\"finish\"}；"
            "否则输出 {\"action\":\"search\",\"query\":\"一个新的中文查询\"}。"
            "不要重复已用查询。只输出 JSON。"
        )
        try:
            raw = self._chat(
                [
                    {"role": "system", "content": "你只输出 JSON，不要解释。"},
                    {"role": "user", "content": prompt},
                ],
                {"temperature": 0.2, "max_tokens": 200},
            )
            return _json_block(raw)
        except Exception:
            return {}

    # ------------------------------------------------------------ 行动
    def search(self, query: str, topic: str = "") -> list[SearchHit]:
        hits: list[SearchHit] = []
        if self.use_web:
            hits.extend(search_web(query, timeout=self.timeout, session=self.session))
        if self.use_wiki:
            hits.extend(search_wiki(query, lang=self.lang, timeout=min(self.timeout, 10)))
        # 去重 + 过滤明显无效链接
        fresh = []
        for hit in hits:
            url = hit.url
            key = _canonical(url)
            if not url.startswith("http") or not key or key in self.seen_urls:
                continue
            if any(bad in url for bad in ("bing.com", "microsoft.com/", "go.microsoft")):
                continue
            self.seen_urls.add(key)
            fresh.append(hit)
        if topic:
            fresh = rank_hits(fresh, topic)
        self.hits.extend(fresh)
        return fresh

    def collect_pages(self, hits: list[SearchHit]) -> int:
        added = 0
        started = time.monotonic()
        host_count: dict[str, int] = {}
        for page in self.pages:
            host = urlparse(page.url).netloc
            host_count[host] = host_count.get(host, 0) + 1
        for hit in hits:
            if len(self.pages) >= self.max_pages:
                break
            if self.fetch_budget and time.monotonic() - started > self.fetch_budget:
                self._emit("observe", f"抓取超时预算 {self.fetch_budget:.0f}s 已用完，停止抓正文")
                break
            host = urlparse(hit.url).netloc
            # 同一站点最多取 2 篇，避免整份简报被一个网站垄断
            if host_count.get(host, 0) >= 2:
                self._emit("observe", f"同站点已够 2 篇，跳过：{hit.title[:36]}")
                continue
            # 同一站点连续失败 2 次就不再耗时尝试
            if self.failed_domains.get(host, 0) >= 2:
                self._emit("observe", f"同站点连续失败，跳过：{hit.title[:36]}")
                continue
            page = fetch_page(hit.url, timeout=self.timeout, session=self.session)
            if page.ok:
                self.pages.append(page)
                host_count[host] = host_count.get(host, 0) + 1
                added += 1
                self._emit("observe", f"抓取成功：{page.title[:40]}（{len(page.text)} 字）")
            else:
                self.failed_domains[host] = self.failed_domains.get(host, 0) + 1
                self._emit(
                    "observe",
                    f"抓取失败（{page.error or '未知原因'}），保留摘要：{hit.title[:36]}",
                )
            time.sleep(self.delay)
        return added

    def _observation(self) -> str:
        return (
            f"搜索命中 {len(self.hits)} 条，成功抓取正文 {len(self.pages)} 篇；"
            f"已有来源：{'、'.join(h.title[:18] for h in self.hits[:5]) or '无'}"
        )

    # ------------------------------------------------------------ 主流程
    def run(self, topic: str) -> ResearchResult:
        topic = (topic or "").strip()
        if not topic:
            return ResearchResult(topic=topic, error="调研主题为空")

        self._emit("think", f"拆解主题：{topic}")
        self._emit("think", "正在让模型规划检索式…")
        planned = self.plan(topic)
        self._emit("think", "计划查询：" + "；".join(planned))

        used: list[str] = []
        queue = list(planned)
        rounds = 0
        while rounds < self.max_queries:
            rounds += 1
            if queue:
                query = queue.pop(0)
            else:
                self._emit("think", "判断素材是否足够，询问模型…")
                decision = self.decide(topic, used, self._observation())
                if decision.get("action") == "finish":
                    self._emit("think", "模型判断资料已足够，准备归纳")
                    break
                query = str(decision.get("query") or "").strip()
                if not query or query in used:
                    break
            query = query.strip().strip('"“”')
            if not query or query in used:
                continue
            used.append(query)
            self.queries.append(query)
            self._emit("act", f"搜索：{query}")
            fresh = self.search(query, topic)
            self._emit("observe", f"新增 {len(fresh)} 条结果")
            if fresh:
                before = len(self.pages)
                self.collect_pages(fresh[: max(1, self.max_pages - len(self.pages))])
                self._emit("observe", f"本轮新增正文 {len(self.pages) - before} 篇")
            else:
                self._emit("think", "这一轮没有新结果，继续下一查询或收尾")
            if len(self.pages) >= self.max_pages:
                self._emit("think", f"已抓满 {self.max_pages} 篇正文，停止搜索")
                break

        if not self.hits and not self.pages:
            self._emit("error", "没有获取到任何资料，请检查网络或更换搜索源")
            return ResearchResult(
                topic=topic,
                queries=self.queries,
                steps=self.steps,
                error="没有获取到任何资料：请检查网络，或在设置里更换搜索源",
            )

        self._emit("think", f"归纳资料：{len(self.pages)} 篇正文 / {len(self.hits)} 条摘要")
        summary = self.synthesize(topic)
        self._emit("observe", "调研简报已生成，等待确认入库")
        return ResearchResult(
            topic=topic,
            queries=self.queries,
            hits=self.hits,
            pages=self.pages,
            summary=summary,
            steps=self.steps,
        )

    # ------------------------------------------------------------ 归纳
    def _evidence_block(self, max_pages: int = 6, per_page: int = 1200) -> str:
        blocks = []
        for idx, page in enumerate(self.pages[:max_pages], 1):
            blocks.append(f"[{idx}] {page.title}\n来源：{page.url}\n{page.text[:per_page]}")
        used = len(blocks)
        page_urls = {_canonical(page.url) for page in self.pages}
        for hit in self.hits:
            if len(blocks) >= max_pages + 4:
                break
            if _canonical(hit.url) in page_urls:
                continue
            used += 1
            blocks.append(f"[{used}] {hit.title}\n来源：{hit.url}\n（仅搜索摘要）{hit.snippet}")
        return "\n\n".join(blocks)

    def synthesize(self, topic: str) -> str:
        evidence = self._evidence_block()
        prompt = (
            f"调研主题：{topic}\n\n"
            f"资料（带编号与来源）：\n{evidence}\n\n"
            "请写一份可直接入库的中文调研简报，结构：\n"
            "1. 一句话结论\n2. 关键事实（每条后用 [编号] 标注来源）\n"
            "3. 主要分歧或风险\n4. 可执行的下一步\n"
            "要求：只使用上面资料，不编造；资料不足的地方明确写“待核实”；"
            "不要写“作为AI”。"
        )
        try:
            text = self._chat(
                [
                    {"role": "system", "content": "你是严谨的资料研究员，重视来源与不确定性。"},
                    {"role": "user", "content": prompt},
                ],
                {"temperature": 0.3, "max_tokens": 1400},
            )
            if text and len(text.strip()) >= 80:
                return text.strip()
        except Exception:
            pass
        # 兜底：规则归纳
        lines = [f"# 调研简报：{topic}", "", "## 资料来源"]
        for idx, page in enumerate(self.pages, 1):
            lines.append(f"[{idx}] {page.title}　{page.url}")
            lines.append("")
            lines.append(page.text[:500].replace("\n", " "))
            lines.append("")
        if self.hits:
            lines.append("## 搜索摘要")
            for idx, hit in enumerate(self.hits[:8], 1):
                lines.append(f"- {hit.title}：{hit.snippet}（{hit.url}）")
        lines.append("")
        lines.append("> 模型不可用，以上为原始资料汇编，请人工核对后使用。")
        return "\n".join(lines)


# ---------------------------------------------------------------- 入库
def import_result(
    kb,
    result: ResearchResult,
    scope: str = "global",
    tags: list[str] | None = None,
) -> dict[str, Any]:
    """把调研简报和原始页面写进知识库，返回统计与失败明细。

    scope 必须是 "global" 或真实存在的议员 mp_id；不合法时直接报错，
    避免“以为归给了议员，实际写进全局库”的静默错位。
    """
    scope = (scope or "global").strip() or "global"
    if scope != "global":
        storage = getattr(kb, "storage", None)
        if storage is None or storage.get_mp(scope) is None:
            raise ValueError(f"归属议员不存在：{scope}")

    tag_list = list(dict.fromkeys(["调研", result.topic[:20]] + list(tags or [])))
    base_tags = [tag for tag in tag_list if tag]
    docs = 0
    chunks = 0
    failed: list[str] = []

    if result.summary.strip():
        try:
            info = kb.add_text(
                f"调研简报：{result.topic[:40]}",
                result.summary,
                scope=scope,
                tags=base_tags + ["简报"],
                source="research-agent",
            )
            docs += 1
            chunks += int(info.get("chunks", 0))
        except Exception as exc:
            failed.append(f"简报：{exc}")

    for idx, page in enumerate(result.pages, 1):
        if not (page.text or "").strip():
            failed.append(f"第 {idx} 篇正文为空")
            continue
        try:
            info = kb.add_text(
                (page.title or page.url)[:80],
                f"# {page.title}\n\n来源：{page.url}\n\n{page.text}",
                scope=scope,
                tags=base_tags + ["网页"],
                source=page.url,
            )
            docs += 1
            chunks += int(info.get("chunks", 0))
        except Exception as exc:
            failed.append(f"{page.title[:30] or page.url}：{exc}")

    return {"docs": docs, "chunks": chunks, "failed": failed, "scope": scope}
