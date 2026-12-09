# -*- coding: utf-8 -*-

"""
Structured result models for research, task status, and backend discovery.
"""

from dataclasses import dataclass, field
from datetime import timezone
from email.utils import format_datetime, parsedate_to_datetime
from typing import Any

from pydantic import BaseModel, Field


@dataclass(slots=True)
class ResearchCitation:
    """Normalized citation metadata used across provider integrations."""

    index: int
    title: str
    url: str


@dataclass(slots=True)
class ResearchResult:
    """Normalized result for every research execution path."""

    status: str
    task_id: str | None = None
    final_report: str = ""
    citations: list[ResearchCitation] = field(default_factory=list)
    reasoning_steps: int = 0
    search_queries: list[str] = field(default_factory=list)
    total_steps: int = 0
    message: str | None = None
    error_code: str | None = None
    execution_time: float | None = None

    @classmethod
    def completed(
        cls,
        *,
        task_id: str,
        final_report: str,
        citations: list[ResearchCitation] | None = None,
        reasoning_steps: int = 0,
        search_queries: list[str] | None = None,
        total_steps: int = 0,
        message: str | None = None,
        execution_time: float | None = None,
    ) -> "ResearchResult":
        """Build a successful research result."""
        return cls(
            status="completed",
            task_id=task_id,
            final_report=final_report,
            citations=citations or [],
            reasoning_steps=reasoning_steps,
            search_queries=search_queries or [],
            total_steps=total_steps,
            message=message,
            execution_time=execution_time,
        )

    @classmethod
    def rate_limited(
        cls, provider: str, retry_after: str | None, task_id: str | None = None
    ) -> "ResearchResult":
        """Report only the status and a validated retry hint, never the error body."""
        message = f"{provider} returned HTTP 429."
        if retry_after and len(retry_after) <= 64:
            if retry_after.isascii() and retry_after.isdecimal():
                message += f" Retry after {int(retry_after)} seconds."
            else:
                try:
                    date = parsedate_to_datetime(retry_after)
                    if date.tzinfo is not None:
                        utc = format_datetime(
                            date.astimezone(timezone.utc), usegmt=True
                        )
                        message += f" Retry at {utc}."
                except (ValueError, TypeError, OverflowError):
                    pass
        return cls.failed(message=message, error_code="rate_limited", task_id=task_id)

    @classmethod
    def failed(
        cls,
        *,
        message: str,
        task_id: str | None = None,
        error_code: str | None = None,
        execution_time: float | None = None,
    ) -> "ResearchResult":
        """Build a provider failure result."""
        return cls(
            status="failed",
            task_id=task_id,
            message=message,
            error_code=error_code,
            execution_time=execution_time,
        )

    @classmethod
    def error(
        cls,
        *,
        message: str,
        task_id: str | None = None,
        execution_time: float | None = None,
    ) -> "ResearchResult":
        """Build a non-provider execution error result."""
        return cls(
            status="error",
            task_id=task_id,
            message=message,
            execution_time=execution_time,
        )

    @property
    def is_completed(self) -> bool:
        """Return True when the research finished successfully."""
        return self.status == "completed"


@dataclass(slots=True)
class ResearchTaskStatus:
    """Normalized task status response across providers."""

    task_id: str
    status: str
    created_at: Any = None
    completed_at: Any = None
    message: str | None = None
    error: str | None = None

    @classmethod
    def unknown(cls, *, task_id: str, message: str) -> "ResearchTaskStatus":
        """Build a task status for providers that do not support polling."""
        return cls(task_id=task_id, status="unknown", message=message)

    @classmethod
    def error_status(cls, *, task_id: str, error: str) -> "ResearchTaskStatus":
        """Build an error task status response."""
        return cls(task_id=task_id, status="error", error=error)


class BackendInfo(BaseModel):
    """Configured backend metadata; presence flags do not establish readiness."""

    name: str
    provider: str | None = None
    model: str | None = None
    base_url: str | None = None
    api_style: str | None = None
    reasoning_effort: str | None = None
    api_key_present: bool | None = None
    oauth_present: bool | None = None
    run_options_present: bool | None = None
    shared_output_present: bool | None = None
    error: str | None = None


class BackendListResult(BaseModel):
    """Structured discovery response, including global configuration failures."""

    backends: list[BackendInfo] = Field(default_factory=list)
    error: str | None = None
