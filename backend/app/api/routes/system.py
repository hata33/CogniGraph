from fastapi import APIRouter

from app.core.config import get_settings

router = APIRouter(tags=["system"])


@router.get("/api/health")
def health():
    s = get_settings()
    return {"status": "ok", "app": s.app_name, "debug": s.debug}
