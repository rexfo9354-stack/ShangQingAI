"""SQLite 并发写治理：commit 重试语义 + 采集占位。"""

import pytest
from sqlalchemy.exc import OperationalError

import app.db as dbmod
from app.services import crawl_guard


class _FakeSession:
    def __init__(self, fail_times: int, message: str = "database is locked"):
        self.fail_times = fail_times
        self.message = message
        self.calls = 0
        self.rollbacks = 0

    def commit(self):
        self.calls += 1
        if self.calls <= self.fail_times:
            raise OperationalError("COMMIT", {}, Exception(self.message))

    def rollback(self):
        self.rollbacks += 1


def test_commit_without_replay_raises_instead_of_empty_success(monkeypatch):
    """没有 replay 时不能「回滚后重试空提交」假装成功（会静默丢数据）。"""
    monkeypatch.setattr(dbmod.time, "sleep", lambda *_: None)
    fake = _FakeSession(fail_times=1)
    with pytest.raises(OperationalError):
        dbmod.commit_with_retry(fake)
    assert fake.calls == 1
    assert fake.rollbacks == 1


def test_commit_retries_with_replay(monkeypatch):
    monkeypatch.setattr(dbmod.time, "sleep", lambda *_: None)
    fake = _FakeSession(fail_times=2)
    replayed = {"n": 0}
    dbmod.commit_with_retry(fake, replay=lambda: replayed.update(n=replayed["n"] + 1))
    assert fake.calls == 3
    assert replayed["n"] == 2


def test_commit_gives_up_after_attempts(monkeypatch):
    monkeypatch.setattr(dbmod.time, "sleep", lambda *_: None)
    fake = _FakeSession(fail_times=99)
    with pytest.raises(OperationalError):
        dbmod.commit_with_retry(fake, attempts=3, replay=lambda: None)
    assert fake.calls == 3


def test_commit_does_not_retry_other_errors(monkeypatch):
    monkeypatch.setattr(dbmod.time, "sleep", lambda *_: None)
    fake = _FakeSession(fail_times=1, message="no such table: products")
    with pytest.raises(OperationalError):
        dbmod.commit_with_retry(fake, replay=lambda: None)
    assert fake.calls == 1


def test_crawl_guard_marks_and_clears():
    crawl_guard.mark_crawling(42)
    assert crawl_guard.is_crawling(42) is True
    crawl_guard.clear_crawling(42)
    assert crawl_guard.is_crawling(42) is False


def test_try_mark_crawling_rejects_duplicate():
    assert crawl_guard.try_mark_crawling(43) is True
    assert crawl_guard.try_mark_crawling(43) is False
    crawl_guard.clear_crawling(43)
    assert crawl_guard.try_mark_crawling(43) is True
    crawl_guard.clear_crawling(43)
