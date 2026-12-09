from datetime import datetime
from typing import Any

from pydantic import BaseModel


class ReportOut(BaseModel):
    report: str
    params: dict[str, Any]
    generated_at: datetime
    cached: bool  # true = served from Redis, not computed now
    cache_ttl_seconds: int  # how long the cached copy still lives
    summary: dict[str, Any]
    rows: list[dict[str, Any]]
