from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All configuration comes from the environment (or a local .env file)."""

    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

    database_url: str = "postgresql+psycopg://ce:ce@localhost:5432/contextedge"

    phone_salt: str = "dev-only-salt"
    field_encryption_key: str = ""  # Fernet key; a dev key is derived from the salt when empty

    llm_provider: str = "fake"  # fake | anthropic | bedrock
    llm_model: str = "claude-opus-5-5"
    aws_region: str = "ap-south-1"

    wa_mode: str = "fake"  # fake | cloud
    wa_phone_number_id: str = ""
    wa_access_token: str = ""
    wa_app_secret: str = ""
    wa_verify_token: str = "change-me"
    wa_business_number: str = "919000000000"
    wa_graph_version: str = "v23.0"

    default_customer_code: str = "KTH"


@lru_cache
def get_settings() -> Settings:
    return Settings()
