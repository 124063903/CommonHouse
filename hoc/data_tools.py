"""议员 Agent 的数据分析工具：CSV / TSV / XLSX / JSON。

不强制安装 pandas：
- CSV/TSV 用标准库解析；
- XLSX 需要可选依赖 openpyxl；
- 图表优先用 matplotlib 输出 PNG，未安装时用标准库生成 SVG。
"""

from __future__ import annotations

import csv
import html
import json
import math
import re
import time
from pathlib import Path
from typing import Any

from . import config as cfgmod
from .llm import LLMClient


def _slug(text: str, limit: int = 24) -> str:
    cleaned = re.sub(r"[\\/:*?\"<>|\s]+", "_", text or "chart").strip("_")
    return (cleaned or "chart")[:limit]


def _to_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and math.isnan(value):
        return ""
    return str(value).strip()


def _decode(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "ignore")


def read_table(path: str | Path, max_rows: int = 5000) -> tuple[list[str], list[list[str]]]:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(str(p))
    suffix = p.suffix.lower()
    if suffix in (".csv", ".tsv", ".txt"):
        text = _decode(p.read_bytes())
        sample = text[:4096]
        delimiter = "\t" if suffix == ".tsv" else ","
        try:
            delimiter = csv.Sniffer().sniff(sample, delimiters=",\t;|").delimiter
        except csv.Error:
            pass
        rows = list(csv.reader(text.splitlines(), delimiter=delimiter))
        rows = [[_to_text(cell) for cell in row] for row in rows if any(c.strip() for c in row)]
        if not rows:
            raise ValueError("表格为空")
        return rows[0], rows[1 : max_rows + 1]
    if suffix in (".xlsx", ".xlsm"):
        try:
            from openpyxl import load_workbook  # type: ignore
        except ImportError as exc:
            raise RuntimeError(
                "读取 Excel 需要 openpyxl：pip install openpyxl"
            ) from exc
        wb = load_workbook(str(p), read_only=True, data_only=True)
        ws = wb.active
        rows = []
        for idx, row in enumerate(ws.iter_rows(values_only=True)):
            if idx >= max_rows + 1:
                break
            values = [_to_text(v) for v in row]
            if any(values):
                rows.append(values)
        wb.close()
        if not rows:
            raise ValueError("Excel 为空")
        return rows[0], rows[1:]
    if suffix == ".json":
        data = json.loads(p.read_text(encoding="utf-8", errors="ignore"))
        if isinstance(data, dict):
            data = data.get("data") or data.get("rows") or [data]
        if not isinstance(data, list) or not data or not isinstance(data[0], dict):
            raise ValueError("JSON 需要是对象数组，或包含 data/rows 数组")
        headers = list(dict.fromkeys(k for item in data for k in item.keys()))
        rows = [[_to_text(item.get(k, "")) for k in headers] for item in data[:max_rows]]
        return headers, rows
    raise ValueError("支持 CSV / TSV / XLSX / JSON")


def _number(value: str) -> float | None:
    raw = (value or "").replace(",", "").replace("%", "").strip()
    if not raw:
        return None
    try:
        return float(raw)
    except ValueError:
        return None


def profile_table(headers: list[str], rows: list[list[str]]) -> dict[str, Any]:
    columns = []
    for idx, name in enumerate(headers):
        values = [(row[idx] if idx < len(row) else "") for row in rows]
        nonempty = [v for v in values if v]
        numbers = [n for n in (_number(v) for v in nonempty) if n is not None]
        numeric = len(numbers) >= max(2, len(nonempty) * 0.6)
        item = {
            "name": name,
            "nonempty": len(nonempty),
            "unique": len(set(nonempty)),
            "numeric": numeric,
        }
        if numeric and numbers:
            item.update(
                {
                    "min": min(numbers),
                    "max": max(numbers),
                    "mean": sum(numbers) / len(numbers),
                }
            )
        columns.append(item)
    return {
        "rows": len(rows),
        "cols": len(headers),
        "columns": columns,
    }


def _fmt(value: float) -> str:
    if abs(value) >= 1000:
        return f"{value:,.2f}"
    return f"{value:.4g}"


def _markdown_table(headers: list[str], rows: list[list[str]], limit: int = 8) -> str:
    picked = rows[:limit]
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in picked:
        cells = [(row[i] if i < len(row) else "").replace("|", "\\|") for i in range(len(headers))]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def analyze_table(
    path: str | Path,
    question: str,
    client: LLMClient | None = None,
    mp=None,
    cfg: dict[str, Any] | None = None,
) -> str:
    headers, rows = read_table(path)
    profile = profile_table(headers, rows)
    lines = [
        f"# 数据分析：{Path(path).name}",
        "",
        "> 由议员 Agent 生成；统计结果基于文件前 5000 行，未自动清洗异常值。",
        "",
        "## 数据概况",
        "",
        f"- 行数：{profile['rows']}",
        f"- 列数：{profile['cols']}",
        f"- 问题：{question or '（未指定，做概览分析）'}",
        "",
        "## 字段概况",
        "",
        "| 字段 | 非空 | 唯一值 | 类型 | 最小 | 最大 | 均值 |",
        "| --- | ---: | ---: | --- | ---: | ---: | ---: |",
    ]
    for col in profile["columns"]:
        if col["numeric"]:
            lines.append(
                f"| {col['name']} | {col['nonempty']} | {col['unique']} | 数值 | "
                f"{_fmt(col.get('min', 0))} | {_fmt(col.get('max', 0))} | "
                f"{_fmt(col.get('mean', 0))} |"
            )
        else:
            lines.append(f"| {col['name']} | {col['nonempty']} | {col['unique']} | 文本 | - | - | - |")
    lines += ["", "## 数据预览", "", _markdown_table(headers, rows), ""]

    numeric_cols = [c for c in profile["columns"] if c.get("numeric")]
    if numeric_cols:
        lines += ["## 数值摘要", ""]
        for col in numeric_cols:
            lines.append(
                f"- **{col['name']}**：最小 {_fmt(col['min'])}，最大 {_fmt(col['max'])}，"
                f"均值 {_fmt(col['mean'])}，非空 {col['nonempty']} 条"
            )
        lines.append("")

    if client and question:
        sample = _markdown_table(headers, rows, limit=5)
        prompt = (
            "你是数据分析助手。请基于下面的字段概况和样本，回答用户的问题；"
            "只能使用已给出的事实，缺什么数据就明确说缺什么。\n"
            f"【问题】{question}\n"
            f"【字段概况】{json.dumps(profile, ensure_ascii=False)}\n"
            f"【样本】\n{sample}\n"
            "输出 3~6 条要点，不要编造统计量。"
        )
        try:
            override = dict(getattr(mp, "llm", {}) or {})
            override["temperature"] = 0.2
            override["max_tokens"] = max(int(override.get("max_tokens", 900)), 900)
            insight = client.chat(
                [
                    {"role": "system", "content": "你只基于给定数据回答，不编造。"},
                    {"role": "user", "content": prompt},
                ],
                override,
            ).strip()
            if len(insight) > 20:
                lines += ["## 分析要点", "", insight, ""]
        except Exception:
            pass
    return "\n".join(lines).strip() + "\n"


def _svg_chart(headers: list[str], rows: list[list[str]], x_idx: int, y_idx: int, path: Path) -> Path:
    points = []
    for row in rows[:12]:
        label = row[x_idx] if x_idx < len(row) else ""
        value = _number(row[y_idx] if y_idx < len(row) else "")
        if value is not None:
            points.append((label, value))
    if not points:
        raise ValueError("没有可绘制的数值列")
    width, height = 960, 540
    left, top, bottom = 90, 60, 80
    plot_w, plot_h = width - left - 50, height - top - bottom
    max_v = max(abs(v) for _l, v in points) or 1
    bar_w = plot_w / max(1, len(points)) * 0.58
    step = plot_w / max(1, len(points))
    bars = []
    labels = []
    for i, (label, value) in enumerate(points):
        bar_h = abs(value) / max_v * (plot_h - 20)
        x = left + step * i + (step - bar_w) / 2
        y = top + plot_h - bar_h if value >= 0 else top + plot_h
        color = "#3b82f6" if value >= 0 else "#ef4444"
        bars.append(
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_w:.1f}" height="{bar_h:.1f}" '
            f'fill="{color}" rx="4"/>'
        )
        labels.append(
            f'<text x="{x + bar_w / 2:.1f}" y="{height - 48}" font-size="14" '
            f'text-anchor="middle" fill="#334155">{html.escape(label[:12])}</text>'
            f'<text x="{x + bar_w / 2:.1f}" y="{y - 8:.1f}" font-size="12" '
            f'text-anchor="middle" fill="#334155">{_fmt(value)}</text>'
        )
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}">
<rect width="100%" height="100%" fill="#f8fafc"/>
<text x="{left}" y="34" font-size="24" font-family="sans-serif" fill="#0f172a">{html.escape(headers[y_idx])} · 条形图</text>
<line x1="{left}" y1="{top + plot_h}" x2="{width - 40}" y2="{top + plot_h}" stroke="#94a3b8"/>
{''.join(bars)}
{''.join(labels)}
</svg>"""
    path.write_text(svg, encoding="utf-8")
    return path


def make_chart(
    path: str | Path,
    cfg: dict[str, Any],
    x_field: str = "",
    y_field: str = "",
) -> tuple[Path, str]:
    headers, rows = read_table(path)
    x_idx = headers.index(x_field) if x_field in headers else 0
    y_idx = headers.index(y_field) if y_field in headers else -1
    if y_idx < 0:
        y_idx = next(
            (i for i, name in enumerate(headers) if any(_number(r[i] if i < len(r) else "") is not None for r in rows)),
            1,
        )
    if y_idx >= len(headers):
        raise ValueError("没有数值列可绘图")
    out_dir = cfgmod.output_dir(cfg)
    base = f"{time.strftime('%Y%m%d-%H%M%S')}_chart_{_slug(Path(path).stem)}"
    png_path = out_dir / f"{base}.png"
    try:
        import matplotlib  # type: ignore

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt  # type: ignore
        from matplotlib import font_manager  # type: ignore

        # 优先找一个中文字体，找不到也不影响柱状图本身
        for name in ("Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "Arial Unicode MS"):
            try:
                font_manager.findfont(name, fallback_to_default=False)
                plt.rcParams["font.sans-serif"] = [name]
                break
            except Exception:
                continue
        plt.rcParams["axes.unicode_minus"] = False
        points = []
        for row in rows[:20]:
            value = _number(row[y_idx] if y_idx < len(row) else "")
            if value is not None:
                points.append((row[x_idx] if x_idx < len(row) else "", value))
        fig, ax = plt.subplots(figsize=(10, 5.6))
        ax.bar([p[0][:12] for p in points], [p[1] for p in points], color="#3b82f6")
        ax.set_title(f"{headers[y_idx]} · 条形图")
        ax.set_xlabel(headers[x_idx])
        ax.set_ylabel(headers[y_idx])
        ax.grid(axis="y", alpha=0.25)
        fig.tight_layout()
        fig.savefig(png_path, dpi=160)
        plt.close(fig)
        return png_path, f"已生成 PNG 图表：{headers[y_idx]} / {headers[x_idx]}"
    except Exception:
        svg_path = out_dir / f"{base}.svg"
        _svg_chart(headers, rows, x_idx, y_idx, svg_path)
        return svg_path, f"已生成 SVG 图表（未安装 matplotlib）：{headers[y_idx]} / {headers[x_idx]}"
