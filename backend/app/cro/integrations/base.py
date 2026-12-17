"""Canonical CRO Integration Contract & Capability Registry."""
from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class ConnectorState(str, Enum):
    IMPLEMENTED = "IMPLEMENTED"
    CONFIGURED = "CONFIGURED"
    CONNECTED = "CONNECTED"
    AUTHENTICATED = "AUTHENTICATED"
    OPERATION_VERIFIED = "OPERATION_VERIFIED"
    SYNCING = "SYNCING"
    OPERATIONAL = "OPERATIONAL"
    FAILED = "FAILED"


class ConnectorCapability(str, Enum):
    EVENT_ANALYTICS = "event_analytics"
    CONVERSION_FUNNELS = "conversion_funnels"
    SESSION_REPLAY = "session_replay"
    HEATMAPS = "heatmaps"
    EXPERIMENTS = "experiments"
    ECOMMERCE_REVENUE = "ecommerce_revenue"
    CRM_ATTRIBUTION = "crm_attribution"


class ConnectorHealth(BaseModel):
    provider: str
    state: ConnectorState = ConnectorState.IMPLEMENTED
    capabilities: List[ConnectorCapability] = Field(default_factory=list)
    verified_operations: List[str] = Field(default_factory=list)
    last_checked_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    error: Optional[str] = None


class NormalizedConnectorData(BaseModel):
    provider: str
    category: str
    state: ConnectorState
    analytics_summary: Dict[str, Any] = Field(default_factory=dict)
    behavioral_signals: Dict[str, Any] = Field(default_factory=dict)
    commerce_metrics: Dict[str, Any] = Field(default_factory=dict)
    crm_attribution: Dict[str, Any] = Field(default_factory=dict)
    experiments: List[Dict[str, Any]] = Field(default_factory=list)
    collected_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    error: Optional[str] = None


class CROIntegration(ABC):
    """Base contract for every CRO provider adapter."""

    provider: str
    category: str
    capabilities: List[ConnectorCapability]

    @abstractmethod
    async def health_check(self, tenant_id: str, credentials: Dict[str, Any]) -> ConnectorHealth:
        ...

    @abstractmethod
    async def fetch_and_normalize(
        self,
        tenant_id: str,
        domain: str,
        credentials: Dict[str, Any],
    ) -> NormalizedConnectorData:
        ...
