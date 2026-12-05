from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    mongo_url: str
    mongo_db: str
    neo4j_uri: str
    neo4j_user: str
    neo4j_password: str
    redis_url: str
    elastic_url: str
    jwt_secret: str
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 60
    admin_email: str = "admin@post.lt"
    admin_password: str = "Admin11111"

    model_config = SettingsConfigDict(env_file=".env")


settings = Settings()