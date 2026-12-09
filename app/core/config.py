from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    echo_sql: bool = False
    secret_key: str
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 30
    log_level: str = "INFO"
    llm_base_url: str = "http://localhost:11434/v1"
    llm_api_key: str = "ollama"
    llm_model: str = "gemma3:4b"
    llm_timeout_seconds: float = 60.0
    intake_prompt_version: str = "intake_v2"
    mongo_url: str = "mongodb://localhost:27017/?directConnection=true"
    mongo_db: str = "vetcopilot"
    embedding_model: str = "nomic-embed-text"
    checkpoint_url: str = "postgresql://vet:vet@localhost:5432/vet"
    redis_url: str = "redis://localhost:6379/0"
    webhook_secret: str = ""
    dynamodb_endpoint: str | None = None
    aws_region: str = "eu-central-1"
    webhook_events_table: str = "webhook_events"
    webhook_deliveries_table: str = "webhook_deliveries"
    webhook_event_ttl_seconds: int = 86400
    crm_webhook_url: str | None = None
    crm_webhook_secret: str = ""
    outbound_max_attempts: int = 5
    event_bus_name: str = ""
    eventbridge_endpoint: str | None = None
    ai_rate_limit_per_minute: int = 30
    ai_daily_token_quota: int = 200000
    celery_broker_url: str = "amqp://guest:guest@localhost:5672//"
    celery_task_time_limit: int = 120
    celery_max_retries: int = 3


settings = Settings()
