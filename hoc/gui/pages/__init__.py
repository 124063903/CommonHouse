"""GUI 页面集合；页面只依赖 GuiContext 暴露的服务。"""

from .agent import AgentPage
from .chat import ChatPage
from .council import CouncilPage
from .dashboard import DashboardPage
from .history import HistoryPage
from .knowledge import KnowledgePage
from .meeting import MeetingPage
from .secretariat import SecretariatPage
from .settings import SettingsPage

__all__ = [
    "AgentPage",
    "ChatPage",
    "CouncilPage",
    "DashboardPage",
    "HistoryPage",
    "KnowledgePage",
    "MeetingPage",
    "SecretariatPage",
    "SettingsPage",
]
