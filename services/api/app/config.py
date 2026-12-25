from pathlib import Path
from typing import Literal, Self

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_ENV = Path(__file__).resolve().parents[3] / ".env" if len(Path(__file__).resolve().parents) > 3 else None


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT_ENV, extra="ignore", hide_input_in_errors=True)

    environment: Literal["development", "production"] = "production"
    web_origin: str
    database_url: str
    redis_url: str
    cache_url: str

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
    error_emails_to: str = ""  # who hears when something breaks, separated by commas

    # Open data services. Each can be replaced by your own server without changing code.
    external_user_agent: str = "climate-design-app/0.1"
    geocoder_url: str = "https://photon.komoot.io/api/"
    overpass_url: str = "https://overpass-api.de/api/interpreter"
    terrain_url: str = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium"
    nasa_power_url: str = "https://power.larc.nasa.gov/api/temporal/hourly/point"
    landsat_catalogue_url: str = "https://planetarycomputer.microsoft.com/api/stac/v1/search"
    landsat_token_url: str = "https://planetarycomputer.microsoft.com/api/sas/v1/token/landsat-c2-l2"  # noqa: S105
    landsat_files_url: str = "https://landsateuwest.blob.core.windows.net/landsat-c2/"
    land_cover_url: str = "https://esa-worldcover.s3.dualstack.eu-central-1.amazonaws.com/v200/2021/map"
    population_url: str = (
        "https://dataforgood-fb-data.s3.dualstack.us-east-1.amazonaws.com/hrsl-cogs/hrsl_general/"
        "hrsl_general-latest.vrt"
    )
    # Off until you have a provider whose terms allow your use. Example: https://tiles.example/{z}/{x}/{y}.jpg
    imagery_tiles_url: str = ""
    imagery_attribution: str = ""

    session_days: int = 14
    signups_per_hour: int = 20  # from one address
    max_upload_bytes: int = 50 * 1024 * 1024
    download_link_seconds: int = 300

    @model_validator(mode="after")
    def safe_in_production(self) -> Self:
        if self.environment == "production":
            for name in ("web_origin", "s3_public_url"):
                if not getattr(self, name).startswith("https://"):
                    raise ValueError(f"{name.upper()} has to start with https:// in production.")
            for name in ("database_url", "s3_access_key", "s3_secret_key"):
                if "urbanclime-dev" in getattr(self, name):
                    raise ValueError(f"{name.upper()} still holds a password from .env.example.")
        return self


settings = Settings()  # type: ignore[call-arg]  # values come from the environment
