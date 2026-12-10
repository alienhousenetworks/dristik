import os
import sys

# Ensure the backend directory (which contains the 'app' package) is in sys.path for test imports.
backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

# Ensure backend root is also in sys.path
cwd = os.path.abspath(os.path.dirname(__file__))
if cwd not in sys.path:
    sys.path.insert(0, cwd)

# Pre-import compatibility modules to register sys.modules shims
import app.connectors   # noqa: F401 # Registers app.external_authority.* shims
import app.domain       # noqa: F401 # Registers app.scoring.* and app.evidence.* shims
import app.persistence  # noqa: F401 # Registers app.persistence.* shims
import app.db.session   # noqa: F401 # Registers DatabaseConnectionError on app.core.exceptions



import pytest as _pytest


@_pytest.fixture(autouse=True)
def _isolated_geo_discovery_cache(tmp_path, monkeypatch):
    """Each test gets an empty shared discovery cache (no answers leak between tests)."""
    try:
        from app.geo.citations import live as _live
    except Exception:
        yield
        return
    monkeypatch.setenv("GEO_DISCOVERY_CACHE_DB", str(tmp_path / "geo_discovery_cache.db"))
    monkeypatch.setattr(_live, "_SQLITE_CACHE_PATH", None, raising=False)
    monkeypatch.setattr(_live, "_get_redis_sync", lambda: None, raising=False)
    _live._LIVE_CITATION_CACHE.clear()
    yield
    _live._LIVE_CITATION_CACHE.clear()


# ---------------------------------------------------------------------------------------------
# Paid-API guard. backend/.env holds real provider keys; without this, tests that run the GEO
# monitor or tracker make real, billed calls (one monitor run is up to 432 search calls).
# Every request to a paid AI provider is refused unless RUN_LIVE_OPENROUTER=1 (tests/live only).
# ---------------------------------------------------------------------------------------------
_PAID_AI_HOSTS = (
    "openrouter.ai", "api.anthropic.com", "api.openai.com", "generativelanguage.googleapis.com",
    "api.perplexity.ai", "api.x.ai", "api.deepseek.com", "dashscope.aliyuncs.com", "api.moonshot.ai",
    "api.together.xyz", "integrate.api.nvidia.com", "api.groq.com", "api.dataforseo.com", "api.brightdata.com",
)


def _is_paid_host(url) -> bool:
    host = (getattr(url, "host", None) or str(url) or "").lower()
    return any(h in host for h in _PAID_AI_HOSTS)


def _blocked_response(lib, request):
    # Answer like a provider refusing the key: HTTP 401 is non-retryable, so clients fail fast
    # instead of retrying a network error with back-off (which made pipeline tests take minutes).
    return lib.Response(
        401,
        json={"error": {"message": f"Blocked paid AI call in tests: {request.url}", "type": "blocked_in_tests"}},
        request=request,
    )


@_pytest.fixture(autouse=True, scope="session")
def _block_paid_ai_calls():
    import os

    if os.environ.get("RUN_LIVE_OPENROUTER") == "1":
        yield
        return
    mp = _pytest.MonkeyPatch()

    def _guard(lib_name: str):
        try:
            lib = __import__(lib_name)
        except ImportError:
            return

        def make_sync(orig):
            def handle(self, request):
                if _is_paid_host(request.url):
                    return _blocked_response(lib, request)
                return orig(self, request)
            return handle

        def make_async(orig):
            async def handle(self, request):
                if _is_paid_host(request.url):
                    return _blocked_response(lib, request)
                return await orig(self, request)
            return handle

        mp.setattr(lib.HTTPTransport, "handle_request", make_sync(lib.HTTPTransport.handle_request))
        mp.setattr(lib.AsyncHTTPTransport, "handle_async_request", make_async(lib.AsyncHTTPTransport.handle_async_request))

    _guard("httpx")
    _guard("httpx2")
    try:
        import requests.adapters as _ra

        orig_send = _ra.HTTPAdapter.send

        def send(self, request, *a, **k):
            if _is_paid_host(request.url):
                raise requests_exc.ConnectionError(f"Blocked paid AI call in tests: {request.url}")
            return orig_send(self, request, *a, **k)

        import requests.exceptions as requests_exc
        mp.setattr(_ra.HTTPAdapter, "send", send)
    except ImportError:
        pass
    yield
    mp.undo()


@_pytest.fixture
def authed_client():
    """TestClient for the real app with a signed-in admin of org_test.

    API routes require authentication (tenant isolation); tests that exercise route logic
    use this instead of calling them anonymously.
    """
    from fastapi.testclient import TestClient

    from app.identity.authorizer import UserIdentity
    from app.identity.deps import get_current_user
    from app.main import app

    user = UserIdentity(user_id="usr_test", email="test@dristik.com", org_id="org_test", role="admin")
    app.dependency_overrides[get_current_user] = lambda: user
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(get_current_user, None)


@_pytest.fixture(autouse=True)
def _isolated_research_warehouse(tmp_path, monkeypatch):
    """Each test gets an empty research warehouse (never the real data directory)."""
    monkeypatch.setenv("WAREHOUSE_DB", str(tmp_path / "warehouse.db"))
    monkeypatch.delenv("WAREHOUSE_DATABASE_URL", raising=False)
    yield
