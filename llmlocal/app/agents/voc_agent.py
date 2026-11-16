"""VOC / Review Agent：批量情感与痛点分类（写入 Review 表）+ 汇总分布。

Phase 2 升级（V2.0 §4.7 性能与 §4.8 验收）：
- 受控并发：LLM 调用走 ThreadPoolExecutor（VOC_MAX_WORKERS）；DB 持久化始终单线程
  短连接（LLM 网络等待与 DB 写互不阻塞，避免 SQLite 写锁竞争）；
- 批大小配置化（VOC_BATCH_SIZE）；失败批自动重试（VOC_MAX_RETRIES）；
- 评论去重（§4.8「重复评论不会重复计数」）：重复行继承代表评论的结果，
  analysis_source="duplicate"，聚合时不重复计数、不重复消耗 LLM；
- 低置信度复核（§4.7 #6）：即将走规则兜底（低置信）的批再跑一轮 LLM；
- 行级溯源（§4.3 / §4.7 #7）：analysis_source（llm/rules_fallback/duplicate）、
  confidence、analyzed_at、llm_model 落库——断点续跑由 analyzed 标志天然承担
  （中断后重跑只处理未 analyzed 的行）。
"""

from __future__ import annotations

import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timezone
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.config import get_config
from app.db import SessionLocal, commit_with_retry
from app.llm import get_llm
from app.llm.ollama_client import LLMUnavailable
from app.llm.prompts import PROMPTS
from app.models.product import Product
from app.models.review import Review
from app.processors.voc import dedupe_review_rows, normalize_pain, review_content_key

VOC_ASPECT_ALIASES: dict[str, str] = {
    "comfort": "comfort",
    "舒适度": "comfort",
    "appearance": "appearance",
    "design": "appearance",
    "外观设计": "appearance",
    "外观": "appearance",
    "material": "material",
    "quality": "material",
    "材质": "material",
    "皮革": "material",
    "fit": "fit_size",
    "fit_size": "fit_size",
    "size": "fit_size",
    "尺码": "fit_size",
    "版型": "fit_size",
    "color": "color",
    "颜色": "color",
    "service": "service",
    "客服": "service",
    "durability": "durability",
    "耐用": "durability",
    "value": "value",
    "性价比": "value",
    "logistics": "logistics",
    "物流": "logistics",
    "price": "price",
    "software": "software",
    "hardware": "hardware",
    "guide": "guide",
    "after_sale": "after_sale",
    "售后": "after_sale",
    "other": "other",
}


def normalize_aspect_key(raw: str | None) -> str:
    s = (raw or "").strip().lower().replace(" ", "_")
    if not s:
        return ""
    if s in VOC_ASPECT_ALIASES:
        return VOC_ASPECT_ALIASES[s]
    for k, v in VOC_ASPECT_ALIASES.items():
        if k.lower() == s:
            return v
    return s if s in set(VOC_ASPECT_ALIASES.values()) else "other"


def review_aspect_keys(review: Review | _ReviewSnap | dict) -> list[str]:
    """单条评论的主题维度（支持多标签，存于 subtopic 的 pipe 分隔）。"""
    if isinstance(review, dict):
        sub = (review.get("subtopic") or "").strip()
        top = (review.get("topic") or "").strip()
    else:
        sub = (getattr(review, "subtopic", None) or "").strip()
        top = (getattr(review, "topic", None) or "").strip()
    keys: list[str] = []
    if sub and "|" in sub:
        keys = [normalize_aspect_key(x) for x in sub.split("|")]
    elif sub:
        keys = [normalize_aspect_key(sub)]
    if top:
        keys.insert(0, normalize_aspect_key(top))
    out: list[str] = []
    for k in keys:
        if k and k not in out:
            out.append(k)
    return out[:6]


def _normalize_sentiment(raw: str | None) -> str:
    s = (raw or "").strip().lower()
    if s in ("positive", "pos", "good", "好评", "正面", "positive review"):
        return "positive"
    if s in ("negative", "neg", "bad", "差评", "负面", "negative review"):
        return "negative"
    if s in ("neutral", "neu", "mixed", "中评", "中性", "中立"):
        return "neutral"
    return ""


def _fallback_classification(*, rating: int) -> dict:
    """无 LLM 或缺星级时：0/未知→中评，避免误标全差评。"""
    rating = int(rating or 0)
    blank = {"topic": "", "subtopic": "", "severity": 0, "customer_type": "", "pain_point": "", "opportunity": ""}
    if rating <= 0:
        return {"sentiment": "neutral", **blank}
    if rating <= 2:
        return {"sentiment": "negative", "topic": "other", "subtopic": "", "severity": 3, "customer_type": "", "pain_point": "", "opportunity": ""}
    if rating == 3:
        return {"sentiment": "neutral", **blank}
    return {"sentiment": "positive", **blank}


@dataclass
class _ReviewSnap:
    id: int
    rating: int
    title: str
    content: str


def _parse_voc_llm_result(result: dict | None) -> dict[int, dict]:
    by_id: dict[int, dict] = {}
    if not isinstance(result, dict):
        return by_id
    for item in result.get("reviews", []) or []:
        if not isinstance(item, dict):
            continue
        rid = item.get("review_id")
        if rid is None:
            continue
        try:
            by_id[int(rid)] = item
        except (TypeError, ValueError):
            continue
    return by_id


def _llm_classify_snaps(snaps: list[_ReviewSnap]) -> tuple[dict[int, dict], dict]:
    """仅调用 Ollama，不占用 DB 连接（线程安全：网络调用无共享可变状态）。"""
    cfg = get_config()
    meta = {"llm_enabled": cfg.llm_enabled, "llm_error": "", "llm_response_empty": False, "llm_model": ""}
    if not snaps:
        return {}, meta
    payload = [
        {"review_id": s.id, "rating": s.rating, "title": s.title, "content": s.content[:800]}
        for s in snaps
    ]
    if not cfg.llm_enabled:
        return {}, meta
    try:
        user_json = json.dumps({"reviews": payload}, ensure_ascii=False, default=str)
        client = get_llm()
        installed = set(client.models())
        model = cfg.ollama_small_model or cfg.ollama_main_model
        if model not in installed:
            model = cfg.ollama_main_model if cfg.ollama_main_model in installed else client.suggest_model()
        result = client.chat_json(PROMPTS["voc"], user_json, model=model)
        meta["llm_model"] = model
        by_id = _parse_voc_llm_result(result)
        meta["llm_response_empty"] = not by_id
        return by_id, meta
    except LLMUnavailable as exc:
        meta["llm_error"] = str(exc)[:240]
        meta["llm_response_empty"] = True
        return {}, meta
    except Exception as exc:  # 网络抖动/JSON 解析失败照常走兜底，不让批炸掉
        meta["llm_error"] = f"voc_llm_error: {exc}"[:240]
        meta["llm_response_empty"] = True
        return {}, meta


CONF_LLMS = 0.85      # LLM 结果置信度先验（模型未输出置信字段，诚实固定值）
CONF_FALLBACK = 0.2   # 规则兜底置信度（§4.7 #6 低置信复核对象）


def _persist_classifications(
    snaps: list[_ReviewSnap],
    by_id: dict[int, dict],
    *,
    dup_map: dict[int, list[int]] | None = None,
    llm_model: str = "",
) -> dict:
    """短连接写库，避免 LLM 等待期间占锁。行级 analysis_source/confidence/analyzed_at/llm_model 落库。"""
    llm_matched = 0
    fallback_used = 0
    dedup_marked = 0
    db = SessionLocal()
    try:
        all_ids = [s.id for s in snaps]
        if dup_map:
            all_ids += [d for ids in dup_map.values() for d in ids]
        rows = {r.id: r for r in db.scalars(select(Review).where(Review.id.in_(all_ids))).all()}
        now = datetime.now(timezone.utc)
        for s in snaps:
            r = rows.get(s.id)
            if not r:
                continue
            cls = by_id.get(s.id)
            is_llm = cls is not None
            if is_llm:
                llm_matched += 1
            else:
                cls = _fallback_classification(rating=s.rating)
                fallback_used += 1
            sent = _normalize_sentiment(cls.get("sentiment")) or _fallback_classification(rating=s.rating)["sentiment"]
            r.sentiment = sent
            raw_topics = cls.get("topics")
            aspect_keys: list[str] = []
            if isinstance(raw_topics, list):
                aspect_keys = [normalize_aspect_key(x) for x in raw_topics if normalize_aspect_key(x)]
            if not aspect_keys:
                aspect_keys = [normalize_aspect_key(cls.get("topic"))] if normalize_aspect_key(cls.get("topic")) else []
            aspect_keys = [k for i, k in enumerate(aspect_keys) if k and k not in aspect_keys[:i]]
            if aspect_keys:
                r.topic = aspect_keys[0]
                r.subtopic = "|".join(aspect_keys) if len(aspect_keys) > 1 else aspect_keys[0]
            else:
                r.topic = normalize_aspect_key(cls.get("topic")) or ""
                r.subtopic = (cls.get("subtopic") or "").strip() or r.topic
            r.severity = int(cls.get("severity", 0) or 0)
            r.customer_type = cls.get("customer_type", "") or ""
            r.pain_point = (cls.get("pain_point", "") or "")[:200]
            r.opportunity = (cls.get("opportunity", "") or "")[:200]
            r.feature_request = (cls.get("feature_request", "") or "")[:300]
            r.product_attribute = (cls.get("product_attribute", "") or "")[:200]
            r.confidence = CONF_LLMS if is_llm else CONF_FALLBACK
            r.analysis_source = "llm" if is_llm else "rules_fallback"
            r.analyzed = True
            r.analyzed_at = now
            r.llm_model = llm_model if is_llm else ""
            # §4.8 评论去重：重复行继承代表结果，analysis_source=duplicate（聚合时不再计数）
            for dup_id in (dup_map or {}).get(s.id, []):
                d = rows.get(dup_id)
                if not d:
                    continue
                d.sentiment = sent
                d.topic = r.topic
                d.subtopic = r.subtopic
                d.severity = r.severity
                d.customer_type = r.customer_type
                d.pain_point = r.pain_point
                d.opportunity = r.opportunity
                d.feature_request = r.feature_request
                d.product_attribute = r.product_attribute
                d.confidence = r.confidence
                d.analysis_source = "duplicate"
                d.analyzed = True
                d.analyzed_at = now
                dedup_marked += 1
        commit_with_retry(db, attempts=25)
    finally:
        db.close()
    return {
        "count": len(snaps),
        "llm_matched": llm_matched,
        "fallback_used": fallback_used,
        "dedup_marked": dedup_marked,
    }


def _run_batches_concurrent(
    snaps: list[_ReviewSnap],
    *,
    batch_size: int,
    max_workers: int,
    max_retries: int = 0,
) -> tuple[dict[int, dict], dict]:
    """受控并发跑 LLM 批（§4.7 #1–3）：ThreadPool 只并发网络调用，不做 DB。

    批内无有效返回（LLM 异常/空响应）自动重试至 max_retries 次。
    返回 (by_id 合集, meta 汇总)。
    """
    chunks = [snaps[i:i + batch_size] for i in range(0, len(snaps), batch_size)]
    merged: dict[int, dict] = {}
    meta: dict = {
        "batches_done": 0,
        "retries_used": 0,
        "llm_errors": [],
        "llm_response_empty": False,
        "llm_model": "",
        "batches_in_flight": len(chunks),
        "max_workers_used": min(max_workers, len(chunks)) if chunks else 0,
    }
    if not chunks:
        return merged, meta

    def _attempt(chunk: list[_ReviewSnap]) -> tuple[dict[int, dict], dict, int]:
        attempts = 0
        by_id: dict[int, dict] = {}
        mm: dict = {}
        for _ in range(max_retries + 1):
            attempts += 1
            by_id, mm = _llm_classify_snaps(chunk)
            if by_id:
                break
        return by_id, mm, attempts

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = [pool.submit(_attempt, ch) for ch in chunks]
        for fut in as_completed(futures):
            by_id, mm, attempts = fut.result()
            if mm.get("llm_model"):
                meta["llm_model"] = mm["llm_model"]
            if mm.get("llm_error"):
                meta["llm_errors"].append(mm["llm_error"][:200])
            if mm.get("llm_response_empty"):
                meta["llm_response_empty"] = True
            meta["retries_used"] += attempts - 1
            merged.update(by_id)
            meta["batches_done"] += 1
    return merged, meta


def _recheck_low_confidence(
    snaps: list[_ReviewSnap],
    already_matched: dict[int, dict],
    *,
    batch_size: int,
) -> dict[int, dict] | None:
    """§4.7 #6 低置信度复核：未被 LLM 覆盖（即将走规则兜底）的批重跑一轮。"""
    recheck_pool = [s for s in snaps if s.id not in already_matched]
    if not recheck_pool or not get_config().llm_enabled:
        return None
    by_id, _meta = _run_batches_concurrent(recheck_pool, batch_size=batch_size, max_workers=1, max_retries=0)
    return by_id or None


def classify_review_batch(_session: Session | None, reviews: list[Review]) -> dict:
    """兼容旧签名：内部已改为 LLM 与 DB 分离。"""
    snaps = [_ReviewSnap(id=r.id, rating=r.rating, title=r.title or "", content=r.content or "") for r in reviews]
    by_id, llm_meta = _llm_classify_snaps(snaps)
    stats = _persist_classifications(snaps, by_id)
    cfg = get_config()
    return {
        **stats,
        "llm_enabled": cfg.llm_enabled,
        "llm_response_empty": llm_meta.get("llm_response_empty"),
        "llm_error": llm_meta.get("llm_error", ""),
    }


def _scope_conditions(product_id: int | None, competitor_id: int | None) -> list:
    """评论范围过滤条件（product 优先，其次 competitor）。"""
    if product_id:
        return [Review.product_id == product_id]
    if competitor_id:
        from app.models.competitor import Store

        store_ids = select(Store.id).where(Store.competitor_id == competitor_id)
        pids = select(Product.id).where(Product.store_id.in_(store_ids))
        return [Review.product_id.in_(pids)]
    return []


def category_condition(category: str | None) -> list:
    """分类范围：命中 product_type，或位于 crawl_collections 分类目录中。"""
    cat = (category or "").strip()
    if not cat:
        return []
    pids = select(Product.id).where(
        or_(Product.product_type == cat, Product.crawl_collections.like(f'%"{cat}"%'))
    )
    return [Review.product_id.in_(pids)]


def _review_filters(
    sentiment: str | None,
    min_rating: float | None,
    max_rating: float | None,
    start: str | None,
    end: str | None,
    q_text: str | None,
) -> list:
    """VOC 明细与汇总共用的细粒度条件（情感 / 星级 / 日期 / 关键词）。"""
    conds: list = []
    sentiments = [s.strip().lower() for s in (sentiment or "").split(",") if s.strip()]
    if sentiments:
        conds.append(func.lower(Review.sentiment).in_(sentiments))
    if min_rating is not None:
        conds.append(Review.rating >= int(min_rating))
    if max_rating is not None:
        conds.append(Review.rating <= int(max_rating))
    since = _parse_date(start, end_of_day=False)
    if since is not None:
        conds.append(Review.review_date >= since)
    until = _parse_date(end, end_of_day=True)
    if until is not None:
        conds.append(Review.review_date <= until)
    if q_text and q_text.strip():
        needle = q_text.strip()
        conds.append(or_(Review.content.contains(needle), Review.title.contains(needle)))
    return conds


def _parse_date(value: str | None, *, end_of_day: bool) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    if end_of_day and len(value.strip()) <= 10:
        from datetime import timedelta

        dt = dt + timedelta(days=1) - timedelta(microseconds=1)
    return dt


def run(session: Session, product_id: int | None = None, competitor_id: int | None = None,
        re_analyze: bool = False, limit: int | None = None) -> dict:
    """VOC 分析主入口（断点续跑：默认只处理 analyzed=False 的行；limit 受控单批上限）。"""
    cfg = get_config()
    conds = _scope_conditions(product_id, competitor_id)
    q = select(Review).where(*conds)
    if not re_analyze:
        q = q.where(Review.analyzed.is_(False))

    q = q.order_by(Review.id)
    if limit is not None:
        q = q.limit(max(1, int(limit)))
    pending = session.scalars(q).all()
    pending_count = len(pending)
    session.commit()

    # -- 评论去重（§4.8）----------------------------------------------
    dup_map: dict[int, list[int]] = {}
    reps = pending
    if cfg.voc_dedup_enabled and len(pending) > 1:
        dup_map = dedupe_review_rows(pending)
        rep_ids = set(dup_map.keys())
        reps = [r for r in pending if r.id in rep_ids] if dup_map else pending
    snaps = [_ReviewSnap(id=r.id, rating=r.rating, title=r.title or "", content=r.content or "") for r in reps]

    # -- 受控并发 LLM 批 + 低置信复核（§4.7）--------------------------
    batch_size = max(1, cfg.voc_batch_size)
    max_workers = max(1, min(cfg.voc_max_workers, 8))  # 保守上限：本地显存优先
    by_id, llm_meta = _run_batches_concurrent(
        snaps, batch_size=batch_size, max_workers=max_workers, max_retries=cfg.voc_max_retries
    )
    rechecked = _recheck_low_confidence(snaps, by_id, batch_size=batch_size)
    recheck_matched = 0
    if rechecked:
        recheck_matched = len(rechecked)
        by_id = {**rechecked, **by_id}

    # -- 持久化（单线程短连接）----------------------------------------
    llm_model_used = llm_meta.get("llm_model", "")
    stats = _persist_classifications(
        snaps, by_id, dup_map=dup_map if cfg.voc_dedup_enabled else None, llm_model=llm_model_used
    )
    classified = stats["count"]
    dedup_marked = stats["dedup_marked"]
    llm_matched = stats["llm_matched"]
    fallback_used = stats["fallback_used"]

    ollama_ok = False
    llm_enabled = cfg.llm_enabled
    if llm_enabled:
        try:
            ollama_ok = get_llm().available()
        except Exception:
            ollama_ok = False

    # 剩余未分析量（含本批之后仍待处理的行，limit 分批时口径仍准确）
    pending_left = 0
    if not re_analyze:
        pending_left = session.scalar(
            select(func.count()).select_from(Review).where(*conds).where(Review.analyzed.is_(False))
        ) or 0

    result = {
        "classified": classified,
        "pending_left": pending_left,
        "total_reviews": len(session.scalars(select(Review)).all()),
        "meta": {
            "llm_enabled": llm_enabled,
            "ollama_reachable": ollama_ok,
            "llm_model": llm_model_used,
            "llm_matched": llm_matched,
            "fallback_used": fallback_used,
            "llm_response_empty": llm_meta.get("llm_response_empty"),
            "llm_errors": llm_meta.get("llm_errors", [])[:5],
            "batches_done": llm_meta.get("batches_done", 0),
            "batch_size": batch_size,
            "max_workers": llm_meta.get("max_workers_used", 0),
            "retries_used": llm_meta.get("retries_used", 0),
            "recheck_matched": recheck_matched,
            "dup_groups": len(dup_map),
            "dedup_skipped": dedup_marked,
            "pending_at_start": pending_count,
            "skipped_already_analyzed": classified == 0 and pending_count == 0 and not re_analyze,
            "analysis_source": (
                "llm"
                if llm_matched > 0 and fallback_used == 0
                else ("llm_mixed" if llm_matched > 0 else ("rules_fallback" if fallback_used else "none"))
            ),
        },
    }
    result["_facts"] = aggregate(session, product_id=product_id, competitor_id=competitor_id)
    return result


def aggregate(
    session: Session,
    product_id: int | None = None,
    competitor_id: int | None = None,
    competitor_ids: list[int] | None = None,
    category: str | None = None,
    sentiment: str | None = None,
    min_rating: float | None = None,
    max_rating: float | None = None,
    start: str | None = None,
    end: str | None = None,
    q_text: str | None = None,
) -> dict:
    """已打标评论的汇总：主题分布 / 情感计数 / 痛点 TOP（§4.8：重复评论不重复计数）。

    可选细粒度筛选（sentiment / 评分区间 / 评论日期 / 关键词）与明细列表口径一致，
    保证汇总卡片随筛选联动，而不是始终展示全量。
    """
    q = select(Review)
    if product_id:
        q = q.where(Review.product_id == product_id)
    elif competitor_ids:
        from app.models.competitor import Store

        pids = session.scalars(
            select(Product.id).where(
                Product.store_id.in_(
                    select(Store.id).where(Store.competitor_id.in_(competitor_ids))
                )
            )
        ).all()
        q = q.where(Review.product_id.in_(pids) if pids else False)
    elif competitor_id:
        from app.models.competitor import Store
        pids = session.scalars(select(Product.id).where(Product.store_id.in_(select(Store.id).where(Store.competitor_id == competitor_id)))).all()
        q = q.where(Review.product_id.in_(pids) if pids else False)
    q = q.where(*category_condition(category))
    q = q.where(*_review_filters(sentiment, min_rating, max_rating, start, end, q_text))
    reviews_all = session.scalars(q).all()

    # 去重：duplicate 标志行排除；存量已分析行按内容指纹兜底；未分析行只进总量
    seen: set[str] = set()
    scoped: list[Review] = []
    duplicate_excluded = 0
    for r in reviews_all:
        if r.analyzed is not True:
            continue
        if (r.analysis_source or "") == "duplicate":
            duplicate_excluded += 1
            continue
        key = review_content_key(r.product_id, r.content)
        if key in seen:
            duplicate_excluded += 1
            continue
        seen.add(key)
        scoped.append(r)

    sentiment = Counter(_normalize_sentiment(r.sentiment) or "unknown" for r in scoped)
    topics = Counter(r.topic for r in scoped if r.topic)
    mention_topics = Counter()
    for r in scoped:
        for k in review_aspect_keys(r):
            mention_topics[k] += 1
    pains = Counter(normalize_pain(r.pain_point) for r in scoped if r.pain_point)
    subtopics = Counter((r.subtopic or "").strip() for r in scoped if r.subtopic)

    total = len(scoped) or 1
    mention_total = sum(mention_topics.values())
    return {
        "total_reviews": len(reviews_all),
        "analyzed_unique": len(scoped),
        "duplicate_excluded": duplicate_excluded,
        "sentiment": dict(sentiment),
        "topic_distribution": {k: round(v / total * 100, 1) for k, v in topics.most_common()},
        "topic_mention_counts": dict(mention_topics.most_common()),
        "topic_mention_total": mention_total,
        "top_pain_points": [{"pain": k, "count": v} for k, v in pains.most_common(15)],
        "subtopic_distribution": {k: v for k, v in subtopics.most_common(10)},
    }
