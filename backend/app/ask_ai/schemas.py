"""Pydantic contracts for Ask AI 2.0 conversations, metrics, and universal artifacts."""
from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field

DataState = Literal[
    "MEASURED",
    "NOT_MEASURED",
    "NOT_CONNECTED",
    "DATA_UNAVAILABLE",
    "STALE",
    "PARTIAL",
    "ESTIMATED",
    "VERIFIED",
]

ArtifactType = Literal["dashboard", "report", "roadmap", "table"]


class ExecutionStep(BaseModel):
    stage: str
    status: Literal["completed", "skipped", "fallback", "failed"] = "completed"
    detail: str = ""
    duration_ms: int = 0


class GlossaryItem(BaseModel):
    term: str
    simple_explanation: str


class DataCoverageItem(BaseModel):
    source: str
    status: DataState
    detail: str = ""
    last_updated: Optional[str] = None


class MetricContract(BaseModel):
    id: str
    label: str
    value: Optional[Any] = None
    unit: str = ""
    delta: Optional[str] = None
    status: Literal["good", "warn", "critical", "neutral"] = "neutral"
    data_state: DataState = "MEASURED"
    source: str = "Latest Audit"
    explanation: str = ""


class ChartSeries(BaseModel):
    key: str
    label: str
    color: Optional[str] = None


class ChartWidget(BaseModel):
    id: str
    type: Literal["line", "area", "bar", "donut"] = "bar"
    title: str
    description: str = ""
    x_key: str = "label"
    series: List[ChartSeries] = Field(default_factory=list)
    data: List[Dict[str, Any]] = Field(default_factory=list)


class TableWidget(BaseModel):
    id: str
    title: str
    description: str = ""
    columns: List[Dict[str, str]] = Field(default_factory=list)
    rows: List[Dict[str, Any]] = Field(default_factory=list)


class ActionItem(BaseModel):
    id: str
    priority: Literal["P0", "P1", "P2", "P3"] = "P1"
    title: str
    plain_explanation: str = ""
    impact: str = "High"
    effort: str = "Medium"
    category: str = ""
    finding_id: Optional[str] = None
    timeframe: Optional[str] = None


class WorkingBreakdown(BaseModel):
    working_well: List[str] = Field(default_factory=list)
    not_working: List[str] = Field(default_factory=list)
    uncertain: List[str] = Field(default_factory=list)
    not_important_now: List[str] = Field(default_factory=list)


class ArtifactSpec(BaseModel):
    artifact_id: Optional[str] = None
    type: ArtifactType = "dashboard"
    title: str
    subtitle: str = ""
    audience: str = "executive"
    version: int = 1
    executive_summary: str = ""
    working_breakdown: WorkingBreakdown = Field(default_factory=WorkingBreakdown)
    kpis: List[MetricContract] = Field(default_factory=list)
    charts: List[ChartWidget] = Field(default_factory=list)
    tables: List[TableWidget] = Field(default_factory=list)
    actions: List[ActionItem] = Field(default_factory=list)
    data_coverage: List[DataCoverageItem] = Field(default_factory=list)
    provenance: Dict[str, Any] = Field(default_factory=dict)


class AskAiChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    session_id: Optional[str] = None
    simple_mode: bool = True
    active_artifact_id: Optional[str] = None
    audience: Optional[str] = None


class AskAiChatResponse(BaseModel):
    session_id: str
    message_id: str
    answer_markdown: str
    intents: List[str] = Field(default_factory=list)
    mode: Literal["ai", "deterministic"] = "deterministic"
    simple_terms_glossary: List[GlossaryItem] = Field(default_factory=list)
    follow_up_suggestions: List[str] = Field(default_factory=list)
    data_coverage: List[DataCoverageItem] = Field(default_factory=list)
    execution_steps: List[ExecutionStep] = Field(default_factory=list)
    artifact: Optional[ArtifactSpec] = None


class SaveArtifactRequest(BaseModel):
    title: Optional[str] = None
    spec: ArtifactSpec
