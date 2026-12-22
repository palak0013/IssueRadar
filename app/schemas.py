from datetime import datetime
from enum import Enum
from pydantic import BaseModel, ConfigDict, Field, HttpUrl


class IssueStatus(str, Enum):
    saved = "saved"
    in_progress = "in_progress"
    pr_submitted = "pr_submitted"
    archived = "archived"


class TrackedIssueCreate(BaseModel):
    github_issue_id: int
    repo_full_name: str = Field(..., max_length=200)
    issue_number: int = Field(..., gt=0)
    title: str
    html_url: HttpUrl
    language: str | None = Field(default=None, max_length=50)
    labels: list[str] = Field(default_factory=list)


class TrackedIssueUpdate(BaseModel):
    status: IssueStatus | None = None
    notes: str | None = None


class TrackedIssueOut(BaseModel):
    id: int
    github_issue_id: int
    repo_full_name: str
    issue_number: int
    title: str
    html_url: str
    language: str | None
    labels: list[str]
    status: IssueStatus
    notes: str | None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
