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
from app.models.chat import ChatMessage, ChatSession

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
]

all_models = [Category, Competitor, Store, Product, ProductSnapshot, Variant, PriceEvent, Review, ReviewSnapshot, Ad, AdSnapshot, Page, SeoRecord, CrawlTask, AnalysisTask, Report, Embedding, ExternalSignal, ExtensionCategory, CompetitorEvent, Alert, DemandCandidate, Opportunity, OpportunityExperiment, WorkflowRun, WorkflowStep, IndustryEntity, ChatSession, ChatMessage]