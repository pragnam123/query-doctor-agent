from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(PROJECT_ROOT / ".env"), ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    llm_provider: str = "fake"
    llm_base_url: str = "https://ai-gateway.kilo.ai/api/v1"
    llm_model: str = "nvidia/nemotron-3-ultra-550b-a55b:free"
    llm_fallback_models: str = ""
    llm_api_key: str = ""
    llm_requests_per_minute: int = 10

    approver_token: str = "dev-approver-token-change-me"

    app_db_url: str = "postgresql+psycopg://app_user:app_pass@localhost:5434/app_db"
    sandbox_admin_db_url: str = (
        "postgresql+psycopg://sandbox_admin:sandbox_admin_pass@localhost:5433/sandbox_db"
    )
    sandbox_ro_db_url: str = (
        "postgresql+psycopg://sandbox_ro:sandbox_ro_pass@localhost:5433/sandbox_db"
    )
    sandbox_ddl_db_url: str = (
        "postgresql+psycopg://sandbox_ddl:sandbox_ddl_pass@localhost:5433/sandbox_db"
    )

    seed_customers: int = 10_000
    seed_orders: int = 100_000
    seed_order_items: int = 200_000
    seed_random_seed: int = 42

    notes_dir: str = str(Path(__file__).resolve().parent.parent / "notes")
    otel_exporter_otlp_endpoint: str = ""
    log_level: str = "INFO"


def get_settings() -> Settings:
    return Settings()
