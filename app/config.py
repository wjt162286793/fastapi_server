from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "Integration API"
    app_version: str = "1.0.0"
    host: str = "0.0.0.0"
    port: int = 8051
    database_url: str = "mysql+aiomysql://root:@127.0.0.1:3306/intergration?charset=utf8mb4"
    auth_token_secret: str = "integration-auth-secret"
    auth_token_expires_in: int = 604800
    auth_demo_fallback_enabled: bool = False
    jwt_secret_key: str = ""
    jwt_access_token_expires_in: int = 43200
    jwt_issuer: str = "integration-server"
    jwt_audience: str = "integration-apps"
    ai_base_url: str = "https://api.deepseek.com/v1"
    ai_api_key: str = ""
    ai_model: str = "deepseek-chat"
    upload_max_size_mb: int = 1024
    upload_dir: Path = PROJECT_ROOT / "public" / "uploadFile"
    cors_origins: str = "*"


settings = Settings()
