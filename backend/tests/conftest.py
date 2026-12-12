"""Shared test settings.

Tests sign up many users from one client address, so the API-wide rate limiter is off by default
here; tests that cover it turn it back on with monkeypatch.
"""
import os

os.environ.setdefault("RATE_LIMIT_ENABLED", "false")
