"""Visitor behaviour analytics (heatmaps, scroll depth, frustration signals) from connected tools."""
from app.connectors.behavior.service import collect_behavior_analytics, norm_url, resolve_credentials

__all__ = ["collect_behavior_analytics", "norm_url", "resolve_credentials"]
