"""The analyses router is one of the mounted routers."""
from app.api.router import _PREFIXED_ROUTERS
from app.api.routes.audits.analyses import router as analyses_router


def test_analyses_router_is_mounted():
    assert analyses_router in _PREFIXED_ROUTERS
