from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import TrackedIssue
from app.schemas import IssueStatus, TrackedIssueCreate, TrackedIssueOut, TrackedIssueUpdate

router = APIRouter(prefix="/api/issues", tags=["issues"])


@router.get("", response_model=list[TrackedIssueOut])
def list_issues(
    issue_status: IssueStatus | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
) -> list[TrackedIssue]:
    stmt = select(TrackedIssue).order_by(TrackedIssue.updated_at.desc())
    if issue_status is not None:
        stmt = stmt.where(TrackedIssue.status == issue_status.value)
    return list(db.scalars(stmt).all())


@router.post("", response_model=TrackedIssueOut, status_code=status.HTTP_201_CREATED)
def create_issue(
    payload: TrackedIssueCreate,
    db: Session = Depends(get_db),
) -> TrackedIssue:
    issue = TrackedIssue(
        github_issue_id=payload.github_issue_id,
        repo_full_name=payload.repo_full_name,
        issue_number=payload.issue_number,
        title=payload.title,
        html_url=str(payload.html_url),
        language=payload.language,
        labels=payload.labels,
        status=IssueStatus.saved.value,
    )
    db.add(issue)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Issue is already being tracked.",
        ) from exc
    db.refresh(issue)
    return issue


@router.patch("/{issue_id}", response_model=TrackedIssueOut)
def update_issue(
    issue_id: int,
    payload: TrackedIssueUpdate,
    db: Session = Depends(get_db),
) -> TrackedIssue:
    issue = db.get(TrackedIssue, issue_id)
    if issue is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Tracked issue not found.",
        )

    if payload.status is not None:
        issue.status = payload.status.value
    if payload.notes is not None:
        issue.notes = payload.notes

    db.commit()
    db.refresh(issue)
    return issue


@router.delete("/{issue_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_issue(
    issue_id: int,
    db: Session = Depends(get_db),
) -> Response:
    issue = db.get(TrackedIssue, issue_id)
    if issue is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Tracked issue not found.",
        )

    db.delete(issue)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
