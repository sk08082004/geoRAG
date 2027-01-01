from fastapi import APIRouter, Depends

from app.api.settings import Settings, get_settings


router = APIRouter(tags=["system"])


@router.get("/")
def root():
    return {
        "name": "geoRAG",
        "message": "API is running",
    }


@router.get("/api/health")
def health(settings: Settings = Depends(get_settings)):
    return {
        "status": "ok",
        "service": "geoRAG-api",
        "environment": settings.app_env,
    }
