from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import json
import httpx
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.config import settings
from app.github_client import (
    RateLimitMeta,
    build_issue_search_query,
    search_github_issues,
)
from app.models import SearchCache


@dataclass(frozen=True)
class SearchServiceResponse:
    query_hash: str
    raw_query: str
    cache_hit: bool
    fetched_at: datetime
    expires_at: datetime
    payload: dict
    rate_limit: RateLimitMeta | None


def canonicalize_search_params(
    *,
    language: str | None = None,
    label: str | None = None,
    q: str | None = None,
) -> tuple[str, str]:
    normalized = {
        "language": (language or "").strip().lower(),
        "label": (label or "").strip().lower(),
        "q": " ".join((q or "").strip().lower().split()),
    }
    canonical_json = json.dumps(normalized, sort_keys=True, separators=(",", ":"))
    query_hash = hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()
    raw_query = build_issue_search_query(
        language=normalized["language"] or None,
        label=normalized["label"] or None,
        q=normalized["q"] or None,
    )
    return query_hash, raw_query


def _upsert_search_cache(
    db: Session,
    *,
    query_hash: str,
    raw_query: str,
    payload: dict,
    fetched_at: datetime,
    expires_at: datetime,
) -> None:
    dialect_name = db.get_bind().dialect.name
    if dialect_name == "postgresql":
        stmt = (
            pg_insert(SearchCache)
            .values(
                query_hash=query_hash,
                raw_query=raw_query,
                response_payload=payload,
                fetched_at=fetched_at,
                expires_at=expires_at,
            )
            .on_conflict_do_update(
                index_elements=[SearchCache.query_hash],
                set_={
                    "raw_query": raw_query,
                    "response_payload": payload,
                    "fetched_at": fetched_at,
                    "expires_at": expires_at,
                },
            )
        )
        db.execute(stmt)
        db.commit()
        return

    existing = db.scalar(select(SearchCache).where(SearchCache.query_hash == query_hash))
    if existing:
        existing.raw_query = raw_query
        existing.response_payload = payload
        existing.fetched_at = fetched_at
        existing.expires_at = expires_at
    else:
        db.add(
            SearchCache(
                query_hash=query_hash,
                raw_query=raw_query,
                response_payload=payload,
                fetched_at=fetched_at,
                expires_at=expires_at,
            )
        )
    db.commit()


async def get_cached_or_fetch_issues(
    db: Session,
    *,
    language: str | None = None,
    label: str | None = None,
    q: str | None = None,
    refresh: bool = False,
    client: httpx.AsyncClient | None = None,
) -> SearchServiceResponse:
    query_hash, raw_query = canonicalize_search_params(
        language=language,
        label=label,
        q=q,
    )
    now = datetime.now(timezone.utc)

    if not refresh:
        cached = db.scalar(
            select(SearchCache).where(
                SearchCache.query_hash == query_hash,
                SearchCache.expires_at > now,
            )
        )
        if cached is not None:
            return SearchServiceResponse(
                query_hash=cached.query_hash,
                raw_query=cached.raw_query,
                cache_hit=True,
                fetched_at=cached.fetched_at,
                expires_at=cached.expires_at,
                payload=cached.response_payload,
                rate_limit=None,
            )

    gh_result = await search_github_issues(
        language=language,
        label=label,
        q=q,
        client=client,
    )
    fetched_at = datetime.now(timezone.utc)
    expires_at = fetched_at + timedelta(minutes=settings.cache_ttl_minutes)

    _upsert_search_cache(
        db,
        query_hash=query_hash,
        raw_query=raw_query,
        payload=gh_result.payload,
        fetched_at=fetched_at,
        expires_at=expires_at,
    )

    return SearchServiceResponse(
        query_hash=query_hash,
        raw_query=raw_query,
        cache_hit=False,
        fetched_at=fetched_at,
        expires_at=expires_at,
        payload=gh_result.payload,
        rate_limit=gh_result.rate_limit,
    )
