"""Phase 2 市场与站点类型 RESTful API —— /api/v1/markets · website-markets · website-platforms"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models.market import Market, MarketMember, WebsiteMarket, WebsitePlatform

router = APIRouter()


# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------
class MarketOut(BaseModel):
    id: int
    code: str
    name: str
    name_en: str = ""
    market_type: str = "country"
    iso2: str = ""
    iso3: str = ""
    currency_code: str = "USD"
    default_locale: str = "en"
    parent_id: int | None = None
    description: str = ""
    status: str = "active"

    class Config:
        from_attributes = True


class MarketIn(BaseModel):
    code: str
    name: str
    name_en: str = ""
    market_type: str = "country"
    iso2: str = ""
    iso3: str = ""
    currency_code: str = "USD"
    default_locale: str = "en"
    parent_id: int | None = None
    description: str = ""


class MarketUpdate(BaseModel):
    name: str | None = None
    name_en: str | None = None
    description: str | None = None
    status: str | None = None
    parent_id: int | None = None


class WebsiteMarketOut(BaseModel):
    id: int
    website_id: int
    market_id: int
    coverage_type: str = "secondary"
    evidence: str = ""
    confidence: float = 0.5
    verified_status: str = "unverified"

    class Config:
        from_attributes = True


class WebsiteMarketIn(BaseModel):
    website_id: int
    market_id: int
    coverage_type: str = "secondary"
    evidence: str = ""
    confidence: float = 0.5


class WebsiteMarketUpdate(BaseModel):
    coverage_type: str | None = None
    evidence: str | None = None
    confidence: float | None = None
    verified_status: str | None = None


class WebsitePlatformOut(BaseModel):
    id: int
    website_id: int
    platform_code: str
    detection_method: str = "unknown"
    detection_evidence: str = ""
    confidence: float = 0.5
    verified_status: str = "unverified"

    class Config:
        from_attributes = True


class WebsitePlatformIn(BaseModel):
    website_id: int
    platform_code: str
    detection_method: str = "manual"
    detection_evidence: str = ""
    confidence: float = 0.5


class WebsitePlatformUpdate(BaseModel):
    confidence: float | None = None
    verified_status: str | None = None
    detection_evidence: str | None = None


# ---------------------------------------------------------------------------
# Markets
# ---------------------------------------------------------------------------
@router.get("/markets", response_model=list[MarketOut])
def list_markets(
    market_type: str | None = Query(None),
    status: str | None = Query(None),
    db: Session = Depends(get_db),
):
    stmt = select(Market)
    if market_type:
        stmt = stmt.where(Market.market_type == market_type)
    if status:
        stmt = stmt.where(Market.status == status)
    return db.scalars(stmt.order_by(Market.id)).all()


@router.get("/markets/{market_id}", response_model=MarketOut)
def get_market(market_id: int, db: Session = Depends(get_db)):
    m = db.get(Market, market_id)
    if m is None:
        raise HTTPException(404, f"market {market_id} not found")
    return m


@router.post("/markets", response_model=MarketOut, status_code=201)
def create_market(body: MarketIn, db: Session = Depends(get_db)):
    existing = db.scalar(select(Market).where(Market.code == body.code))
    if existing:
        raise HTTPException(409, f"market code '{body.code}' already exists")
    m = Market(**body.model_dump())
    db.add(m)
    db.commit()
    db.refresh(m)
    return m


@router.put("/markets/{market_id}", response_model=MarketOut)
def update_market(market_id: int, body: MarketUpdate, db: Session = Depends(get_db)):
    m = db.get(Market, market_id)
    if m is None:
        raise HTTPException(404, f"market {market_id} not found")
    for field in ("name", "name_en", "description", "status", "parent_id"):
        new_val = getattr(body, field)
        if new_val is not None:
            setattr(m, field, new_val)
    db.commit()
    db.refresh(m)
    return m


# ---------------------------------------------------------------------------
# Website-Market relationships
# ---------------------------------------------------------------------------
@router.get("/website-markets", response_model=list[WebsiteMarketOut])
def list_website_markets(
    website_id: int | None = Query(None),
    market_id: int | None = Query(None),
    db: Session = Depends(get_db),
):
    stmt = select(WebsiteMarket)
    if website_id:
        stmt = stmt.where(WebsiteMarket.website_id == website_id)
    if market_id:
        stmt = stmt.where(WebsiteMarket.market_id == market_id)
    return db.scalars(stmt.order_by(WebsiteMarket.website_id, WebsiteMarket.market_id)).all()


@router.post("/website-markets", response_model=WebsiteMarketOut, status_code=201)
def create_website_market(body: WebsiteMarketIn, db: Session = Depends(get_db)):
    existing = db.scalar(
        select(WebsiteMarket).where(
            WebsiteMarket.website_id == body.website_id,
            WebsiteMarket.market_id == body.market_id,
        )
    )
    if existing:
        raise HTTPException(409, "website-market link already exists")
    wm = WebsiteMarket(**body.model_dump())
    db.add(wm)
    db.commit()
    db.refresh(wm)
    return wm


@router.put("/website-markets/{wm_id}", response_model=WebsiteMarketOut)
def update_website_market(wm_id: int, body: WebsiteMarketUpdate, db: Session = Depends(get_db)):
    wm = db.get(WebsiteMarket, wm_id)
    if wm is None:
        raise HTTPException(404, f"website_market {wm_id} not found")
    for field in ("coverage_type", "evidence", "confidence", "verified_status"):
        new_val = getattr(body, field)
        if new_val is not None:
            setattr(wm, field, new_val)
    db.commit()
    db.refresh(wm)
    return wm


@router.delete("/website-markets/{wm_id}", status_code=204)
def delete_website_market(wm_id: int, db: Session = Depends(get_db)):
    wm = db.get(WebsiteMarket, wm_id)
    if wm is None:
        raise HTTPException(404, f"website_market {wm_id} not found")
    db.delete(wm)
    db.commit()


# ---------------------------------------------------------------------------
# Website-Platform relationships
# ---------------------------------------------------------------------------
@router.get("/website-platforms", response_model=list[WebsitePlatformOut])
def list_website_platforms(
    website_id: int | None = Query(None),
    platform_code: str | None = Query(None),
    db: Session = Depends(get_db),
):
    stmt = select(WebsitePlatform)
    if website_id:
        stmt = stmt.where(WebsitePlatform.website_id == website_id)
    if platform_code:
        stmt = stmt.where(WebsitePlatform.platform_code == platform_code)
    return db.scalars(stmt.order_by(WebsitePlatform.website_id)).all()


@router.post("/website-platforms", response_model=WebsitePlatformOut, status_code=201)
def create_website_platform(body: WebsitePlatformIn, db: Session = Depends(get_db)):
    existing = db.scalar(
        select(WebsitePlatform).where(
            WebsitePlatform.website_id == body.website_id,
            WebsitePlatform.platform_code == body.platform_code,
        )
    )
    if existing:
        raise HTTPException(409, "website-platform link already exists")
    wp = WebsitePlatform(**body.model_dump())
    db.add(wp)
    db.commit()
    db.refresh(wp)
    return wp


@router.put("/website-platforms/{wp_id}", response_model=WebsitePlatformOut)
def update_website_platform(wp_id: int, body: WebsitePlatformUpdate, db: Session = Depends(get_db)):
    wp = db.get(WebsitePlatform, wp_id)
    if wp is None:
        raise HTTPException(404, f"website_platform {wp_id} not found")
    for field in ("confidence", "verified_status", "detection_evidence"):
        new_val = getattr(body, field)
        if new_val is not None:
            setattr(wp, field, new_val)
    db.commit()
    db.refresh(wp)
    return wp


@router.delete("/website-platforms/{wp_id}", status_code=204)
def delete_website_platform(wp_id: int, db: Session = Depends(get_db)):
    wp = db.get(WebsitePlatform, wp_id)
    if wp is None:
        raise HTTPException(404, f"website_platform {wp_id} not found")
    db.delete(wp)
    db.commit()
