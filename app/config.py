"""Application settings, loaded from environment variables / .env file."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8",
        extra="ignore",  # .env may have more, such as the key of another provider
        hide_input_in_errors=True,  # otherwise a wrong setting prints parts of the keys into the log
    )

    DATABASE_URL: str
    GEMINI_API_KEY: str
    # Google's API in the format of OpenAI, so the OpenAI SDK works with it.
    GEMINI_BASE_URL: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    CHAT_MODEL: str = "gemini-3.5-flash-lite"
    APP_NAME: str = "QanotSharq AI Assistant"
    DEBUG: bool = False


settings = Settings()
