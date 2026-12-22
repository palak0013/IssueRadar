from dataclasses import dataclass
import httpx

from app.config import settings

BOT_AUTHORS = ("renovate", "dependabot", "github-actions")
BOT_TITLE_SUBSTRINGS = ("dependency dashboard", "[supervisor:")


class GitHubRateLimitError(Exception):
    def __init__(self, message: str, reset_at: int | None = None):
        super().__init__(message)
        self.reset_at = reset_at


class GitHubUpstreamError(Exception):
    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class RateLimitMeta:
    remaining: int | None
    reset_at: int | None


@dataclass(frozen=True)
class GitHubSearchResult:
    payload: dict
    rate_limit: RateLimitMeta


def parse_rate_limit_headers(headers: httpx.Headers) -> RateLimitMeta:
    remaining_raw = headers.get("X-RateLimit-Remaining")
    reset_raw = headers.get("X-RateLimit-Reset")

    remaining = int(remaining_raw) if remaining_raw and remaining_raw.isdigit() else None
    reset_at = int(reset_raw) if reset_raw and reset_raw.isdigit() else None
    return RateLimitMeta(remaining=remaining, reset_at=reset_at)


def build_issue_search_query(
    language: str | None = None,
    label: str | None = None,
    q: str | None = None,
    exclude_bots: bool = True,
) -> str:
    parts = ["is:issue", "is:open", "no:assignee"]
    if exclude_bots:
        for bot in BOT_AUTHORS:
            parts.append(f"-author:app/{bot}")
    if q and q.strip():
        parts.append(q.strip())
    if language and language.strip():
        parts.append(f"language:{language.strip()}")
    if label and label.strip():
        cleaned_label = label.strip()
        if " " in cleaned_label:
            parts.append(f'label:"{cleaned_label}"')
        else:
            parts.append(f"label:{cleaned_label}")
    return " ".join(parts)


async def search_github_issues(
    *,
    language: str | None = None,
    label: str | None = None,
    q: str | None = None,
    per_page: int = 20,
    exclude_bots: bool = True,
    client: httpx.AsyncClient | None = None,
) -> GitHubSearchResult:
    query = build_issue_search_query(
        language=language,
        label=label,
        q=q,
        exclude_bots=exclude_bots,
    )
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "IssueRadar-v1",
    }
    if settings.github_token:
        headers["Authorization"] = f"Bearer {settings.github_token}"

    params = {
        "q": query,
        "sort": "updated",
        "order": "desc",
        "per_page": per_page,
    }

    owns_client = client is None
    http_client = client or httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=5.0))

    try:
        response = await http_client.get(
            "https://api.github.com/search/issues",
            params=params,
            headers=headers,
        )
    except httpx.TimeoutException as exc:
        raise GitHubUpstreamError("GitHub Search API timed out.", status_code=502) from exc
    except httpx.HTTPError as exc:
        raise GitHubUpstreamError(f"GitHub Search API network error: {exc}", status_code=502) from exc
    finally:
        if owns_client:
            await http_client.aclose()

    rate_limit = parse_rate_limit_headers(response.headers)

    if response.status_code == 429 or (
        response.status_code == 403 and rate_limit.remaining == 0
    ):
        raise GitHubRateLimitError(
            "GitHub Search API rate limit exceeded.",
            reset_at=rate_limit.reset_at,
        )

    if response.status_code >= 400:
        raise GitHubUpstreamError(
            f"GitHub Search API returned HTTP {response.status_code}.",
            status_code=502,
        )

    data = response.json()
    items = [
        item
        for item in data.get("items", [])
        if "pull_request" not in item
        and (
            not exclude_bots
            or not any(
                marker in (item.get("title") or "").lower()
                for marker in BOT_TITLE_SUBSTRINGS
            )
        )
    ]
    normalized_payload = {
        "query": query,
        "total_count": len(items),
        "items": items,
    }
    return GitHubSearchResult(payload=normalized_payload, rate_limit=rate_limit)
