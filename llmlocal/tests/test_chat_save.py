"""对话落库的锁重试：采集写库并发时不应把分析结果变成「分析失败」。"""

from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from api.routes.chat import save_exchange
from app.db import Base
from app.models import all_models  # noqa: F401
from app.models.chat import ChatMessage, ChatSession


def _session():
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine)()


def test_save_exchange_retries_locked_commit(monkeypatch):
    db = _session()
    chat = ChatSession(title="新会话")
    db.add(chat)
    db.flush()

    real_commit = db.commit
    calls = {"n": 0}

    def flaky_commit():
        calls["n"] += 1
        if calls["n"] == 1:
            raise OperationalError("COMMIT", {}, Exception("database is locked"))
        return real_commit()

    monkeypatch.setattr(db, "commit", flaky_commit)
    import app.db as dbmod
    monkeypatch.setattr(dbmod.time, "sleep", lambda *_: None)

    save_exchange(db, chat, "采集完了吗", "已完成", [], intent="price")

    assert calls["n"] == 2
    assert db.query(ChatMessage).count() == 2
    db.close()


def test_save_exchange_survives_persistent_lock(monkeypatch):
    """持续锁定时只记录日志，不抛异常（回答仍返回给前端）。"""
    db = _session()
    chat = ChatSession(title="新会话")
    db.add(chat)
    db.flush()

    def always_locked():
        raise OperationalError("COMMIT", {}, Exception("database is locked"))

    monkeypatch.setattr(db, "commit", always_locked)
    import app.db as dbmod
    monkeypatch.setattr(dbmod.time, "sleep", lambda *_: None)

    save_exchange(db, chat, "q", "a", [])
    assert db.query(ChatMessage).count() == 0
    db.close()
