from typing import Annotated, Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    database_url: str
    # Voice. Azure AI Speech recognizes speech and reads answers aloud; Groq
    # Whisper is the reserve for speech recognition when Azure fails. Both keys
    # are optional, so the app and CI start without them.
    azure_speech_key: str = ""
    azure_speech_region: str = "northeurope"
    azure_tts_voice_ru: str = "ru-RU-SvetlanaNeural"
    azure_tts_voice_ro: str = "ro-RO-AlinaNeural"
    azure_tts_voice_en: str = "en-US-JennyNeural"
    # Longer answers are read up to the last sentence that fits
    azure_tts_max_chars: int = 1000
    groq_api_key: str = ""
    whisper_model: str = "whisper-large-v3"
    google_api_key: str = ""
    llm_provider: Literal["gemini", "ollama"] = "gemini"
    llm_model: str = "gemini-3.5-flash-lite"
    # Запасные модели Gemini через запятую: включаются, если основная отвечает ошибкой 503
    llm_fallback_models: str = "gemini-3.1-flash-lite,gemini-3.5-flash"
    ollama_base_url: str = "http://localhost:11434"
    office_timezone: str = "Europe/Chisinau"
    jwt_secret: str
    access_token_minutes: int = 15
    refresh_token_days: int = 7
    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:5173"]
    cors_origin_regex: str = ""
    frontend_url: str = "https://opractica-office-booking.vercel.app"

    smtp_host: str = "localhost"
    smtp_port: int = 1025
    smtp_user: str = ""
    smtp_password: str = ""
    email_from: str = "noreply@office-booking.local"

    graph_tenant_id: str = ""
    graph_client_id: str = ""
    graph_client_secret: str = ""
    graph_sender: str = ""

    booking_max_hours: int = 10
    office_open_hour: int = 9
    office_close_hour: int = 19
    booking_min_minutes: int = 15

    checkin_minutes: int = 10
    meeting_series_max_days: int = 90
    booking_retention_days: int = 30

    @field_validator("cors_origins", mode="before")
    @classmethod
    def split_cors_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value


settings = Settings()
