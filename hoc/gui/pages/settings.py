"""设置页：主题、路径、模型状态与界面偏好。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ... import backup as backup_mod
from ... import config as cfgmod
from ...rules import RULES
from .. import theme
from ..widgets import NeonButton, TechFrame, mono_font
from .common import Card, PageHeader, ScrollPage, pill


class SettingsPage(ScrollPage):
    def __init__(self, host, ctx, parent=None):
        super().__init__(parent)
        self.host = host
        self.ctx = ctx
        self._pending_db: Path | None = None
        self.body.addWidget(
            PageHeader(
                "SYSTEM / PREFERENCES",
                "系统设置",
                "外观、模型与路径。终端版的 rich 主题不会被这里的设置影响。",
                [("保存设置", self.save, True)],
            )
        )
        theme_card = Card("外观", "APPEARANCE")
        row = QHBoxLayout()
        row.addWidget(QLabel("强调色"))
        self.accent = QComboBox()
        for key, label in (
            ("emerald", "翡翠绿 / EMERALD"),
            ("acid", "酸性绿 / ACID"),
            ("cyan", "冷青 / CYAN"),
            ("amber", "琥珀 / AMBER"),
        ):
            self.accent.addItem(label, key)
        self.accent.currentIndexChanged.connect(lambda _: self.host.apply_accent(self.accent.currentData()))
        saved = self.accent.findData(self.host.accent)
        if saved >= 0:
            self.accent.blockSignals(True)
            self.accent.setCurrentIndex(saved)
            self.accent.blockSignals(False)
        row.addWidget(self.accent, 1)
        theme_card.body.addLayout(row)
        self.auto_docx = QCheckBox("Agent 产出同时生成 DOCX")
        self.auto_docx.setChecked(bool(self.ctx.cfg.get("skills", {}).get("auto_docx", True)))
        theme_card.body.addWidget(self.auto_docx)
        self.inject_kb = QCheckBox("Agent 任务自动检索知识库")
        self.inject_kb.setChecked(bool(self.ctx.cfg.get("skills", {}).get("inject_kb", True)))
        theme_card.body.addWidget(self.inject_kb)
        self.body.addWidget(theme_card)

        model_card = Card("模型与议事", "MODEL & FLOOR")
        model_form = QFormLayout()
        self.backend = QComboBox()
        for key, value in self.ctx.cfg.get("backends", {}).items():
            self.backend.addItem(value.get("label", key), key)
        idx = self.backend.findData(self.ctx.cfg.get("default_backend"))
        if idx >= 0:
            self.backend.setCurrentIndex(idx)
        self.default_rule = QComboBox()
        for key, rule in RULES.items():
            self.default_rule.addItem(rule.name, key)
        idx = self.default_rule.findData(self.ctx.cfg.get("council", {}).get("default_rule", "simple"))
        if idx >= 0:
            self.default_rule.setCurrentIndex(idx)
        self.default_rounds = QSpinBox()
        self.default_rounds.setRange(1, 8)
        self.default_rounds.setValue(int(self.ctx.cfg.get("council", {}).get("rounds", 2)))
        model_form.addRow("默认后端", self.backend)
        model_form.addRow("默认议事规则", self.default_rule)
        model_form.addRow("默认辩论轮数", self.default_rounds)
        model_card.body.addLayout(model_form)
        test_btn = NeonButton("测试默认后端连通性", primary=False)
        test_btn.clicked.connect(self._test_backend)
        model_card.body.addWidget(test_btn)
        self.body.addWidget(model_card)

        memory_card = Card("记忆与检索", "MEMORY")
        mem_form = QFormLayout()
        mem = self.ctx.cfg.get("memory", {}) or {}
        self.memory_enabled = QCheckBox("启用跨会议记忆")
        self.memory_enabled.setChecked(bool(mem.get("enabled", True)))
        self.memory_inject = QSpinBox()
        self.memory_inject.setRange(0, 10)
        self.memory_inject.setValue(int(mem.get("inject_entries", 3)))
        self.memory_max = QSpinBox()
        self.memory_max.setRange(5, 500)
        self.memory_max.setValue(int(mem.get("max_entries", 60)))
        mem_form.addRow("跨会议记忆", self.memory_enabled)
        mem_form.addRow("每次注入条数", self.memory_inject)
        mem_form.addRow("每位议员上限", self.memory_max)
        memory_card.body.addLayout(mem_form)
        self.body.addWidget(memory_card)

        crawler_card = Card("调研与抓取", "RESEARCH")
        crawler = self.ctx.cfg.get("crawler", {}) or {}
        crawler_form = QFormLayout()
        self.crawl_pages = QSpinBox()
        self.crawl_pages.setRange(1, 30)
        self.crawl_pages.setValue(int(crawler.get("max_pages", 8)))
        self.crawl_delay = QDoubleSpinBox()
        self.crawl_delay.setRange(0.0, 10.0)
        self.crawl_delay.setSingleStep(0.1)
        self.crawl_delay.setValue(float(crawler.get("delay", 1.2)))
        self.crawl_same = QCheckBox("只抓同一域名")
        self.crawl_same.setChecked(bool(crawler.get("same_domain_only", True)))
        self.crawl_robots = QCheckBox("遵守 robots.txt")
        self.crawl_robots.setChecked(bool(crawler.get("respect_robots", True)))
        crawler_form.addRow("单次最多页数", self.crawl_pages)
        crawler_form.addRow("每页间隔（秒）", self.crawl_delay)
        crawler_form.addRow("域名范围", self.crawl_same)
        crawler_form.addRow("抓取礼仪", self.crawl_robots)
        crawler_card.body.addLayout(crawler_form)
        self.body.addWidget(crawler_card)

        runtime = Card("运行时", "RUNTIME")
        self.info = QLabel()
        self.info.setObjectName("Muted")
        self.info.setWordWrap(True)
        self.info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        runtime.body.addWidget(self.info)
        row2 = QHBoxLayout()
        for text, path in (
            ("打开项目目录", cfgmod.BASE_DIR),
            ("打开数据库目录", self.ctx.storage.path.parent),
            ("打开产出目录", cfgmod.output_dir(self.ctx.cfg)),
            ("打开人格目录", cfgmod.persona_dir()),
            ("打开存档目录", cfgmod.ARCHIVE_DIR),
        ):
            btn = NeonButton(text)
            btn.clicked.connect(lambda _=False, p=path: QDesktopServices.openUrl(QUrl.fromLocalFile(str(p))))
            row2.addWidget(btn)
        runtime.body.addLayout(row2)
        self.body.addWidget(runtime)

        data_card = Card("数据库与存档", "DATA & ARCHIVE")
        self.db_path = QLabel()
        self.db_path.setObjectName("Muted")
        self.db_path.setWordWrap(True)
        data_card.body.addWidget(self.db_path)
        db_row = QHBoxLayout()
        pick_btn = NeonButton("选择数据库…", primary=False)
        pick_btn.clicked.connect(self._pick_database)
        switch_btn = NeonButton("切换", primary=True)
        switch_btn.clicked.connect(self._switch_database)
        new_btn = NeonButton("新建空库…", primary=False)
        new_btn.clicked.connect(self._new_database)
        db_row.addWidget(pick_btn)
        db_row.addWidget(switch_btn)
        db_row.addWidget(new_btn)
        db_row.addStretch(1)
        data_card.body.addLayout(db_row)
        backup_row = QHBoxLayout()
        backup_btn = NeonButton("数据库备份到桌面", primary=False)
        backup_btn.clicked.connect(self._backup_db)
        archive_btn = NeonButton("打包全部存档", primary=True)
        archive_btn.clicked.connect(self._archive_all)
        archives_btn = NeonButton("存档目录", primary=False)
        archives_btn.clicked.connect(self._open_archives)
        backup_row.addWidget(backup_btn)
        backup_row.addWidget(archive_btn)
        backup_row.addWidget(archives_btn)
        backup_row.addStretch(1)
        data_card.body.addLayout(backup_row)
        self.archive_info = QLabel("存档会包含数据库、秘书处文书、产出、记忆、人格文件和导出纪要。")
        self.archive_info.setObjectName("Faint")
        self.archive_info.setWordWrap(True)
        data_card.body.addWidget(self.archive_info)
        danger_row = QHBoxLayout()
        reset_btn = NeonButton("恢复出厂设置", primary=False)
        reset_btn.setObjectName("DangerButton")
        reset_btn.clicked.connect(self._factory_reset)
        setup_btn = NeonButton("重新运行 API 引导", primary=False)
        setup_btn.clicked.connect(self._wizard)
        danger_row.addWidget(reset_btn)
        danger_row.addWidget(setup_btn)
        danger_row.addStretch(1)
        data_card.body.addLayout(danger_row)
        self.body.addWidget(data_card)

        about = Card("关于", "ABOUT")
        text = QLabel(
            "HOUSE OF COMMON  /  下议院\n"
            "本地多 Agent 议会模拟 · PySide6 GUI Workbench\n\n"
            "终端入口：run.bat / python main.py\n"
            "GUI 入口：python main_gui.py\n\n"
            "视觉：墨绿黑、霓虹青绿、IDE 三栏工作台；没有云端同步，没有遥测上报。"
        )
        text.setObjectName("Muted")
        text.setWordWrap(True)
        about.body.addWidget(text)
        self.body.addWidget(about)
        self.body.addStretch(1)
        self.refresh()

    def refresh(self):
        s = self.ctx.stats()
        db = self._pending_db or self.ctx.storage.path
        state = "（待切换）" if self._pending_db else "（当前）"
        self.db_path.setText(f"数据库 {state}：{db}")
        self.info.setText(
            f"后端：{self.ctx.backend_label()}\n"
            f"密钥：{'READY' if self.ctx.key_ok() else 'MISSING'}\n"
            f"数据库：{self.ctx.storage.path}\n"
            f"项目：{cfgmod.BASE_DIR}\n\n"
            f"议员 {s['mps']} · 阵容 {s['councils']} · 知识 {s['docs']} 篇 / {s['chunks']} 块 · "
            f"会议 {s['meetings']} · 记忆 {s['memory']} 条 · 产出 {s['outputs']} 个"
        )

    def save(self):
        skills = self.ctx.cfg.setdefault("skills", {})
        skills["auto_docx"] = self.auto_docx.isChecked()
        skills["inject_kb"] = self.inject_kb.isChecked()
        ui_cfg = self.ctx.cfg.setdefault("ui", {})
        ui_cfg["accent"] = self.host.accent
        self.ctx.cfg["default_backend"] = self.backend.currentData()
        council = self.ctx.cfg.setdefault("council", {})
        council["default_rule"] = self.default_rule.currentData()
        council["rounds"] = self.default_rounds.value()
        memory = self.ctx.cfg.setdefault("memory", {})
        memory["enabled"] = self.memory_enabled.isChecked()
        memory["inject_entries"] = self.memory_inject.value()
        memory["max_entries"] = self.memory_max.value()
        crawler = self.ctx.cfg.setdefault("crawler", {})
        crawler["max_pages"] = self.crawl_pages.value()
        crawler["delay"] = self.crawl_delay.value()
        crawler["same_domain_only"] = self.crawl_same.isChecked()
        crawler["respect_robots"] = self.crawl_robots.isChecked()
        cfgmod.save_config(self.ctx.cfg)
        self.refresh()
        self.host.toast("设置已保存")
        self.host.log("设置已写入 data/config.json", "OK")

    def _test_backend(self):
        try:
            message = self.ctx.client.test(self.backend.currentData())
        except Exception as exc:
            QMessageBox.warning(self, "后端不可用", str(exc))
            return
        self.host.toast("后端连通：" + (message or "已响应")[:80])

    # ------------------------------------------------------------ 数据库 / 存档
    def _workers_running(self) -> bool:
        for page in getattr(self.host, "pages", {}).values():
            worker = getattr(page, "worker", None)
            try:
                if worker and worker.isRunning():
                    return True
            except RuntimeError:
                continue
        return False

    def _pick_database(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择数据库", str(self.ctx.storage.path.parent), "SQLite 数据库 (*.db *.sqlite *.sqlite3);;所有文件 (*)"
        )
        if not path:
            return
        self._pending_db = Path(path)
        self.refresh()

    def _new_database(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "新建空数据库", str(self.ctx.storage.path.parent / "house_new.db"), "SQLite 数据库 (*.db)"
        )
        if not path:
            return
        target = Path(path)
        if target.exists():
            QMessageBox.warning(self, "文件已存在", "新建空库不能覆盖已有文件，请换一个名字。")
            return
        self._pending_db = target
        self.refresh()

    def _switch_to(self, target: Path) -> None:
        if self._workers_running():
            QMessageBox.warning(self, "有任务在运行", "请先等待会议 / 调研 / Agent 任务结束，再切换数据库。")
            return
        if (
            QMessageBox.question(
                self,
                "切换数据库",
                f"切换到：\n{target}\n\n当前界面会立即改为读取这个库；原库不会被删除。",
            )
            != QMessageBox.Yes
        ):
            return
        try:
            self.ctx.storage.switch_database(target)
            self.ctx.cfg.setdefault("database", {})["path"] = str(target)
            cfgmod.save_config(self.ctx.cfg)
        except Exception as exc:
            QMessageBox.critical(self, "切换失败", f"无法打开这个数据库：\n{exc}")
            return
        self._pending_db = None
        self.host.refresh_all()
        self.refresh()
        self.host.toast(f"数据库已切换到 {target.name}")

    def _switch_database(self):
        self._switch_to(self._pending_db or Path(self.ctx.storage.path))

    def _backup_db(self):
        try:
            path = backup_mod.backup_database(self.ctx.storage.path)
        except Exception as exc:
            QMessageBox.critical(self, "备份失败", str(exc))
            return
        self.host.toast("数据库已备份到桌面")
        self.host.log(f"数据库备份：{path}", "OK")
        QMessageBox.information(self, "备份完成", f"数据库快照已保存到：\n{path}")

    def _archive_all(self):
        if self._workers_running():
            QMessageBox.warning(self, "有任务在运行", "请先等待任务结束，再打包存档。")
            return
        try:
            info = backup_mod.create_package(
                self.ctx.storage.path, note="手动打包全部存档", kind="manual", output_to_desktop=True
            )
        except Exception as exc:
            QMessageBox.critical(self, "打包失败", str(exc))
            return
        desk = info.get("desktop_path") or info.get("path")
        self.archive_info.setText(
            f"最近存档：{info['filename']} · {info['size'] / 1024:.1f} KB · "
            f"数据库 + {info['files']} 个文件（秘书处 {info['counts']['secretariat']}）"
        )
        self.host.toast("全部存档已打包")
        self.host.log(f"存档：{info['archive_id']} -> {desk}", "OK")
        QMessageBox.information(
            self,
            "存档完成",
            f"存档编号：{info['archive_id']}\n"
            f"文件：{info['filename']}\n"
            f"桌面副本：{desk}\n\n"
            "存档同时写入 data/archive/archives.db。",
        )

    def _open_archives(self):
        cfgmod.ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(cfgmod.ARCHIVE_DIR)))

    def _factory_reset(self):
        if self._workers_running():
            QMessageBox.warning(self, "有任务在运行", "请先等待任务结束，再恢复出厂设置。")
            return
        if (
            QMessageBox.warning(
                self,
                "恢复出厂设置",
                "这会清空议员、阵容、知识库、会议、私聊、档案、记忆、秘书处文书和产出文件。\n\n"
                "系统会先把当前数据库和全部文件打包存档到桌面，然后再清空。\n\n"
                "确定继续吗？",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            != QMessageBox.Yes
        ):
            return
        text, ok = QInputDialog.getText(
            self, "最后确认", "请输入 RESET（全大写）以确认恢复出厂设置："
        )
        if not ok or text.strip() != "RESET":
            return
        try:
            info = backup_mod.factory_reset(self.ctx.storage)
        except Exception as exc:
            QMessageBox.critical(self, "恢复失败", f"已中止，没有清空数据：\n{exc}")
            return
        self.host.refresh_all()
        self.refresh()
        self.host.toast("已恢复出厂设置，清空前存档已放到桌面")
        QMessageBox.information(
            self,
            "已恢复出厂设置",
            f"存档编号：{info.get('archive_id')}\n"
            f"清空前存档：\n{info.get('desktop_path') or info.get('path')}\n\n"
            "数据库已恢复预置议员；API Key 与配置文件保留。",
        )

    def _wizard(self):
        from ..onboarding import SetupWizard

        dialog = SetupWizard(self.ctx, self)
        if dialog.exec():
            self.host.refresh_all()
            self.refresh()

