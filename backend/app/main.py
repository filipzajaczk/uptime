from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.incidents import router as incidents_router
from app.api.v1.optimizer import router as optimizer_router
from app.api.v1.settings import router as settings_router
from app.api.v1.snapshots import (
    certificates_router,
    changes_router,
    screenshots_router,
)
from app.api.v1.targets import router as targets_router
from app.api.v1.worker import router as worker_router
from app.core.config import settings

app = FastAPI(
    title=settings.PROJECT_NAME,
    openapi_url=f"{settings.API_V1_STR}/openapi.json",
    docs_url="/docs",
    redoc_url="/redoc",
)

app.add_middleware(
    CORSMiddleware,
    # Bez allow_credentials: przy "*" Starlette odsyła dowolny Origin, co razem
    # z ciasteczkami pozwalałoby obcym stronom działać w imieniu zalogowanego administratora.
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Rejestracja routerów pod prefiksem API v1
app.include_router(targets_router, prefix=settings.API_V1_STR)
app.include_router(worker_router, prefix=settings.API_V1_STR)
app.include_router(incidents_router, prefix=settings.API_V1_STR)
app.include_router(settings_router, prefix=settings.API_V1_STR)
app.include_router(optimizer_router, prefix=settings.API_V1_STR)
app.include_router(changes_router, prefix=settings.API_V1_STR)
app.include_router(certificates_router, prefix=settings.API_V1_STR)
app.include_router(screenshots_router, prefix=settings.API_V1_STR)


@app.get("/health", tags=["System"])
async def health_check():
    return {
        "status": "healthy",
        "service": "backend",
        "version": "0.1.0",
    }


@app.get("/", tags=["Root"])
async def root():
    return {"message": "Uptime Monitoring API is running. See /docs for Swagger UI."}
