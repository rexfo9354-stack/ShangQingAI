"""模型注册表：导入全部模型并暴露 all_models 供建表。/"""

from __future__ import annotations

from app.models.competitor import Category, Competitor, Store
from app.models.product import PriceEvent, Product, ProductSnapshot, Variant
from app.models.review import Review, ReviewSnapshot
from app.models.ad import Ad, AdSnapshot
from app.models.external_signal import ExternalSignal
from app.models.extension_category import ExtensionCategory
from app.models.web import AnalysisTask, CrawlTask, Embedding, Page, Report, SeoRecord
from app.models.event import Alert, CompetitorEvent
from app.models.demand import DemandCandidate
from app.models.opportunity import Opportunity, OpportunityExperiment
from app.models.workflow import WorkflowRun, WorkflowStep
from app.models.industry import IndustryEntity
from app.models.industry_std import CategoryAttribute, CategorySynonym, Industry, IndustryCategory
from app.models.market import Market, MarketMember, WebsiteMarket, WebsitePlatform
from app.models.mapping import CategoryMapping
from app.models.stats import (
    MarketCategoryStatSnapshot,
    ProductCategoryRelation,
    WebsiteCategoryStatSnapshot,
    WebsiteStatSnapshot,
)
from app.models.chat import ChatMessage, ChatSession
from app.models.rag import RagChunk

__all__ = [
    "Category",
    "Competitor",
    "Store",
    "Product",
    "ProductSnapshot",
    "Variant",
    "PriceEvent",
    "Review",
    "ReviewSnapshot",
    "Ad",
    "AdSnapshot",
    "Page",
    "SeoRecord",
    "CrawlTask",
    "AnalysisTask",
    "Report",
    "Embedding",
    "ExternalSignal",
    "ExtensionCategory",
    "CompetitorEvent",
    "Alert",
    "DemandCandidate",
    "Opportunity",
    "OpportunityExperiment",
    "WorkflowRun",
    "WorkflowStep",
    "IndustryEntity",
    "ChatSession",
    "ChatMessage",
    # Phase 1 · 行业品类标准库
    "Industry",
    "IndustryCategory",
    "CategorySynonym",
    "CategoryAttribute",
    # Phase 2 · 市场与站点类型
    "Market",
    "MarketMember",
    "WebsiteMarket",
    "WebsitePlatform",
    # Phase 3 · 分类映射
    "CategoryMapping",
    # Phase 4 · 商品-品类关系 + 统计快照
    "ProductCategoryRelation",
    "WebsiteCategoryStatSnapshot",
    "WebsiteStatSnapshot",
    "MarketCategoryStatSnapshot",
    "RagChunk",
]

all_models = [Category, Competitor, Store, Product, ProductSnapshot, Variant, PriceEvent, Review, ReviewSnapshot, Ad, AdSnapshot, Page, SeoRecord, CrawlTask, AnalysisTask, Report, Embedding, ExternalSignal, ExtensionCategory, CompetitorEvent, Alert, DemandCandidate, Opportunity, OpportunityExperiment, WorkflowRun, WorkflowStep, IndustryEntity, ChatSession, ChatMessage, Industry, IndustryCategory, CategorySynonym, CategoryAttribute, Market, MarketMember, WebsiteMarket, WebsitePlatform, CategoryMapping, ProductCategoryRelation, WebsiteCategoryStatSnapshot, WebsiteStatSnapshot, MarketCategoryStatSnapshot, RagChunk]