from fastapi import APIRouter

from app.routers import auth, health, incidents, monitors, notifications, public, status_page

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(monitors.router)
api_router.include_router(incidents.router)
api_router.include_router(status_page.router)
api_router.include_router(notifications.router)
api_router.include_router(public.router)
