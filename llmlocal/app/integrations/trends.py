"""Google Trends（pytrends 非官方接口）→ DemandSignal。"""

from __future__ import annotations

import hashlib
from typing import Any


def fetch_trends(query: str, geo: str = "US") -> tuple[list[dict], str | None]:
    try:
        from pytrends.request import TrendReq
    except ImportError:
        return [], "未安装 pytrends（pip install pytrends）"

    try:
        pt = TrendReq(hl="en-US", tz=360)
        pt.build_payload([query], timeframe="today 3-m", geo=geo.upper())
        iot = pt.interest_over_time()
        if iot is None or iot.empty:
            return [], None
        col = query if query in iot.columns else iot.columns[0]
        series = iot[col].dropna()
        out: list[dict] = []
        for idx, val in series.items():
            ts = idx.strftime("%Y-%m-%d") if hasattr(idx, "strftime") else str(idx)
            key = hashlib.sha1(f"trends|{query}|{ts}".encode()).hexdigest()[:24]
            out.append({
                "signal_type": "DemandSignal",
                "source": "google_trends",
                "query": query,
                "dedupe_key": key,
                "title": f"{query} · {ts}",
                "body": "Google Trends interest over time",
                "url": "",
                "value": float(val),
                "payload_json": {"date": ts, "geo": geo},
            })
        related = pt.related_queries()
        rq = related.get(query, {}).get("top") if isinstance(related, dict) else None
        if rq is not None and not rq.empty:
            for _, row in rq.head(8).iterrows():
                term = str(row.get("query") or "")
                if not term:
                    continue
                key = hashlib.sha1(f"trends|rq|{term}".encode()).hexdigest()[:24]
                out.append({
                    "signal_type": "Keyword",
                    "source": "google_trends",
                    "query": query,
                    "dedupe_key": key,
                    "title": term,
                    "body": "related query (Trends)",
                    "url": "",
                    "value": float(row.get("value") or 0),
                    "payload_json": {"kind": "related_query", "geo": geo},
                })
        return out, None
    except Exception as exc:
        return [], f"Google Trends: {exc}"
