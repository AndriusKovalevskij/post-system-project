from datetime import datetime, timezone

from app.config import settings
from app.db.mongo import get_db
from app.security import hash_password


async def ensure_admin():
    users = get_db().users
    if await users.find_one({"role": "admin"}):
        return
    await users.insert_one({
        "first_name": "System",
        "last_name": "Admin",
        "birth_year": 1990,
        "email": settings.admin_email.lower(),
        "phone": "+37000000000",
        "password_hash": await hash_password(settings.admin_password),
        "role": "admin",
        "created_at": datetime.now(timezone.utc),
    })
    print(f"Admin created: {settings.admin_email}")