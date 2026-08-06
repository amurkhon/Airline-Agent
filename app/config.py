"""Application settings, loaded from environment variables / .env file."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    DATABASE_URL: str
    OPENAI_API_KEY: str
    APP_NAME: str = "QanotSharq AI Assistant"
    DEBUG: bool = False


settings = Settings()
