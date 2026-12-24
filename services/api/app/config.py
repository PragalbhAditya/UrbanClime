from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_ENV = Path(__file__).resolve().parents[3] / ".env" if len(Path(__file__).resolve().parents) > 3 else None


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT_ENV, extra="ignore")

    environment: Literal["development", "production"] = "production"
    web_origin: str
    database_url: str
    redis_url: str

    s3_endpoint_url: str
    s3_public_url: str  # the address browsers use; it is part of every signed link
    s3_access_key: str
    s3_secret_key: str
    s3_bucket: str = "urbanclime"
    s3_region: str = "us-east-1"

    smtp_host: str
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_starttls: bool = True
    mail_from: str

    session_days: int = 14
    max_upload_bytes: int = 50 * 1024 * 1024
    download_link_seconds: int = 300


settings = Settings()  # type: ignore[call-arg]  # values come from the environment
