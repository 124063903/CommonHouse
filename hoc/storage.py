"""SQLite 持久化层。

四类数据一张库：议员与阵容、知识库文档与分块向量、会议状态、会议记录。
会议运行态整个塞进 meetings.state（JSON），因此「暂停 / 恢复」只需读写一行；
speeches / votes 另存明细表，方便历史检索与导出统计。
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

from . import config as cfgmod
from .background import Background
from .models import MP, preset_mps
from .profile import UserProfile

SCHEMA = """
CREATE TABLE IF NOT EXISTS mps (
    mp_id      TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    data       TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS councils (
    name       TEXT PRIMARY KEY,
    mp_ids     TEXT NOT NULL,
    note       TEXT DEFAULT '',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS backgrounds (
    bg_id      TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    data       TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS documents (
    doc_id     TEXT PRIMARY KEY,
    title      TEXT NOT NULL,
    scope      TEXT NOT NULL,
    tags       TEXT DEFAULT '[]',
    source     TEXT DEFAULT '',
    text       TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chunks (
    chunk_id      TEXT PRIMARY KEY,
    doc_id        TEXT NOT NULL,
    scope         TEXT NOT NULL,
    idx           INTEGER NOT NULL,
    text          TEXT NOT NULL,
    embedding     TEXT,
    dim           INTEGER DEFAULT 0,
    embed_backend TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_chunks_scope ON chunks(scope);
CREATE INDEX IF NOT EXISTS idx_chunks_doc ON chunks(doc_id);

CREATE TABLE IF NOT EXISTS meetings (
    meeting_id TEXT PRIMARY KEY,
    title      TEXT NOT NULL,
    motion     TEXT NOT NULL,
    mode       TEXT NOT NULL,
    council    TEXT,
    status     TEXT NOT NULL,
    state      TEXT NOT NULL,
    minutes    TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS speeches (
    seq        INTEGER PRIMARY KEY AUTOINCREMENT,
    meeting_id TEXT NOT NULL,
    mp_id      TEXT,
    name       TEXT,
    round_no   INTEGER DEFAULT 0,
    kind       TEXT,
    content    TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_speeches_meeting ON speeches(meeting_id);

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS profile (
    id         TEXT PRIMARY KEY,
    data       TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chats (
    chat_id    TEXT PRIMARY KEY,
    mp_id      TEXT NOT NULL,
    title      TEXT NOT NULL,
    messages   TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chats_mp ON chats(mp_id);

CREATE TABLE IF NOT EXISTS votes (
    meeting_id TEXT NOT NULL,
    mp_id      TEXT NOT NULL,
    name       TEXT,
    choice     TEXT,
    reason     TEXT,
    created_at TEXT NOT NULL,
    PRIMARY KEY (meeting_id, mp_id)
);
"""


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _loads(text: str | None, default: Any) -> Any:
    if not text:
        return default
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return default


class Storage:
    def __init__(self, db_path: Path | str | None = None) -> None:
        cfgmod.ensure_dirs()
        self.path = Path(db_path or cfgmod.DB_PATH)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._connect()
        self.seed_if_empty()
        self.ensure_mp_codes()

    def _connect(self) -> None:
        # GUI 的后台线程（会议 / Agent / 调研）与主线程共用这一个连接；
        # 终端版仍是单线程。WAL + busy_timeout 让读写不会因为短暂的锁冲突直接报错。
        self.conn = sqlite3.connect(str(self.path), check_same_thread=False, timeout=10)
        self.conn.row_factory = sqlite3.Row
        try:
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA busy_timeout=10000")
        except sqlite3.DatabaseError:
            pass
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def switch_database(self, db_path: Path | str) -> Path:
        """热切换数据库；失败时回到原库，不影响已打开页面持有的 storage 引用。"""
        target = Path(db_path)
        if not target.is_absolute():
            target = cfgmod.BASE_DIR / target
        if target == self.path:
            return self.path
        old = self.path
        self.close()
        self.path = target
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._connect()
            self.seed_if_empty()
            self.ensure_mp_codes()
        except Exception:
            self.path = old
            self._connect()
            raise
        return self.path

    def close(self) -> None:
        self.conn.close()

    def _get_meta(self, key: str, default: str = "") -> str:
        row = self.conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return str(row["value"]) if row else default

    def _set_meta(self, key: str, value: str) -> None:
        self.conn.execute(
            "INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, str(value)),
        )
        self.conn.commit()

    # ============================================================ 种子数据
    def seed_if_empty(self) -> None:
        count = self.conn.execute("SELECT COUNT(*) AS c FROM mps").fetchone()["c"]
        if count:
            return
        presets = preset_mps()
        for mp in presets:
            self.save_mp(mp)
        self.save_council(
            "默认议会",
            [mp.mp_id for mp in presets],
            note="预置三人组：陈慎言 / 林启 / 周明远",
        )

    # ============================================================ 议员
    def ensure_mp_codes(self) -> None:
        """给没有编号的议员补发永久编号；已有编号绝不变动，也不改其它字段。"""
        rows = self.conn.execute("SELECT mp_id, data FROM mps ORDER BY rowid").fetchall()
        used: set[int] = set()
        missing: list[MP] = []
        for row in rows:
            mp = MP.from_dict(_loads(row["data"], {}))
            if mp.code.startswith("MP-") and mp.code[3:].isdigit():
                used.add(int(mp.code[3:]))
            else:
                missing.append(mp)
        try:
            counter = int(self._get_meta("mp_code_seq", "0") or 0)
        except ValueError:
            counter = 0
        counter = max(counter, max(used) if used else 0)
        for mp in missing:
            counter += 1
            mp.code = f"MP-{counter:03d}"
            self.save_mp(mp)
        # 序号单独落库：删除最高编号后也不回收，保证编号永不复用
        self._set_meta("mp_code_seq", str(counter))

    def next_mp_code(self) -> str:
        try:
            counter = int(self._get_meta("mp_code_seq", "0") or 0)
        except ValueError:
            counter = 0
        if counter == 0:
            rows = self.conn.execute("SELECT data FROM mps").fetchall()
            numbers = []
            for row in rows:
                code = str(_loads(row["data"], {}).get("code") or "")
                if code.startswith("MP-") and code[3:].isdigit():
                    numbers.append(int(code[3:]))
            counter = max(numbers) if numbers else 0
        counter += 1
        self._set_meta("mp_code_seq", str(counter))
        return f"MP-{counter:03d}"

    def list_mps(self) -> list[MP]:
        rows = self.conn.execute("SELECT data FROM mps ORDER BY rowid").fetchall()
        return [MP.from_dict(_loads(r["data"], {})) for r in rows]

    def get_mp(self, mp_id: str) -> MP | None:
        row = self.conn.execute(
            "SELECT data FROM mps WHERE mp_id=?", (mp_id,)
        ).fetchone()
        return MP.from_dict(_loads(row["data"], {})) if row else None

    def save_mp(self, mp: MP) -> None:
        self.conn.execute(
            "INSERT INTO mps(mp_id,name,data,updated_at) VALUES(?,?,?,?) "
            "ON CONFLICT(mp_id) DO UPDATE SET name=excluded.name,"
            "data=excluded.data,updated_at=excluded.updated_at",
            (mp.mp_id, mp.name, json.dumps(mp.to_dict(), ensure_ascii=False), _now()),
        )
        self.conn.commit()

    def delete_mp(self, mp_id: str) -> None:
        self.conn.execute("DELETE FROM mps WHERE mp_id=?", (mp_id,))
        # 同时从所有阵容里摘掉，并删除其私有知识库
        for row in self.conn.execute("SELECT name, mp_ids FROM councils").fetchall():
            ids = _loads(row["mp_ids"], [])
            if mp_id in ids:
                ids = [i for i in ids if i != mp_id]
                self.conn.execute(
                    "UPDATE councils SET mp_ids=?, updated_at=? WHERE name=?",
                    (json.dumps(ids, ensure_ascii=False), _now(), row["name"]),
                )
        self.conn.execute("DELETE FROM chunks WHERE scope=?", (mp_id,))
        self.conn.execute("DELETE FROM documents WHERE scope=?", (mp_id,))
        self.conn.commit()

    # ============================================================ 阵容
    def list_councils(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT name, mp_ids, note, updated_at FROM councils ORDER BY name"
        ).fetchall()
        result = []
        for r in rows:
            ids = _loads(r["mp_ids"], [])
            result.append(
                {
                    "name": r["name"],
                    "mp_ids": ids,
                    "count": len(ids),
                    "note": r["note"] or "",
                    "updated_at": r["updated_at"],
                }
            )
        return result

    def get_council(self, name: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT name, mp_ids, note FROM councils WHERE name=?", (name,)
        ).fetchone()
        if not row:
            return None
        mp_ids = _loads(row["mp_ids"], [])
        return {
            "name": row["name"],
            "mp_ids": mp_ids,
            "count": len(mp_ids),
            "note": row["note"] or "",
        }

    def save_council(self, name: str, mp_ids: Iterable[str], note: str = "") -> None:
        existing = self.get_council(name)
        if existing and not note:
            note = existing.get("note", "")
        ids = list(dict.fromkeys(str(i) for i in mp_ids))
        self.conn.execute(
            "INSERT INTO councils(name,mp_ids,note,updated_at) VALUES(?,?,?,?) "
            "ON CONFLICT(name) DO UPDATE SET mp_ids=excluded.mp_ids,"
            "note=excluded.note,updated_at=excluded.updated_at",
            (name, json.dumps(ids, ensure_ascii=False), note, _now()),
        )
        self.conn.commit()

    def rename_council(self, old: str, new: str) -> bool:
        if old == new or not self.get_council(old) or self.get_council(new):
            return False
        self.conn.execute(
            "UPDATE councils SET name=?, updated_at=? WHERE name=?", (new, _now(), old)
        )
        self.conn.commit()
        return True

    def delete_council(self, name: str) -> None:
        self.conn.execute("DELETE FROM councils WHERE name=?", (name,))
        self.conn.commit()

    def council_mps(self, name: str) -> list[MP]:
        """阵容里的议员，按阵容内顺序返回；已删除的议员自动跳过。"""
        council = self.get_council(name)
        if not council:
            return []
        mps = {mp.mp_id: mp for mp in self.list_mps()}
        return [mps[i] for i in council["mp_ids"] if i in mps]

    # ============================================================ 背景本体
    def list_backgrounds(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT data FROM backgrounds ORDER BY updated_at DESC"
        ).fetchall()
        result = []
        for row in rows:
            bg = Background.from_dict(_loads(row["data"], {}))
            result.append(
                {
                    "bg_id": bg.bg_id,
                    "name": bg.name,
                    "mode": bg.mode,
                    "stats": bg.stats(),
                    "entities": len(bg.entities),
                    "relations": len(bg.relations),
                    "axioms": len(bg.axioms),
                    "updated_at": bg.updated_at,
                }
            )
        return result

    def get_background(self, bg_id: str) -> Background | None:
        row = self.conn.execute(
            "SELECT data FROM backgrounds WHERE bg_id=?", (bg_id,)
        ).fetchone()
        return Background.from_dict(_loads(row["data"], {})) if row else None

    def save_background(self, bg: Background) -> None:
        bg.touch()
        self.conn.execute(
            "INSERT INTO backgrounds(bg_id,name,data,updated_at) VALUES(?,?,?,?) "
            "ON CONFLICT(bg_id) DO UPDATE SET name=excluded.name,"
            "data=excluded.data,updated_at=excluded.updated_at",
            (bg.bg_id, bg.name, json.dumps(bg.to_dict(), ensure_ascii=False), _now()),
        )
        self.conn.commit()

    def delete_background(self, bg_id: str) -> None:
        self.conn.execute("DELETE FROM backgrounds WHERE bg_id=?", (bg_id,))
        self.conn.commit()

    # ============================================================ 用户档案
    def get_profile(self) -> UserProfile:
        row = self.conn.execute("SELECT data FROM profile WHERE id='me'").fetchone()
        if not row:
            return UserProfile()
        return UserProfile.from_dict(_loads(row["data"], {}))

    def save_profile(self, profile: UserProfile) -> None:
        profile.touch()
        self.conn.execute(
            "INSERT INTO profile(id,data,updated_at) VALUES('me',?,?) "
            "ON CONFLICT(id) DO UPDATE SET data=excluded.data,updated_at=excluded.updated_at",
            (json.dumps(profile.to_dict(), ensure_ascii=False), profile.updated_at),
        )
        self.conn.commit()

    def clear_profile(self) -> None:
        self.conn.execute("DELETE FROM profile WHERE id='me'")
        self.conn.commit()

    # ============================================================ 私聊会话
    def create_chat(self, mp_id: str, title: str = "") -> dict[str, Any]:
        now = _now()
        chat = {
            "chat_id": f"chat-{uuid.uuid4().hex[:10]}",
            "mp_id": mp_id,
            "title": (title or "私下交谈").strip()[:60],
            "messages": [],
            "created_at": now,
            "updated_at": now,
        }
        self.save_chat(chat)
        return chat

    def save_chat(self, chat: dict[str, Any]) -> None:
        chat["updated_at"] = _now()
        self.conn.execute(
            "INSERT INTO chats(chat_id,mp_id,title,messages,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?) ON CONFLICT(chat_id) DO UPDATE SET "
            "mp_id=excluded.mp_id,title=excluded.title,messages=excluded.messages,"
            "updated_at=excluded.updated_at",
            (
                chat["chat_id"],
                chat["mp_id"],
                chat.get("title") or "私下交谈",
                json.dumps(chat.get("messages") or [], ensure_ascii=False),
                chat.get("created_at") or _now(),
                chat["updated_at"],
            ),
        )
        self.conn.commit()

    def list_chats(self, mp_id: str | None = None) -> list[dict[str, Any]]:
        if mp_id:
            rows = self.conn.execute(
                "SELECT chat_id,mp_id,title,messages,created_at,updated_at FROM chats "
                "WHERE mp_id=? ORDER BY updated_at DESC",
                (mp_id,),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT chat_id,mp_id,title,messages,created_at,updated_at FROM chats "
                "ORDER BY updated_at DESC"
            ).fetchall()
        result = []
        for row in rows:
            messages = _loads(row["messages"], [])
            result.append(
                {
                    "chat_id": row["chat_id"],
                    "mp_id": row["mp_id"],
                    "title": row["title"],
                    "count": len(messages),
                    "created_at": row["created_at"],
                    "updated_at": row["updated_at"],
                }
            )
        return result

    def get_chat(self, chat_id: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM chats WHERE chat_id=?", (chat_id,)
        ).fetchone()
        if not row:
            return None
        data = dict(row)
        data["messages"] = _loads(row["messages"], [])
        return data

    def delete_chat(self, chat_id: str) -> None:
        self.conn.execute("DELETE FROM chats WHERE chat_id=?", (chat_id,))
        self.conn.commit()

    # ============================================================ 知识库
    def add_document(
        self,
        title: str,
        text: str,
        scope: str = "global",
        tags: list[str] | None = None,
        source: str = "",
    ) -> str:
        doc_id = f"doc-{uuid.uuid4().hex[:10]}"
        self.conn.execute(
            "INSERT INTO documents(doc_id,title,scope,tags,source,text,created_at) "
            "VALUES(?,?,?,?,?,?,?)",
            (
                doc_id,
                title,
                scope,
                json.dumps(tags or [], ensure_ascii=False),
                source,
                text,
                _now(),
            ),
        )
        self.conn.commit()
        return doc_id

    def replace_chunks(
        self,
        doc_id: str,
        chunks: list[dict[str, Any]],
        embed_backend: str = "",
        dim: int = 0,
    ) -> None:
        self.conn.execute("DELETE FROM chunks WHERE doc_id=?", (doc_id,))
        rows = []
        for i, chunk in enumerate(chunks):
            rows.append(
                (
                    f"{doc_id}-{i}",
                    doc_id,
                    chunk["scope"],
                    i,
                    chunk["text"],
                    json.dumps(chunk.get("embedding") or [], ensure_ascii=False),
                    chunk.get("dim", dim),
                    embed_backend,
                )
            )
        self.conn.executemany(
            "INSERT INTO chunks(chunk_id,doc_id,scope,idx,text,embedding,dim,embed_backend)"
            " VALUES(?,?,?,?,?,?,?,?)",
            rows,
        )
        self.conn.commit()

    def list_documents(self, scope: str | None = None) -> list[dict[str, Any]]:
        sql = (
            "SELECT d.doc_id,d.title,d.scope,d.tags,d.source,d.created_at,"
            "MAX(LENGTH(d.text), COALESCE((SELECT SUM(LENGTH(c.text)) FROM chunks c "
            "WHERE c.doc_id=d.doc_id),0)) AS chars,"
            "(SELECT COUNT(*) FROM chunks c WHERE c.doc_id=d.doc_id) AS chunks "
            "FROM documents d"
        )
        params: tuple = ()
        if scope:
            sql += " WHERE d.scope=?"
            params = (scope,)
        sql += " ORDER BY d.created_at DESC"
        rows = self.conn.execute(sql, params).fetchall()
        return [
            {
                "doc_id": r["doc_id"],
                "title": r["title"],
                "scope": r["scope"],
                "tags": _loads(r["tags"], []),
                "source": r["source"],
                "created_at": r["created_at"],
                "chars": r["chars"],
                "chunks": r["chunks"],
            }
            for r in rows
        ]

    def get_document(self, doc_id: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM documents WHERE doc_id=?", (doc_id,)
        ).fetchone()
        if not row:
            return None
        data = dict(row)
        data["tags"] = _loads(row["tags"], [])
        if not (data.get("text") or "").strip():
            chunks = self.conn.execute(
                "SELECT text FROM chunks WHERE doc_id=? ORDER BY idx", (doc_id,)
            ).fetchall()
            data["text"] = "\n\n".join(r["text"] for r in chunks if r["text"])
        return data

    def update_document_tags(self, doc_id: str, tags: list[str]) -> None:
        self.conn.execute(
            "UPDATE documents SET tags=? WHERE doc_id=?",
            (json.dumps(tags, ensure_ascii=False), doc_id),
        )
        self.conn.commit()

    def delete_document(self, doc_id: str) -> None:
        self.conn.execute("DELETE FROM chunks WHERE doc_id=?", (doc_id,))
        self.conn.execute("DELETE FROM documents WHERE doc_id=?", (doc_id,))
        self.conn.commit()

    def iter_chunks(self, scopes: list[str]) -> list[dict[str, Any]]:
        if not scopes:
            return []
        placeholders = ",".join("?" for _ in scopes)
        rows = self.conn.execute(
            "SELECT c.chunk_id,c.doc_id,c.scope,c.idx,c.text,c.embedding,c.dim,"
            "c.embed_backend,d.title,d.tags "
            f"FROM chunks c JOIN documents d ON d.doc_id=c.doc_id "
            f"WHERE c.scope IN ({placeholders})",
            tuple(scopes),
        ).fetchall()
        return [
            {
                "chunk_id": r["chunk_id"],
                "doc_id": r["doc_id"],
                "scope": r["scope"],
                "text": r["text"],
                "embedding": _loads(r["embedding"], []),
                "dim": r["dim"],
                "embed_backend": r["embed_backend"],
                "doc_title": r["title"],
                "tags": _loads(r["tags"], []),
            }
            for r in rows
        ]

    def count_chunks(self, scope: str | None = None) -> int:
        if scope:
            row = self.conn.execute(
                "SELECT COUNT(*) AS c FROM chunks WHERE scope=?", (scope,)
            ).fetchone()
        else:
            row = self.conn.execute("SELECT COUNT(*) AS c FROM chunks").fetchone()
        return row["c"]

    # ============================================================ 会议
    def save_meeting(
        self, state: dict[str, Any], status: str, minutes: str | None = None
    ) -> None:
        meeting_id = state["meeting_id"]
        minutes_sql = (
            "INSERT INTO meetings(meeting_id,title,motion,mode,council,status,state,"
            "minutes,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(meeting_id) DO UPDATE SET status=excluded.status,"
            "state=excluded.state,"
            "minutes=CASE WHEN excluded.minutes<>'' THEN excluded.minutes "
            "ELSE meetings.minutes END,updated_at=excluded.updated_at"
        )
        self.conn.execute(
            minutes_sql,
            (
                meeting_id,
                state.get("title") or state.get("motion", "")[:20],
                state.get("motion", ""),
                state.get("mode", "life"),
                state.get("council", ""),
                status,
                json.dumps(state, ensure_ascii=False),
                minutes or "",
                state.get("created_at", _now()),
                _now(),
            ),
        )
        self.conn.commit()

    def list_meetings(self, status: str | None = None) -> list[dict[str, Any]]:
        sql = (
            "SELECT meeting_id,title,motion,mode,council,status,created_at,updated_at,"
            "LENGTH(COALESCE(minutes,'')) AS minutes_len FROM meetings"
        )
        params: tuple = ()
        if status:
            sql += " WHERE status=?"
            params = (status,)
        sql += " ORDER BY updated_at DESC"
        return [dict(r) for r in self.conn.execute(sql, params).fetchall()]

    def get_meeting(self, meeting_id: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM meetings WHERE meeting_id=?", (meeting_id,)
        ).fetchone()
        if not row:
            return None
        data = dict(row)
        data["state_obj"] = _loads(row["state"], {})
        return data

    def delete_meeting(self, meeting_id: str) -> None:
        self.conn.execute("DELETE FROM meetings WHERE meeting_id=?", (meeting_id,))
        self.conn.execute("DELETE FROM speeches WHERE meeting_id=?", (meeting_id,))
        self.conn.execute("DELETE FROM votes WHERE meeting_id=?", (meeting_id,))
        self.conn.commit()

    def add_speech(
        self,
        meeting_id: str,
        mp_id: str,
        name: str,
        round_no: int,
        kind: str,
        content: str,
    ) -> None:
        self.conn.execute(
            "INSERT INTO speeches(meeting_id,mp_id,name,round_no,kind,content,created_at)"
            " VALUES(?,?,?,?,?,?,?)",
            (meeting_id, mp_id, name, round_no, kind, content, _now()),
        )
        self.conn.commit()

    def get_speeches(self, meeting_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT mp_id,name,round_no,kind,content,created_at FROM speeches "
            "WHERE meeting_id=? ORDER BY seq",
            (meeting_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def add_vote(
        self, meeting_id: str, mp_id: str, name: str, choice: str, reason: str
    ) -> None:
        self.conn.execute(
            "INSERT INTO votes(meeting_id,mp_id,name,choice,reason,created_at) "
            "VALUES(?,?,?,?,?,?) ON CONFLICT(meeting_id,mp_id) DO UPDATE SET "
            "choice=excluded.choice,reason=excluded.reason",
            (meeting_id, mp_id, name, choice, reason, _now()),
        )
        self.conn.commit()

    def get_votes(self, meeting_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT mp_id,name,choice,reason,created_at FROM votes WHERE meeting_id=?",
            (meeting_id,),
        ).fetchall()
        return [dict(r) for r in rows]
