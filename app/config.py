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

    # The addresses of the frontend, as JSON. A browser lets no other site read the answers.
    ALLOWED_ORIGINS: list[str] = ["http://localhost:3000"]
    # How many proxies stand between the internet and the app. See app/api/client_ip.py.
    TRUSTED_PROXIES: int = 0

    # Per hour
    CHAT_LIMIT_PER_SESSION: int = 20
    CHAT_LIMIT_PER_IP: int = 40  # people in one office or mobile network share an address
    BOOKING_LIMIT_PER_IP: int = 5
    # Input and output of all users in 24 hours. A message needs about 10,000, so this is about
    # 100 messages and 0.3 USD a day.
    DAILY_TOKEN_LIMIT: int = 1_000_000


settings = Settings()
