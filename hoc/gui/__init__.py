"""House of Common · PySide6 GUI 工作台。

终端版仍是 `hoc.ui`；这里提供平行的桌面入口，复用同一套
Storage / LLM / Knowledge / Memory / Agent 服务，不复制业务逻辑。
"""

from .main_window import MainWindow

__all__ = ["MainWindow"]
