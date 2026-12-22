from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.github_client import GitHubRateLimitError, GitHubUpstreamError
from app.services import get_cached_or_fetch_issues

router = APIRouter(prefix="/api", tags=["search"])


class SearchResponse(BaseModel):
    query_hash: str
    raw_query: str
    cache_hit: bool
    fetched_at: datetime
    expires_at: datetime
    total_count: int
    items: list[dict]


@router.get("/search", response_model=SearchResponse)
async def search_issues(
    response: Response,
    language: str | None = Query(default=None, max_length=50),
    label: str | None = Query(default=None, max_length=100),
    q: str | None = Query(default=None, max_length=200),
    refresh: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> SearchResponse:
    try:
        result = await get_cached_or_fetch_issues(
            db,
            language=language,
            label=label,
            q=q,
            refresh=refresh,
        )
    except GitHubRateLimitError as exc:
        headers = {}
        if exc.reset_at is not None:
            headers["X-RateLimit-Reset"] = str(exc.reset_at)
        raise HTTPException(
            status_code=429,
            detail=str(exc),
            headers=headers,
        ) from exc
    except GitHubUpstreamError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail=str(exc),
        ) from exc

    response.headers["X-Cache-Status"] = "HIT" if result.cache_hit else "MISS"
    if result.rate_limit is not None:
        if result.rate_limit.remaining is not None:
            response.headers["X-RateLimit-Remaining"] = str(result.rate_limit.remaining)
        if result.rate_limit.reset_at is not None:
            response.headers["X-RateLimit-Reset"] = str(result.rate_limit.reset_at)

    return SearchResponse(
        query_hash=result.query_hash,
        raw_query=result.raw_query,
        cache_hit=result.cache_hit,
        fetched_at=result.fetched_at,
        expires_at=result.expires_at,
        total_count=result.payload.get("total_count", 0),
        items=result.payload.get("items", []),
    )
