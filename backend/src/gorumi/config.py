from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="GORUMI_", extra="ignore")

    database_url: str = "postgresql+psycopg://gorumi:gorumi@db:5432/gorumi"
    local_token: str = Field(min_length=24)
    local_user_id: str = "00000000-0000-4000-8000-000000000001"
    enable_dev_auth: bool = False
    google_client_id: str = ""
    kakao_app_id: str = ""
    model_id: str = "convaiinnovations/laya-multilingual"
    model_revision: str = "814e3248ffd0f3498e61968341eb7ecf45c32446"
    model_device: str = "cpu"
    worker_interval: float = Field(default=0.25, ge=0.01, le=10)
