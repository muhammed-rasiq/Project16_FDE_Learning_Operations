from dataclasses import dataclass
import os


@dataclass(frozen=True)
class Settings:
    mode: str
    database_host: str
    database_port: int
    database_name: str
    database_user: str
    database_password: str

    @classmethod
    def from_environment(cls):
        mode = os.getenv("FDE_MODE", "local-synthetic")
        if mode != "local-synthetic":
            raise ValueError("This Phase 0 baseline accepts only local-synthetic mode")

        def required(key: str) -> str:
            value = os.getenv(key, "").strip()
            if not value:
                raise ValueError(f"{key} is required")
            return value

        port = int(os.getenv("PGPORT", "5432"))
        if not 0 < port <= 65535:
            raise ValueError("PGPORT is outside the valid range")
        host = os.getenv("PGHOST", "127.0.0.1")
        if host not in {"127.0.0.1", "localhost", "::1", "db"}:
            raise ValueError("P00 PostgreSQL must be on localhost or the Compose db service")
        return cls(mode, host, port, required("PGDATABASE"), required("PGUSER"), required("PGPASSWORD"))
