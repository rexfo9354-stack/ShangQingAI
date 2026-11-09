"""报告导出（§19.3 #16）：/api/reports/{id}/export?format=md|html|pdf。"""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models.web import Report


@pytest.fixture()
def client():
    from fastapi.testclient import TestClient
    from sqlalchemy.pool import StaticPool

    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    from app.db import Base, get_db
    import app.models  # noqa: F401 注册全部模型

    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    report = Report(report_type="market", title="激光雕刻机 市场情报报告",
                    content_md="# 市场概况\n\n共监测 3 个竞品。\n\n| 竞品 | 均价 |\n|---|---|\n| xTool | $699 |")
    session.add(report)
    session.commit()

    def _override_db():
        yield session

    import api.main as main_mod

    main_mod.app.dependency_overrides[get_db] = _override_db
    try:
        yield TestClient(main_mod.app), report
    finally:
        main_mod.app.dependency_overrides.pop(get_db, None)
        session.close()


def test_export_md(client):
    c, report = client
    resp = c.get(f"/api/reports/{report.id}/export?format=md")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/markdown")
    assert f'filename="' in resp.headers["content-disposition"]
    assert "# 市场概况" in resp.text
    assert "xTool" in resp.text


def test_export_html_self_contained(client):
    c, report = client
    resp = c.get(f"/api/reports/{report.id}/export?format=html")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/html")
    body = resp.text
    assert "<title>激光雕刻机 市场情报报告</title>" in body
    assert "marked.parse(" in body          # 内联 marked 离线渲染
    assert "市场概况" in body                 # md 内容已注入
    assert 'src="http' not in body            # 不依赖任何外部资源


def test_export_pdf(client):
    c, report = client
    resp = c.get(f"/api/reports/{report.id}/export?format=pdf")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/pdf")
    assert resp.content[:5] == b"%PDF-"
    assert len(resp.content) > 500                            # 非空壳 PDF
    assert 'filename="' in resp.headers["content-disposition"]
    assert ".pdf" in resp.headers["content-disposition"]


def test_export_404_and_bad_format(client):
    c, report = client
    assert c.get("/api/reports/9999/export").status_code == 404
    assert c.get(f"/api/reports/{report.id}/export?format=docx").status_code == 400


def test_markdown_to_pdf_covers_report_syntax():
    from app.services.report_pdf import markdown_to_pdf

    md = (
        "## 定价分析\n\n**平均折扣 12%**，参考 [官网](https://xtool.com)。\n\n"
        "- 要点一 `code`\n1. 有序项\n\n> 引用说明\n\n"
        "| 竞品 | 均价 |\n|---|---|\n| xTool | $699 |\n| Atomstack | $499 |\n\n---\n\n结尾段落\n"
    )
    data = markdown_to_pdf("激光雕刻机 市场情报报告", md)
    assert data[:5] == b"%PDF-" and len(data) > 800
    empty = markdown_to_pdf("", "")                           # 空报告不崩
    assert empty[:5] == b"%PDF-"
