from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    secret: str = "dev-insecure-secret-for-local-only-0123456789abcdef"
    db_path: str = "./tuma.db"
    access_token_expire_minutes: int = 60 * 24
    max_users: int = 50


settings = Settings()
