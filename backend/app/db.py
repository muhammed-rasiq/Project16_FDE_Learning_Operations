from sqlalchemy import URL, create_engine

from app.settings import Settings


settings = Settings.from_environment()
url = URL.create(
    "postgresql+psycopg",
    username=settings.database_user,
    password=settings.database_password,
    host=settings.database_host,
    port=settings.database_port,
    database=settings.database_name,
)
engine = create_engine(url, pool_pre_ping=True, hide_parameters=True, connect_args={"connect_timeout": 3})
