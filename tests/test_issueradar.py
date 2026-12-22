from datetime import datetime, timedelta, timezone
import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.github_client import search_github_issues
from app.main import app
from app.models import SearchCache
from app.services import canonicalize_search_params


@pytest.fixture()
def db_session() -> Session:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)


@pytest.fixture()
def client(db_session: Session) -> TestClient:
    def _override_get_db():
        try:
            yield db_session
        finally:
            pass

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _sample_github_payload() -> dict:
    return {
        "total_count": 3,
        "items": [
            {
                "id": 1001,
                "number": 42,
                "title": "Fix async middleware edge case",
                "html_url": "https://github.com/tiangolo/fastapi/issues/42",
                "repository_url": "https://api.github.com/repos/tiangolo/fastapi",
                "labels": [{"name": "good first issue"}, {"name": "bug"}],
            },
            {
                "id": 1002,
                "number": 43,
                "title": "Dependency Dashboard",
                "html_url": "https://github.com/org/repo/issues/43",
                "repository_url": "https://api.github.com/repos/org/repo",
                "labels": [],
            },
            {
                "id": 1003,
                "number": 44,
                "title": "PR disguised as issue",
                "html_url": "https://github.com/org/repo/pull/44",
                "repository_url": "https://api.github.com/repos/org/repo",
                "pull_request": {"url": "https://api.github.com/repos/org/repo/pulls/44"},
                "labels": [],
            },
        ],
    }


def test_healthcheck(client: TestClient) -> None:
    res = client.get("/api/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok"}


def test_search_cache_miss_hit_and_refresh(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(
            200,
            json=_sample_github_payload(),
            headers={"X-RateLimit-Remaining": "29", "X-RateLimit-Reset": "1800000000"},
        )

    transport = httpx.MockTransport(handler)
    real_async_client = httpx.AsyncClient

    def _client_factory(*args, **kwargs):
        kwargs["transport"] = transport
        return real_async_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", _client_factory)

    # 1. First request -> MISS + filters out bot/PR
    r1 = client.get("/api/search", params={"language": "python", "label": "good first issue"})
    assert r1.status_code == 200
    assert r1.headers["X-Cache-Status"] == "MISS"
    body1 = r1.json()
    assert body1["cache_hit"] is False
    assert body1["total_count"] == 1
    assert body1["items"][0]["number"] == 42
    assert calls["count"] == 1

    # 2. Second identical request -> HIT, zero extra GitHub calls
    r2 = client.get("/api/search", params={"language": "Python", "label": "GOOD FIRST ISSUE"})
    assert r2.status_code == 200
    assert r2.headers["X-Cache-Status"] == "HIT"
    assert r2.json()["cache_hit"] is True
    assert calls["count"] == 1

    # 3. refresh=true -> MISS + re-fetches
    r3 = client.get(
        "/api/search",
        params={"language": "python", "label": "good first issue", "refresh": "true"},
    )
    assert r3.status_code == 200
    assert r3.headers["X-Cache-Status"] == "MISS"
    assert calls["count"] == 2


def test_expired_cache_triggers_refetch(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    query_hash, raw_query = canonicalize_search_params(language="go", label=None, q=None)
    past = datetime.now(timezone.utc) - timedelta(minutes=30)
    db_session.add(
        SearchCache(
            query_hash=query_hash,
            raw_query=raw_query,
            response_payload={"query": raw_query, "total_count": 0, "items": []},
            fetched_at=past,
            expires_at=past + timedelta(minutes=1),
        )
    )
    db_session.commit()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"total_count": 1, "items": [_sample_github_payload()["items"][0]]})

    transport = httpx.MockTransport(handler)
    real_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda *args, **kwargs: real_async_client(*args, transport=transport, **{k: v for k, v in kwargs.items() if k != "transport"}),
    )

    res = client.get("/api/search", params={"language": "go"})
    assert res.status_code == 200
    assert res.headers["X-Cache-Status"] == "MISS"
    assert res.json()["total_count"] == 1


def test_search_rate_limit_429(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403,
            json={"message": "API rate limit exceeded"},
            headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1800001234"},
        )

    transport = httpx.MockTransport(handler)
    real_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda *args, **kwargs: real_async_client(*args, transport=transport, **{k: v for k, v in kwargs.items() if k != "transport"}),
    )

    res = client.get("/api/search", params={"q": "fastapi"})
    assert res.status_code == 429
    assert res.headers.get("X-RateLimit-Reset") == "1800001234"


def test_tracked_issues_crud_and_conflict(client: TestClient) -> None:
    payload = {
        "github_issue_id": 99001,
        "repo_full_name": "tiangolo/fastapi",
        "issue_number": 123,
        "title": "Add docs example",
        "html_url": "https://github.com/tiangolo/fastapi/issues/123",
        "language": "python",
        "labels": ["good first issue"],
    }

    created = client.post("/api/issues", json=payload)
    assert created.status_code == 201
    issue_id = created.json()["id"]
    assert created.json()["status"] == "saved"

    dup = client.post("/api/issues", json=payload)
    assert dup.status_code == 409

    patched = client.patch(
        f"/api/issues/{issue_id}",
        json={"status": "in_progress", "notes": "Reproduced locally"},
    )
    assert patched.status_code == 200
    assert patched.json()["status"] == "in_progress"
    assert patched.json()["notes"] == "Reproduced locally"

    listed = client.get("/api/issues", params={"status": "in_progress"})
    assert listed.status_code == 200
    assert len(listed.json()) == 1

    deleted = client.delete(f"/api/issues/{issue_id}")
    assert deleted.status_code == 204
    assert client.delete(f"/api/issues/{issue_id}").status_code == 404


@pytest.mark.asyncio
async def test_github_client_bot_filter_direct() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert "-author:app/renovate" in request.url.params["q"]
        return httpx.Response(200, json=_sample_github_payload())

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as async_client:
        result = await search_github_issues(language="python", client=async_client)
    assert result.payload["total_count"] == 1
