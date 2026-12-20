"""议员与阵容（v3）：全局议员池 + 永久编号 + 自由编组，取消“启用/停用”。

- 议员：全局存在，编号 MP-001 永久不变，增删他人不影响；
- 阵容：一组议员 ID 的引用，可随时增删成员、改名、复制；同一个议员可属于多个阵容；
- 开会时选择阵容，不再依赖单个议员的启用状态。
"""

from __future__ import annotations

from .. import config as cfgmod
from ..models import MP, new_id, preset_mps
from . import widgets as w

FIELD_MENU = [
    ("name", "姓名"),
    ("role", "身份 / 职务"),
    ("faction", "阵营"),
    ("domains", "专业领域"),
    ("persona", "人格描述"),
    ("style", "发言风格"),
    ("beliefs", "核心信条"),
    ("red_lines", "红线（绝不支持）"),
    ("bias", "表决倾向 vote_bias (0~1)"),
    ("model", "绑定模型"),
]


# ---------------------------------------------------------------- 名册
def show_mps(app) -> list[MP]:
    mps = app.storage.list_mps()
    rows = [
        (
            mp.code or "-",
            mp.name,
            mp.faction,
            "、".join(mp.domains[:3]) or "-",
            f"{mp.llm.get('backend', app.cfg.get('default_backend'))}/"
            f"{mp.llm.get('model', '默认')}",
            f"{mp.vote_bias:.2f}",
            f"{len(app.memory.load(mp.mp_id)['entries'])}",
        )
        for mp in mps
    ]
    w.simple_table(
        ["编号", "姓名", "阵营", "领域", "模型", "倾向", "记忆"],
        rows,
        caption=f"全局议员池共 {len(mps)} 位　|　编号创建后永不改变",
    )
    return mps


def pick_mp(app, title: str = "选择议员") -> MP | None:
    mps = app.storage.list_mps()
    if not mps:
        w.warn("还没有议员，请先创建或补回预置议员")
        return None
    options = [
        (mp.mp_id, f"{mp.code or '-'}　{mp.name}　[{mp.faction}]　{mp.llm.get('backend', '默认')}")
        for mp in mps
    ]
    choice = w.choose(title, options)
    if choice == "__back__":
        return None
    return app.storage.get_mp(choice)


def show_detail(app) -> None:
    mp = pick_mp(app)
    if not mp:
        return
    from rich import box
    from rich.markdown import Markdown
    from rich.panel import Panel

    w.console.print(
        Panel(
            Markdown(mp.detail_markdown()),
            title=f"[hoc.label]{mp.name} · {mp.code or '未编号'}[/hoc.label]",
            border_style="cyan",
            box=box.ROUNDED,
            padding=(1, 2),
        )
    )
    w.pause()


# ---------------------------------------------------------------- 编辑
def _edit_fields(app, mp: MP) -> MP:
    while True:
        w.console.print(f"[hoc.label]正在编辑：{mp.name}（{mp.code or '未编号'}）[/hoc.label]")
        options = [
            (key, f"{label}：[white]{_preview(mp, key)}[/white]")
            for key, label in FIELD_MENU
        ]
        options.append(("save", "[hoc.ok]保存并返回[/hoc.ok]"))
        choice = w.choose("编辑字段", options)

        if choice in ("__back__", "save"):
            app.storage.save_mp(mp)
            if choice == "save":
                w.ok(f"已保存议员「{mp.name}」（{mp.code}）")
            return mp
        if choice == "name":
            mp.name = w.ask("姓名", mp.name)
        elif choice == "role":
            mp.role = w.ask("身份 / 职务", mp.role, allow_empty=True)
        elif choice == "faction":
            mp.faction = w.ask("阵营", mp.faction, allow_empty=True)
        elif choice == "domains":
            raw = w.ask("专业领域（顿号/逗号分隔）", "、".join(mp.domains), allow_empty=True)
            mp.domains = [
                x.strip()
                for x in raw.replace("，", "、").replace(",", "、").split("、")
                if x.strip()
            ]
        elif choice == "persona":
            w.console.print(f"[hoc.hint]当前人格：{mp.persona[:120]}…[/hoc.hint]")
            mp.persona = w.ask_multiline("人格描述（整段重写）") or mp.persona
        elif choice == "style":
            mp.speaking_style = w.ask("发言风格", mp.speaking_style, allow_empty=True)
        elif choice == "beliefs":
            w.console.print("[hoc.hint]当前信条：[/hoc.hint]" + "；".join(mp.beliefs))
            raw = w.ask_multiline("核心信条（整段重写）")
            if raw:
                mp.beliefs = [line.strip("- ·") for line in raw.splitlines() if line.strip()]
        elif choice == "red_lines":
            w.console.print("[hoc.hint]当前红线：[/hoc.hint]" + "；".join(mp.red_lines))
            raw = w.ask_multiline("红线（整段重写）")
            if raw:
                mp.red_lines = [line.strip("- ·") for line in raw.splitlines() if line.strip()]
        elif choice == "bias":
            mp.vote_bias = w.ask_float("表决倾向（0 反对 ~ 1 赞成）", mp.vote_bias)
        elif choice == "model":
            _bind_model(app, mp)
        app.storage.save_mp(mp)


def _preview(mp: MP, key: str) -> str:
    if key == "name":
        return mp.name
    if key == "role":
        return mp.role or "-"
    if key == "faction":
        return mp.faction
    if key == "domains":
        return "、".join(mp.domains) or "-"
    if key == "persona":
        return (mp.persona[:30] + "…") if mp.persona else "-"
    if key == "style":
        return (mp.speaking_style[:30] + "…") if mp.speaking_style else "-"
    if key == "beliefs":
        return f"{len(mp.beliefs)} 条"
    if key == "red_lines":
        return f"{len(mp.red_lines)} 条"
    if key == "bias":
        return f"{mp.vote_bias:.2f}"
    if key == "model":
        return f"{mp.llm.get('backend', '默认')} / {mp.llm.get('model', '默认')}"
    return ""


def _bind_model(app, mp: MP) -> None:
    backends = cfgmod.available_backends(app.cfg)
    options = [(name, _backend_label(app, name)) for name in backends]
    choice = w.choose("选择后端", options)
    if choice == "__back__":
        return
    backend = cfgmod.get_backend(app.cfg, choice)
    default_model = mp.llm.get("model") or backend.get("model", "")
    model = w.ask("模型名", default_model)
    temp = w.ask_float("温度 temperature", float(mp.llm.get("temperature", 0.85)), 0.0, 2.0)
    max_tokens = w.ask_int(
        "单次最大 tokens", int(mp.llm.get("max_tokens", 900)), 100, 8000
    )
    mp.llm = {
        "backend": choice,
        "model": model,
        "temperature": temp,
        "max_tokens": max_tokens,
    }
    w.ok(f"「{mp.name}」已绑定 {choice} / {model}")


def _backend_label(app, name: str) -> str:
    backend = app.cfg["backends"].get(name, {})
    key = cfgmod.resolve_api_key(backend)
    state = "已配置密钥" if key or backend.get("type") == "ollama" else "缺少密钥"
    return (
        f"{name}　{backend.get('label', '')}　"
        f"[hoc.hint]{backend.get('model', '')}（{state}）[/hoc.hint]"
    )


# ---------------------------------------------------------------- 新建
def create_mp_smart(app) -> None:
    """new_mp：用一段描述让大模型设计完整议员，再人工确认入库。"""
    from rich import box
    from rich.markdown import Markdown
    from rich.panel import Panel

    from ..mp_factory import generate_mp

    w.section("智能生成议员", "说清楚这个人是谁、怎么想事、怕什么，模型会补齐可运行的设定")
    description = w.ask_multiline(
        "描述这个议员（背景 / 职业 / 性格 / 立场，越具体越好）",
        "可多行，单独一行 . 结束",
    )
    if not description:
        w.warn("描述为空，已取消")
        return
    extra = w.ask_multiline("额外要求（可选；没有就直接输入 .）")
    backends = cfgmod.available_backends(app.cfg)
    picked = w.choose(
        "用哪个后端生成",
        [(name, _backend_label(app, name)) for name in backends],
    )
    if picked == "__back__":
        return

    with w.console.status("模型正在设计人格、信条与红线…"):
        try:
            mp, raw = generate_mp(app.client, description, app.cfg, extra, picked)
        except Exception as exc:
            w.error(f"生成失败：{exc}")
            return

    mp.code = app.storage.next_mp_code()
    w.console.print(
        Panel(
            Markdown(mp.detail_markdown()),
            title=f"[hoc.label]候选议员 · {mp.name} · {mp.code}[/hoc.label]",
            border_style="cyan",
            box=box.ROUNDED,
            padding=(1, 2),
        )
    )
    if raw.startswith("（模型调用失败") or not raw.strip().startswith("{"):
        w.warn("模型输出不是标准 JSON，已使用本地骨架，建议手动完善")

    action = w.choose(
        "如何处理",
        [
            ("save", "入库并继续微调"),
            ("quick", "入库即可（不改）"),
            ("retry", "重新生成"),
            ("discard", "丢弃"),
        ],
        allow_back=False,
    )
    if action == "retry":
        create_mp_smart(app)
        return
    if action == "discard":
        w.info("已丢弃")
        return
    app.storage.save_mp(mp)
    w.ok(f"已创建议员「{mp.name}」，编号 {mp.code}")
    if action == "save":
        _edit_fields(app, mp)
    _add_to_rosters(app, mp)


def create_mp(app) -> None:
    options = [("blank", "空白议员（逐项填写）")]
    options += [
        (mp.mp_id, f"以「{mp.name}」为模板（{mp.faction}）") for mp in preset_mps()
    ]
    choice = w.choose("新建议员", options)
    if choice == "__back__":
        return
    if choice == "blank":
        mp = MP(
            mp_id=new_id(),
            name="新议员",
            role="",
            faction="独立",
            domains=[],
            persona="",
            speaking_style="",
            beliefs=[],
            red_lines=[],
            llm={"backend": app.cfg.get("default_backend")},
            vote_bias=0.5,
        )
    else:
        template = next(m for m in preset_mps() if m.mp_id == choice)
        mp = MP.from_dict(template.to_dict())
        mp.mp_id = new_id()
        mp.name = w.ask("姓名", f"{template.name}·副本")
        mp.history = []
    mp.code = app.storage.next_mp_code()
    app.storage.save_mp(mp)
    w.ok(f"已创建「{mp.name}」，编号 {mp.code}，继续完善设定：")
    _edit_fields(app, mp)
    _add_to_rosters(app, mp)


def _add_to_rosters(app, mp: MP) -> None:
    councils = app.storage.list_councils()
    if not councils:
        if w.confirm("还没有阵容，是否新建「我的议会」并加入他？", default=True):
            app.storage.save_council("我的议会", [mp.mp_id], "新建阵容")
            w.ok("已创建阵容「我的议会」")
        return
    if not w.confirm("把他加入阵容？", default=True):
        return
    picked = w.choose(
        "加入哪个阵容（可重复操作加入多个）",
        [(c["name"], f"{c['name']}（{c['count']} 人）") for c in councils],
    )
    if picked == "__back__":
        return
    council = app.storage.get_council(picked)
    ids = list(dict.fromkeys(council["mp_ids"] + [mp.mp_id]))
    app.storage.save_council(picked, ids)
    w.ok(f"已加入阵容「{picked}」（{len(ids)} 人）")


def delete_mp(app) -> None:
    mp = pick_mp(app, "删除议员")
    if not mp:
        return
    if not w.confirm(
        f"确认删除「{mp.name}」（{mp.code}）？私有知识库、跨会议记忆与所有阵容引用会一并清理",
        default=False,
    ):
        w.info("已取消")
        return
    app.storage.delete_mp(mp.mp_id)
    app.memory.delete_all(mp.mp_id)
    w.ok(f"已删除「{mp.name}」，编号 {mp.code} 就此作废，不会复用")


def restore_presets(app) -> None:
    existing = {mp.name for mp in app.storage.list_mps()}
    added = []
    for mp in preset_mps():
        if mp.name in existing:
            continue
        mp.code = app.storage.next_mp_code()
        app.storage.save_mp(mp)
        added.append(mp)
    council = app.storage.get_council("默认议会")
    if not council:
        ids = [mp.mp_id for mp in app.storage.list_mps() if mp.name in
               {"陈慎言", "林启", "周明远"}]
        app.storage.save_council("默认议会", ids, "预置三人组")
    elif added:
        ids = list(dict.fromkeys(council["mp_ids"] + [mp.mp_id for mp in added]))
        app.storage.save_council("默认议会", ids)
    if added:
        w.ok(f"已补回 {len(added)} 位预置议员：" + "、".join(m.name for m in added))
    else:
        w.info("预置议员都在，无需补回")


# ---------------------------------------------------------------- 阵容
def council_menu(app) -> None:
    while True:
        councils = app.storage.list_councils()
        pool = {mp.mp_id: mp for mp in app.storage.list_mps()}
        rows = []
        for council in councils:
            names = [
                f"{pool[i].code} {pool[i].name}" for i in council["mp_ids"] if i in pool
            ]
            rows.append(
                (
                    council["name"],
                    council["count"],
                    "、".join(names) or "（空阵容）",
                    council["note"],
                    council["updated_at"][:16],
                )
            )
        w.section(
            "议会阵容",
            "阵容 = 一组议员的引用；成员可自由增删，同一议员可同时在多个阵容里",
        )
        w.simple_table(["阵容", "人数", "成员", "备注", "更新"], rows)

        choice = w.choose(
            "阵容操作",
            [
                ("create", "新建阵容（从议员池勾选成员）"),
                ("edit", "编辑阵容（增删成员 / 改名 / 备注）"),
                ("clone", "复制阵容"),
                ("delete", "删除阵容"),
                ("presets", "补回缺失的预置三人组"),
            ],
        )
        if choice == "__back__":
            return
        if choice == "create":
            _create_council(app)
        elif choice == "edit":
            name = _pick_council(app)
            if name:
                _edit_council(app, name)
        elif choice == "clone":
            name = _pick_council(app)
            if not name:
                continue
            new_name = w.ask("新阵容名称", f"{name}·副本")
            if not new_name or new_name == name:
                continue
            council = app.storage.get_council(name)
            app.storage.save_council(new_name, council["mp_ids"], council["note"])
            w.ok(f"已复制为「{new_name}」")
        elif choice == "delete":
            name = _pick_council(app)
            if name and w.confirm(f"删除阵容「{name}」？议员本身不受影响", default=False):
                app.storage.delete_council(name)
                w.ok("已删除")
        elif choice == "presets":
            restore_presets(app)


def _create_council(app) -> None:
    name = w.ask("新阵容名称", "我的议会")
    if not name:
        return
    if app.storage.get_council(name):
        w.warn("同名阵容已存在")
        return
    ids = _select_members(app, [])
    note = w.ask("备注", "", allow_empty=True)
    app.storage.save_council(name, ids, note)
    w.ok(f"已创建阵容「{name}」，{len(ids)} 人")
    if not ids:
        w.info("空阵容不能开会，记得稍后编辑成员")


def _select_members(app, current_ids: list[str]) -> list[str]:
    """多选议员：输入编号，逗号分隔；直接回车 = 全选。"""
    pool = app.storage.list_mps()
    if not pool:
        w.warn("议员池是空的")
        return current_ids
    w.simple_table(
        ["#", "编号", "姓名", "阵营", "已在该阵容"],
        [
            (
                idx,
                mp.code,
                mp.name,
                mp.faction,
                "✓" if mp.mp_id in current_ids else "",
            )
            for idx, mp in enumerate(pool, 1)
        ],
        title="选择议员（输入编号，逗号分隔；回车 = 全选）",
    )
    raw = w.ask("编号", "", allow_empty=True)
    if not raw.strip():
        return [mp.mp_id for mp in pool]
    picked = []
    for piece in raw.replace("，", ",").replace("、", ",").split(","):
        piece = piece.strip()
        if piece.isdigit() and 1 <= int(piece) <= len(pool):
            picked.append(pool[int(piece) - 1].mp_id)
    return list(dict.fromkeys(picked))


def _edit_council(app, name: str) -> None:
    while True:
        council = app.storage.get_council(name)
        if not council:
            w.warn("阵容不存在")
            return
        pool = {mp.mp_id: mp for mp in app.storage.list_mps()}
        rows = [
            (idx, pool[i].code, pool[i].name, pool[i].faction, "、".join(pool[i].domains[:2]))
            for idx, i in enumerate(council["mp_ids"], 1)
            if i in pool
        ]
        w.section(f"编辑阵容 · {name}", council["note"] or "无备注")
        w.simple_table(["#", "编号", "姓名", "阵营", "领域"], rows)
        choice = w.choose(
            "操作",
            [
                ("add", "添加议员（从议员池多选）"),
                ("remove", "移出议员"),
                ("rename", "改名"),
                ("note", "修改备注"),
                ("clear", "清空成员"),
                ("done", "完成"),
            ],
            allow_back=False,
        )
        if choice in ("__back__", "done"):
            return
        if choice == "add":
            pool_mps = app.storage.list_mps()
            if not pool_mps:
                w.warn("议员池是空的")
                continue
            w.simple_table(
                ["#", "编号", "姓名", "阵营"],
                [(i, mp.code, mp.name, mp.faction) for i, mp in enumerate(pool_mps, 1)],
                title="可添加的议员（已加入的重复选择会自动去重）",
            )
            raw = w.ask("要添加的编号（逗号分隔）", "", allow_empty=True)
            add_ids = []
            for piece in raw.replace("，", ",").replace("、", ",").split(","):
                piece = piece.strip()
                if piece.isdigit() and 1 <= int(piece) <= len(pool_mps):
                    add_ids.append(pool_mps[int(piece) - 1].mp_id)
            ids = list(dict.fromkeys(council["mp_ids"] + add_ids))
            app.storage.save_council(name, ids)
            w.ok(f"已添加 {len(ids) - council['count']} 人，现在 {len(ids)} 人")
        elif choice == "remove":
            if not council["mp_ids"]:
                w.info("阵容是空的")
                continue
            raw = w.ask("要移出的序号（逗号分隔，输入 0 取消）", "0")
            remove_idx = {
                int(p) for p in raw.replace("，", ",").split(",")
                if p.strip().isdigit() and 1 <= int(p) <= len(council["mp_ids"])
            }
            ids = [
                mp_id for idx, mp_id in enumerate(council["mp_ids"], 1)
                if idx not in remove_idx
            ]
            app.storage.save_council(name, ids)
            w.ok(f"已移出 {len(council['mp_ids']) - len(ids)} 人，现在 {len(ids)} 人")
        elif choice == "rename":
            new_name = w.ask("新名称", name)
            if new_name and app.storage.rename_council(name, new_name):
                w.ok(f"已改名为「{new_name}」")
                name = new_name
            else:
                w.warn("改名失败：名称为空或已存在")
        elif choice == "note":
            note = w.ask("备注", council["note"], allow_empty=True)
            app.storage.save_council(name, council["mp_ids"], note)
            w.ok("备注已更新")
        elif choice == "clear":
            if w.confirm("清空该阵容的全部成员？", default=False):
                app.storage.save_council(name, [])
                w.ok("已清空")


def _pick_council(app) -> str | None:
    councils = app.storage.list_councils()
    if not councils:
        w.warn("还没有阵容")
        return None
    choice = w.choose(
        "选择阵容",
        [
            (c["name"], f"{c['name']}（{c['count']} 人）{c['note']}")
            for c in councils
        ],
    )
    return None if choice == "__back__" else choice


# ---------------------------------------------------------------- 入口
def mp_menu(app) -> None:
    while True:
        w.section(
            "议员与阵容",
            "议员存在全局池子里，编号永久；阵容只是引用，可自由编组",
        )
        w.simple_table(
            ["#", "编号", "姓名", "阵营", "模型", "记忆"],
            [
                (
                    idx,
                    mp.code,
                    mp.name,
                    mp.faction,
                    f"{mp.llm.get('backend', '默认')}/{mp.llm.get('model', '默认')}",
                    len(app.memory.load(mp.mp_id)["entries"]),
                )
                for idx, mp in enumerate(app.storage.list_mps(), 1)
            ],
            caption=f"议员池 {len(app.storage.list_mps())} 人　|　"
            f"阵容 {len(app.storage.list_councils())} 个",
        )
        choice = w.choose(
            "议会操作",
            [
                ("list", "查看完整名册"),
                ("detail", "查看议员详情"),
                ("smart", "智能生成议员（new_mp）"),
                ("create", "新建议员（模板 / 空白）"),
                ("edit", "编辑议员"),
                ("delete", "删除议员"),
                ("council", "阵容管理（新建 / 编辑成员 / 复制）"),
                ("presets", "补回预置议员"),
            ],
        )
        if choice == "__back__":
            return
        if choice == "list":
            show_mps(app)
        elif choice == "detail":
            show_detail(app)
        elif choice == "smart":
            create_mp_smart(app)
        elif choice == "create":
            create_mp(app)
        elif choice == "edit":
            mp = pick_mp(app, "选择要编辑的议员")
            if mp:
                _edit_fields(app, mp)
        elif choice == "delete":
            delete_mp(app)
        elif choice == "council":
            council_menu(app)
        elif choice == "presets":
            restore_presets(app)
