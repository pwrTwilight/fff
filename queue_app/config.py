from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # Database
    DATABASE_URL: str = "postgresql+asyncpg://queue_user:queue_pass@localhost:5432/queue_db"

    # JWT
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 6666

    # App
    DEBUG: bool = False

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Room keys
    OPERATOR_KEY: str = "oper112"
    TEACHER_KEY: str = "ti4a"

settings = Settings()
