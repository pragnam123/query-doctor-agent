from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import router
from app.config import get_settings
from app.logging_config import configure_json_logging
from app.observability.telemetry import setup_telemetry

configure_json_logging(get_settings().log_level)

app = FastAPI(
    title="Query Doctor Agent",
    description="Safe PostgreSQL query diagnostic agent with human-approved DDL execution",
    version="0.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)
setup_telemetry(app)
