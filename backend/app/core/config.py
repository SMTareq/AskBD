from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Must be the read-only role (app_reader), never the owner.
    database_url: str = "postgresql://app_reader:reader_dev_pw@localhost:5434/shop"

    # A text column with at most this many distinct values is shown to the model
    # as a list of allowed values (status, method, segment, ...).
    enum_max_distinct: int = 10

    # Query limits
    max_rows: int = 1000
    statement_timeout_ms: int = 5000
    blocked_columns: str = "email,phone"  # comma separated; also hidden by database grants
    audit_db_path: str = "data/audit.sqlite"
    audit_endpoint_enabled: bool = True  # turn off on a public server: it shows visitors' questions

    # Public demo protection
    ask_limit_per_hour: int = 30  # per visitor address; 0 turns it off
    trust_proxy: bool = False  # true behind Caddy, so X-Forwarded-For is believed

    # Agent
    agent_max_steps: int = 6
    agent_max_sql_errors: int = 3
    model_preview_rows: int = 25  # rows of a result the model gets to read

    # LLM providers: tried in this order, ones without a key are skipped.
    llm_providers: str = "groq,gemini,openrouter"
    groq_api_key: str = ""
    gemini_api_key: str = ""
    openrouter_api_key: str = ""
    # Free model names change often. Set these in .env when a default stops working.
    groq_model: str = ""
    gemini_model: str = ""
    openrouter_model: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()
