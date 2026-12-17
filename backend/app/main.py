from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.agui import router as agui_router
from app.api.analyze import router as analyze_router
from app.api.comparables import router as comparables_router
from app.api.route_paths import router as route_paths_router
from app.api.routes import router
from app.api.schedule import router as schedule_router
from app.config import get_settings

settings = get_settings()

app = FastAPI(title="Rashii API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router, prefix="/api")
app.include_router(schedule_router, prefix="/api")
app.include_router(analyze_router, prefix="/api")
app.include_router(comparables_router, prefix="/api")
app.include_router(route_paths_router, prefix="/api")
app.include_router(agui_router, prefix="/api")
