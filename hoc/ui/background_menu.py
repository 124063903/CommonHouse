"""背景设定：本体化管理的“实体 / 关系 / 铁律”，终端表单编辑，不暴露技术细节。"""

from __future__ import annotations

from rich import box
from rich.markdown import Markdown
from rich.panel import Panel

from ..background import ENTITY_TYPES, Background
from . import widgets as w

MODE_LABEL = {"both": "通用", "life": "生活模式", "story": "故事模式"}


def _pick_bg(app) -> Background | None:
    items = app.storage.list_backgrounds()
    if not items:
        w.warn("还没有背景设定，先新建一套")
        return None
    choice = w.choose(
        "选择背景",
        [
            (item["bg_id"], f"{item['name']}　{MODE_LABEL.get(item['mode'], item['mode'])}　{item['stats']}")
            for item in items
        ],
    )
    return None if choice == "__back__" else app.storage.get_background(choice)


def _parse_attrs(raw: str) -> dict[str, str]:
    attrs: dict[str, str] = {}
    for piece in raw.replace("；", ";").replace("，", ";").split(";"):
        piece = piece.strip()
        if not piece:
            continue
        if "=" in piece:
            key, value = piece.split("=", 1)
            if key.strip():
                attrs[key.strip()] = value.strip()
        elif "：" in piece:
            key, value = piece.split("：", 1)
            if key.strip():
                attrs[key.strip()] = value.strip()
    return attrs


def _attrs_text(entity: dict) -> str:
    return "；".join(f"{a.get('k')}={a.get('v')}" for a in entity.get("attrs", []) if a.get("k"))


def _entity_table(bg: Background) -> list[dict]:
    w.simple_table(
        ["#", "名称", "类型", "属性", "备注"],
        [
            (idx, e.get("name"), e.get("type"), _attrs_text(e) or "-", e.get("note") or "-")
            for idx, e in enumerate(bg.entities, 1)
        ],
        caption=bg.stats(),
    )
    return bg.entities


def entities_menu(app, bg: Background) -> None:
    while True:
        w.section(f"背景实体 · {bg.name}", "人物 / 组织 / 地点 / 物品 / 制度……先有实体，再连关系")
        _entity_table(bg)
        choice = w.choose(
            "实体操作",
            [
                ("add", "新增实体"),
                ("edit", "修改实体"),
                ("delete", "删除实体"),
            ],
        )
        if choice == "__back__":
            return
        if choice == "add":
            name = w.ask("实体名称（如：业委会、张主任、加装电梯专项基金）")
            etype = w.choose("实体类型", [(t, t) for t in ENTITY_TYPES])
            if etype == "__back__":
                continue
            raw = w.ask("属性（键=值，分号分隔，如：人数=7；职责=审批）", "", allow_empty=True)
            note = w.ask("备注（可留空）", "", allow_empty=True)
            bg.add_entity(name, etype, _parse_attrs(raw), note)
            app.storage.save_background(bg)
            w.ok(f"已添加实体「{name}」")
        elif choice == "edit":
            if not bg.entities:
                w.info("还没有实体")
                continue
            raw = w.ask("要修改的编号（0 取消）", "0")
            if not raw.isdigit() or not (1 <= int(raw) <= len(bg.entities)):
                continue
            entity = bg.entities[int(raw) - 1]
            field = w.choose(
                "改哪一项",
                [
                    ("name", f"名称：{entity.get('name')}"),
                    ("type", f"类型：{entity.get('type')}"),
                    ("attrs", f"属性：{_attrs_text(entity) or '空'}"),
                    ("note", f"备注：{entity.get('note') or '空'}"),
                ],
            )
            if field == "__back__":
                continue
            if field == "name":
                entity["name"] = w.ask("新名称", entity.get("name", ""))
            elif field == "type":
                etype = w.choose("新类型", [(t, t) for t in ENTITY_TYPES])
                if etype != "__back__":
                    entity["type"] = etype
            elif field == "attrs":
                raw_attrs = w.ask(
                    "新属性（键=值，分号分隔；留空则清空）",
                    _attrs_text(entity),
                    allow_empty=True,
                )
                entity["attrs"] = [
                    {"k": k, "v": v} for k, v in _parse_attrs(raw_attrs).items()
                ]
            elif field == "note":
                entity["note"] = w.ask("新备注", entity.get("note", ""), allow_empty=True)
            app.storage.save_background(bg)
            w.ok("已更新")
        elif choice == "delete":
            if not bg.entities:
                continue
            raw = w.ask("要删除的编号（0 取消）", "0")
            if not raw.isdigit() or not (1 <= int(raw) <= len(bg.entities)):
                continue
            entity = bg.entities.pop(int(raw) - 1)
            app.storage.save_background(bg)
            w.ok(f"已删除实体「{entity.get('name')}」（相关关系请手动清理）")


def relations_menu(app, bg: Background) -> None:
    while True:
        w.section(f"背景关系 · {bg.name}", "格式：A —谓词→ B，例如“业委会 —委托→ 物业公司”")
        w.simple_table(
            ["#", "起点", "关系", "终点", "备注"],
            [
                (idx, r.get("src"), r.get("predicate"), r.get("dst"), r.get("note") or "-")
                for idx, r in enumerate(bg.relations, 1)
            ],
        )
        choice = w.choose(
            "关系操作",
            [("add", "新增关系"), ("delete", "删除关系")],
        )
        if choice == "__back__":
            return
        if choice == "add":
            names = bg.entity_names()
            if len(names) < 1:
                w.warn("先添加实体，才能连关系")
                continue
            src = w.ask("起点实体名称", names[0])
            predicate = w.ask("关系（如：负责 / 隶属于 / 反对 / 提供资金）")
            dst = w.ask("终点实体名称", names[-1])
            note = w.ask("备注（可留空）", "", allow_empty=True)
            bg.add_relation(src, predicate, dst, note)
            app.storage.save_background(bg)
            w.ok("已添加关系")
        elif choice == "delete":
            if not bg.relations:
                continue
            raw = w.ask("要删除的编号（0 取消）", "0")
            if raw.isdigit() and 1 <= int(raw) <= len(bg.relations):
                bg.relations.pop(int(raw) - 1)
                app.storage.save_background(bg)
                w.ok("已删除")


def axioms_menu(app, bg: Background) -> None:
    while True:
        w.section(
            f"背景铁律 · {bg.name}",
            "既定事实与硬约束：议员可以讨论后果，但不能否认或表决推翻",
        )
        w.simple_table(
            ["#", "内容"],
            [(idx, axiom) for idx, axiom in enumerate(bg.axioms, 1)],
        )
        choice = w.choose("铁律操作", [("add", "新增铁律"), ("delete", "删除铁律")])
        if choice == "__back__":
            return
        if choice == "add":
            text = w.ask_multiline("铁律内容（例如：小区专项维修资金余额只有 42 万元）")
            if text:
                bg.add_axiom(text.replace("\n", " "))
                app.storage.save_background(bg)
                w.ok("已添加")
        elif choice == "delete":
            if not bg.axioms:
                continue
            raw = w.ask("要删除的编号（0 取消）", "0")
            if raw.isdigit() and 1 <= int(raw) <= len(bg.axioms):
                bg.axioms.pop(int(raw) - 1)
                app.storage.save_background(bg)
                w.ok("已删除")


def edit_basic(app, bg: Background) -> None:
    bg.name = w.ask("背景名称", bg.name)
    mode = w.choose(
        "适用模式",
        [("both", "通用"), ("life", "生活模式"), ("story", "故事模式")],
    )
    if mode != "__back__":
        bg.mode = mode
    w.console.print(f"[hoc.hint]当前概述：{bg.summary[:120] or '（空）'}[/hoc.hint]")
    summary = w.ask_multiline("背景概述（整段重写；直接输入 . 保持不变）")
    if summary:
        bg.summary = summary
    app.storage.save_background(bg)
    w.ok("基础信息已保存")


def preview(app, bg: Background) -> None:
    w.console.print(
        Panel(
            Markdown(bg.detail_markdown()),
            title=f"[hoc.label]{bg.name} · 本体结构[/hoc.label]",
            border_style="cyan",
            box=box.ROUNDED,
            padding=(1, 2),
        )
    )
    w.console.print(
        Panel(
            bg.render_text(),
            title="[hoc.label]议员实际读到的背景[/hoc.label]",
            border_style="border",
            box=box.ROUNDED,
            padding=(1, 2),
        )
    )
    w.pause()


def edit_background(app, bg: Background) -> None:
    while True:
        bg = app.storage.get_background(bg.bg_id) or bg
        w.section(f"编辑背景 · {bg.name}", f"{MODE_LABEL.get(bg.mode, bg.mode)}　{bg.stats()}")
        choice = w.choose(
            "背景操作",
            [
                ("basic", "基础信息（名称 / 模式 / 概述）"),
                ("entities", "实体（人、组织、地点、物品、制度）"),
                ("relations", "关系（A —谓词→ B）"),
                ("axioms", "铁律（不可辩论的既定事实）"),
                ("preview", "预览：议员实际读到的内容"),
            ],
        )
        if choice == "__back__":
            return
        if choice == "basic":
            edit_basic(app, bg)
        elif choice == "entities":
            entities_menu(app, bg)
        elif choice == "relations":
            relations_menu(app, bg)
        elif choice == "axioms":
            axioms_menu(app, bg)
        elif choice == "preview":
            preview(app, bg)


def create_background(app) -> None:
    name = w.ask("背景名称（如：老小区加装电梯）", "新背景")
    mode = w.choose(
        "适用模式",
        [("both", "通用（生活/故事都能用）"), ("life", "生活模式"), ("story", "故事模式")],
    )
    if mode == "__back__":
        return
    summary = w.ask_multiline("背景概述（一段话讲清处境；可留空后补）")
    bg = Background(name=name, mode=mode, summary=summary)
    app.storage.save_background(bg)
    w.ok(f"已创建背景「{name}」（{bg.bg_id}）")
    edit_background(app, bg)


def delete_background(app) -> None:
    items = app.storage.list_backgrounds()
    if not items:
        return
    choice = w.choose(
        "删除背景",
        [(item["bg_id"], item["name"]) for item in items],
    )
    if choice == "__back__":
        return
    item = next((i for i in items if i["bg_id"] == choice), None)
    if item and w.confirm(f"删除背景「{item['name']}」？历史会议里的快照不受影响", default=False):
        app.storage.delete_background(choice)
        w.ok("已删除")


def duplicate_background(app) -> None:
    bg = _pick_bg(app)
    if not bg:
        return
    new_name = w.ask("副本名称", f"{bg.name}·副本")
    if not new_name:
        return
    bg.name = new_name
    bg.bg_id = Background().bg_id
    bg.created_at = Background().created_at
    bg.touch()
    app.storage.save_background(bg)
    w.ok(f"已复制为「{new_name}」")


def background_menu(app) -> None:
    while True:
        items = app.storage.list_backgrounds()
        w.section(
            "背景设定（本体）",
            "用实体、关系、铁律描述会议所处的世界；议员会自动读到展开后的设定",
        )
        w.simple_table(
            ["#", "名称", "适用", "规模", "更新"],
            [
                (
                    idx,
                    item["name"],
                    MODE_LABEL.get(item["mode"], item["mode"]),
                    item["stats"],
                    item["updated_at"][:16],
                )
                for idx, item in enumerate(items, 1)
            ],
            caption="开会时可选一套背景；历史会议保存的是当时的快照",
        )
        choice = w.choose(
            "背景操作",
            [
                ("create", "新建背景"),
                ("edit", "编辑背景（实体 / 关系 / 铁律）"),
                ("preview", "预览展开后的设定"),
                ("clone", "复制背景"),
                ("delete", "删除背景"),
            ],
        )
        if choice == "__back__":
            return
        if choice == "create":
            create_background(app)
        elif choice == "edit":
            bg = _pick_bg(app)
            if bg:
                edit_background(app, bg)
        elif choice == "preview":
            bg = _pick_bg(app)
            if bg:
                preview(app, bg)
        elif choice == "clone":
            duplicate_background(app)
        elif choice == "delete":
            delete_background(app)
