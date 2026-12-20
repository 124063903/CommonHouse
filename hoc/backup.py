"""数据库备份、存档包与恢复出厂设置。

设计目标：
1. 备份数据库 = 生成一份可单独拿走的 .db 文件，默认放到桌面；
2. 存档 = 把数据库 + 秘书处文书 + outputs / memory / personas / exports
   打成一个 .hocpkg（ZIP）文件，并写入独立的 archives.db（BLOB）；
3. 恢复出厂设置前自动生成 pre_reset 存档，先落到桌面，再清空用户数据。

存档数据库与主数据库分离，所以恢复出厂设置不会把历史存档一起清掉。
"""

from __future__ import annotations

import ctypes
import json
import os
import shutil
import sqlite3
import tempfile
import time
import uuid
import zipfile
from pathlib import Path
from typing import Any

from . import config as cfgmod

PACKAGE_SUFFIX = ".hocpkg"
ARCHIVE_DB = cfgmod.ARCHIVE_DIR / "archives.db"


def _stamp() -> str:
    return time.strftime("%Y%m%d_%H%M%S")


def desktop_dir() -> Path:
    """尽量拿到真正的桌面：Windows 用 shell API，其它系统用常见路径。"""
    if os.name == "nt":
        try:
            buf = ctypes.create_unicode_buffer(260)
            # CSIDL_DESKTOPDIRECTORY = 0x0010
            if ctypes.windll.shell32.SHGetFolderPathW(None, 0x0010, None, 0, buf) == 0:
                path = Path(buf.value)
                if path.exists():
                    return path
        except Exception:
            pass
    for candidate in (
        Path.home() / "Desktop",
        Path.home() / "桌面",
        Path.home() / "OneDrive" / "Desktop",
        Path.home() / "OneDrive" / "桌面",
    ):
        if candidate.exists():
            return candidate
    fallback = Path.home() / "Desktop"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


def _snapshot_db(src: Path, dst: Path) -> None:
    """SQLite 在线备份，保证 WAL 中的最新数据也进入快照。"""
    dst.parent.mkdir(parents=True, exist_ok=True)
    source = sqlite3.connect(str(src), timeout=10)
    target = sqlite3.connect(str(dst))
    try:
        source.backup(target)
        target.commit()
    finally:
        target.close()
        source.close()


def backup_database(db_path: Path | str, dest_dir: Path | None = None) -> Path:
    """把当前数据库快照直接放到桌面，返回文件路径。"""
    db_path = Path(db_path)
    dest_dir = dest_dir or desktop_dir()
    dest_dir.mkdir(parents=True, exist_ok=True)
    target = dest_dir / f"HouseOfCommon_db_{_stamp()}.db"
    _snapshot_db(db_path, target)
    return target


def _collect_files() -> list[tuple[Path, str]]:
    """收集需要进包的目录，返回 (绝对路径, 包内路径)。"""
    roots = [
        ("secretariat", cfgmod.BASE_DIR / "secretariat"),
        ("outputs", cfgmod.BASE_DIR / "outputs"),
        ("memory", cfgmod.BASE_DIR / "memory"),
        ("personas", cfgmod.BASE_DIR / "personas"),
        ("exports", cfgmod.BASE_DIR / "exports"),
    ]
    files: list[tuple[Path, str]] = []
    for label, root in roots:
        if not root.exists():
            continue
        for path in sorted(root.rglob("*")):
            if path.is_file() and not path.name.endswith((".tmp", ".lock")):
                files.append((path, f"files/{label}/{path.relative_to(root).as_posix()}"))
    return files


def create_package(
    db_path: Path | str,
    *,
    note: str = "",
    kind: str = "manual",
    output_to_desktop: bool = True,
) -> dict[str, Any]:
    """生成 .hocpkg 存档，写入 archives.db，并可选复制到桌面。"""
    db_path = Path(db_path)
    cfgmod.ensure_dirs()
    archive_id = "arc-" + uuid.uuid4().hex[:12]
    stamp = _stamp()
    filename = f"HouseOfCommon_{kind}_{stamp}{PACKAGE_SUFFIX}"
    files = _collect_files()
    manifest = {
        "format": "house-of-common-package",
        "version": 1,
        "archive_id": archive_id,
        "kind": kind,
        "note": note,
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "database": db_path.name,
        "files": [arc for _, arc in files],
        "counts": {
            "secretariat": sum(1 for _, a in files if a.startswith("files/secretariat/")),
            "outputs": sum(1 for _, a in files if a.startswith("files/outputs/")),
            "memory": sum(1 for _, a in files if a.startswith("files/memory/")),
            "personas": sum(1 for _, a in files if a.startswith("files/personas/")),
            "exports": sum(1 for _, a in files if a.startswith("files/exports/")),
        },
    }

    tmp_dir = Path(tempfile.mkdtemp(prefix="hoc_pkg_"))
    db_copy = tmp_dir / "house.db"
    package_tmp = tmp_dir / filename
    try:
        _snapshot_db(db_path, db_copy)
        with zipfile.ZipFile(package_tmp, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
            zf.write(db_copy, "database/house.db")
            for path, arc in files:
                zf.write(path, arc)
        data = package_tmp.read_bytes()
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    ARCHIVE_DIR = cfgmod.ARCHIVE_DIR
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    package_path = ARCHIVE_DIR / filename
    package_path.write_bytes(data)

    store = ArchiveStore()
    try:
        store.add(archive_id, kind, filename, data, note)
    finally:
        store.close()

    desktop_path = None
    if output_to_desktop:
        try:
            desktop_path = desktop_dir() / filename
            desktop_path.write_bytes(data)
        except OSError:
            desktop_path = None

    return {
        "archive_id": archive_id,
        "filename": filename,
        "path": package_path,
        "desktop_path": desktop_path,
        "size": len(data),
        "files": len(files),
        "counts": manifest["counts"],
        "created_at": manifest["created_at"],
        "kind": kind,
        "note": note,
    }


class ArchiveStore:
    """独立存档库：即使主库被恢复出厂设置，历史存档仍在。"""

    def __init__(self, path: Path | None = None) -> None:
        cfgmod.ensure_dirs()
        self.path = Path(path or ARCHIVE_DB)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path), timeout=10)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS archives (
                archive_id TEXT PRIMARY KEY,
                kind       TEXT NOT NULL,
                filename   TEXT NOT NULL,
                size       INTEGER NOT NULL,
                note       TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                data       BLOB NOT NULL
            )
            """
        )
        self.conn.commit()

    def add(self, archive_id: str, kind: str, filename: str, data: bytes, note: str = "") -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO archives"
            "(archive_id,kind,filename,size,note,created_at,data) VALUES(?,?,?,?,?,?,?)",
            (
                archive_id,
                kind,
                filename,
                len(data),
                note,
                time.strftime("%Y-%m-%d %H:%M:%S"),
                data,
            ),
        )
        self.conn.commit()

    def list(self, limit: int = 50) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT archive_id,kind,filename,size,note,created_at "
            "FROM archives ORDER BY created_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]

    def write_to(self, archive_id: str, dest: Path) -> Path:
        row = self.conn.execute(
            "SELECT filename,data FROM archives WHERE archive_id=?", (archive_id,)
        ).fetchone()
        if not row:
            raise KeyError(f"存档不存在：{archive_id}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.is_dir():
            dest = dest / row["filename"]
        dest.write_bytes(row["data"])
        return dest

    def close(self) -> None:
        self.conn.close()


def clear_directory(path: Path) -> None:
    if not path.exists():
        return
    for child in path.iterdir():
        try:
            if child.is_dir():
                shutil.rmtree(child)
            else:
                child.unlink()
        except OSError:
            pass


def factory_reset(storage, *, note: str = "恢复出厂设置前自动存档") -> dict[str, Any]:
    """先打包存档，再清空用户数据并恢复预置议员。

    保留：data/config.json、.env、data/archive/archives.db（历史存档）。
    """
    archive = create_package(
        storage.path,
        note=note,
        kind="pre_reset",
        output_to_desktop=True,
    )
    tables = [
        "mps", "councils", "backgrounds", "documents", "chunks",
        "meetings", "speeches", "votes", "chats", "profile", "meta",
    ]
    for table in tables:
        storage.conn.execute(f"DELETE FROM {table}")
    storage.conn.commit()

    for folder in (
        cfgmod.BASE_DIR / "secretariat",
        cfgmod.BASE_DIR / "outputs",
        cfgmod.BASE_DIR / "memory",
        cfgmod.BASE_DIR / "personas",
        cfgmod.BASE_DIR / "exports",
    ):
        clear_directory(folder)

    storage.seed_if_empty()
    storage.ensure_mp_codes()
    return archive
