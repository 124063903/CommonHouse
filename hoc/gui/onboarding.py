"""首次启动向导：配置 DeepSeek API。

不引入 QWizard 的默认外观，直接用工作台的深色组件，保持和主窗口一致。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QVBoxLayout,
)

from .. import config as cfgmod
from . import theme
from .widgets import NeonButton, TechFrame


class SetupWizard(QDialog):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.setWindowTitle("House of Common · 初始化")
        self.setMinimumSize(680, 500)
        self.resize(760, 540)
        self.setStyleSheet(theme.build_qss() + f"QDialog {{ background: {theme.BG}; }}")
        root = QVBoxLayout(self)
        root.setContentsMargins(26, 24, 26, 20)
        root.setSpacing(14)

        kicker = QLabel("BOOTSTRAP / 第一次开庭之前")
        kicker.setObjectName("PanelKicker")
        root.addWidget(kicker)
        title = QLabel("连接 DeepSeek")
        title.setObjectName("H1")
        root.addWidget(title)
        intro = QLabel(
            "议员需要一个大模型后端才能发言。这里只写入你自己的 API Key，"
            "不会上传到任何第三方；也可以稍后到「系统设置」重新配置。"
        )
        intro.setObjectName("Muted")
        intro.setWordWrap(True)
        root.addWidget(intro)

        card = TechFrame()
        form = QFormLayout(card)
        form.setContentsMargins(18, 18, 18, 18)
        form.setSpacing(12)
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.Password)
        self.key.setPlaceholderText("sk-...（留空则保留现有 Key）")
        backend = cfgmod.get_backend(ctx.cfg, "deepseek")
        if cfgmod.resolve_api_key(backend):
            self.key.setPlaceholderText("已配置 Key，留空保持不变")
        self.base = QLineEdit(backend.get("base_url") or "https://api.deepseek.com")
        self.model = QLineEdit(backend.get("model") or "deepseek-chat")
        self.save_env = QCheckBox("写入项目 .env（推荐，配置 JSON 不保存明文密钥）")
        self.save_env.setChecked(True)
        form.addRow("DeepSeek API Key", self.key)
        form.addRow("Base URL", self.base)
        form.addRow("模型", self.model)
        form.addRow("", self.save_env)
        root.addWidget(card)

        self.status = QLabel("READY / 等待配置")
        self.status.setObjectName("Faint")
        self.status.setWordWrap(True)
        root.addWidget(self.status)

        buttons = QHBoxLayout()
        test_btn = NeonButton("测试连接", primary=False)
        test_btn.clicked.connect(self._test)
        later_btn = NeonButton("稍后再说", primary=False)
        later_btn.clicked.connect(self.reject)
        save_btn = NeonButton("保存并进入议会", primary=True)
        save_btn.clicked.connect(self._save)
        buttons.addWidget(test_btn)
        buttons.addStretch(1)
        buttons.addWidget(later_btn)
        buttons.addWidget(save_btn)
        root.addLayout(buttons)

        hint = QLabel(
            "提示：DeepSeek Key 可在 platform.deepseek.com 创建；"
            "没有 Key 时仍可进入界面查看数据，但议员不会生成真实发言。"
        )
        hint.setObjectName("Faint")
        hint.setWordWrap(True)
        root.addWidget(hint)

    def _apply_to_cfg(self) -> None:
        backend = self.ctx.cfg.setdefault("backends", {}).setdefault("deepseek", {})
        backend["base_url"] = self.base.text().strip() or "https://api.deepseek.com"
        backend["model"] = self.model.text().strip() or "deepseek-chat"
        key = self.key.text().strip()
        if key:
            if self.save_env.isChecked():
                cfgmod.save_env_key("DEEPSEEK_API_KEY", key)
                backend["api_key"] = ""
            else:
                backend["api_key"] = key
        self.ctx.cfg["default_backend"] = "deepseek"
        self.ctx.cfg.setdefault("ui", {})["onboarding_done"] = True
        cfgmod.save_config(self.ctx.cfg)

    def _test(self):
        if not self.key.text().strip() and not cfgmod.resolve_api_key(
            cfgmod.get_backend(self.ctx.cfg, "deepseek")
        ):
            self.status.setText("MISSING / 先填写 API Key")
            return
        self.status.setText("TESTING / 正在请求 DeepSeek…")
        self.repaint()
        try:
            self._apply_to_cfg()
            message = self.ctx.client.test("deepseek")
        except Exception as exc:
            self.status.setText("ERROR / " + str(exc)[:160])
            return
        self.status.setText("OK / 模型回复：" + (message or "已响应")[:80])
        QMessageBox.information(self, "连接成功", "DeepSeek 已响应：\n" + (message or "已响应"))

    def _save(self):
        if not self.key.text().strip() and not cfgmod.resolve_api_key(
            cfgmod.get_backend(self.ctx.cfg, "deepseek")
        ):
            QMessageBox.warning(self, "缺少 Key", "请填写 DeepSeek API Key，或点「稍后再说」。")
            self.key.setFocus()
            return
        try:
            self._apply_to_cfg()
        except Exception as exc:
            QMessageBox.critical(self, "保存失败", str(exc))
            return
        self.status.setText("SAVED / 配置已写入 .env 与 data/config.json")
        self.accept()
