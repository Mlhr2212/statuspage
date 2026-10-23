from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.config import get_settings
from app.logging_config import configure_logging
from app.routers import api_router

configure_logging("api")
settings = get_settings()

app = FastAPI(title="StatusPage API", version="0.1.0", docs_url="/docs" if not settings.is_production else None)


class OriginCheckMiddleware(BaseHTTPMiddleware):
    """CSRF defense-in-depth for cookie-authenticated mutations.

    Primary defense is the SameSite=Lax session cookie plus JSON-only
    bodies (cross-site form posts cannot set application/json without a
    preflight that CORS would deny). This middleware additionally rejects
    mutating requests carrying an Origin we don't recognize.
    """

    async def dispatch(self, request: Request, call_next):
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            origin = request.headers.get("origin")
            if origin and origin not in settings.origins:
                return JSONResponse(
                    status_code=status.HTTP_403_FORBIDDEN,
                    content={"detail": "Forbidden origin"},
                )
        return await call_next(request)


app.add_middleware(OriginCheckMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
)


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    import logging

    logging.getLogger("app").error("unhandled_error", exc_info=exc)
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


app.include_router(api_router)
