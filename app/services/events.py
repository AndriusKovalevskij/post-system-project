from datetime import datetime, timezone

from app.db.mongo import get_db


async def log_event(type_: str, user_id: str | None = None, **data) -> None:
    """Never let logging break the real request."""
    try:
        await get_db().events.insert_one({
            "type": type_,
            "user_id": user_id,
            "data": data,
            "created_at": datetime.now(timezone.utc),
        })
    except Exception as e:
        print(f"event logging failed: {e}")