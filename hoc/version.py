"""版本与数据重置策略。

规则：每次代码版本号变化，旧库、旧配置、旧纪要、旧记忆全部归档后重置，
保证新版本以干净状态运行；.env 里的密钥不受影响。

    ensure_version()   启动时调用
    factory_reset()    设置菜单里的“恢复出厂”
"""

from __future__ import annotations

import shutil
import time
from pathlib import Path

from . import config as cfgmod

APP_VERSION = "2.1.0"


def _stamp() -> str:
    return time.strftime("%Y%m%d-%H%M%S")


def _archive_and_clear(target: Path) -> None:
    """把目录内容移入归档，再重建空目录。"""
    cfgmod.ensure_dirs()
    if not target.exists():
        return
    items = list(target.iterdir())
    if not items:
        return
    dest = cfgmod.ARCHIVE_DIR / f"{target.name}-{_stamp()}"
    dest.mkdir(parents=True, exist_ok=True)
    for item in items:
        shutil.move(str(item), str(dest / item.name))


def _reset_all() -> Path | None:
    cfgmod.ensure_dirs()
    sources = [cfgmod.DB_PATH, cfgmod.CONFIG_PATH]
    existing = [p for p in sources if p.exists()]
    dirs = [
        cfgmod.EXPORT_DIR,
        cfgmod.MEMORY_DIR,
        cfgmod.OUTPUT_DIR,
        cfgmod.SECRETARIAT_DIR,
        cfgmod.PERSONA_DIR,
    ]
    has_dir_content = any(
        d.exists() and any(d.iterdir()) for d in dirs
    )
    if not existing and not has_dir_content:
        return None
    dest = cfgmod.ARCHIVE_DIR / f"reset-{_stamp()}"
    dest.mkdir(parents=True, exist_ok=True)
    for path in existing:
        shutil.move(str(path), str(dest / path.name))
    for directory in dirs:
        if directory.exists() and any(directory.iterdir()):
            shutil.move(str(directory), str(dest / directory.name))
            directory.mkdir(parents=True, exist_ok=True)
    return dest


def _major(version: str) -> str:
    return (version or "").split(".")[0]


def ensure_version() -> tuple[str, Path | None]:
    """检查版本标记。

    只有“主版本号”变化（如 2.x → 3.0）才归档重置，避免小版本升级
    把用户已经配置好的议员、阵容、背景与会议冲掉。
    """
    cfgmod.ensure_dirs()
    current = ""
    if cfgmod.VERSION_FILE.exists():
        current = cfgmod.VERSION_FILE.read_text(encoding="utf-8").strip()
    if current == APP_VERSION:
        return APP_VERSION, None
    archive = None
    if current and _major(current) != _major(APP_VERSION):
        archive = _reset_all()
    cfgmod.VERSION_FILE.write_text(APP_VERSION, encoding="utf-8")
    return APP_VERSION, archive


def factory_reset() -> Path | None:
    """强制归档全部业务数据并重置配置。"""
    archive = _reset_all()
    cfgmod.ensure_dirs()
    cfgmod.VERSION_FILE.write_text(APP_VERSION, encoding="utf-8")
    cfgmod.load_config()  # 重新生成默认配置
    return archive
