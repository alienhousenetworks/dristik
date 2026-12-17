"""Unified CRO Connector Layer.

Wraps Dristik's existing real API connectors (GA4, Adobe Analytics, PostHog,
Microsoft Clarity, Shopify, HubSpot, Salesforce, Stripe, GrowthBook) behind a
single multi-tenant, capability-aware interface for CRO audits and experiments.
"""
from app.cro.integrations.base import (
    CROIntegration,
    ConnectorCapability,
    ConnectorHealth,
    ConnectorState,
    NormalizedConnectorData,
)
from app.cro.integrations.manager import CROIntegrationManager, cro_integration_manager

__all__ = [
    "CROIntegration",
    "CROIntegrationManager",
    "ConnectorCapability",
    "ConnectorHealth",
    "ConnectorState",
    "NormalizedConnectorData",
    "cro_integration_manager",
]
