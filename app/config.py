from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# Browser origins always allowed (deployed web host) in addition to any
# set via ``V2DTEX_CORS_ORIGINS``. Merged, not replaced.
_BUILTIN_CORS_ORIGINS: tuple[str, ...] = (
    "http://103.118.183.234",
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="V2DTEX_", env_file=".env", extra="ignore")

    env: str = "dev"
    debug: bool = False
    log_level: str = "INFO"

    db_host: str = "localhost"
    db_port: int = 5433
    db_user: str = "fa"
    db_password: str = "fa_dev"
    db_name: str = "voice2data"
    db_name_test: str = "voice2data_test"

    jwt_secret: str = "dev-secret-change-me"
    jwt_algorithm: str = "HS256"
    jwt_expire_min: int = 120
    # Phase 3a — device fleet + operator login.
    device_jwt_expire_days: int = 90
    operator_jwt_expire_min: int = 43200  # 30 days — handset stays signed in for a month
    enrollment_secret_ttl_hours: int = 24
    # i18n contract: locales the API/clients negotiate. Mobile/web
    # surfaces these as selectable; backend just records the choice
    # on user / device / capture rows. Add new BCP-47 codes here when
    # rolling out a new language.
    supported_locales: tuple[str, ...] = ("en", "ta", "hi")
    default_locale: str = "en"

    embedding_dim: int = Field(default=768)

    # Phase 2c-Worker
    redis_url: str = "redis://localhost:6379/0"
    worker_replan_drain_seconds: int = 60
    worker_replan_batch_limit: int = 50

    # GenAI / Gemini. Declared here so a key placed in ``.env`` (not
    # exported to the process env) is still picked up — pydantic loads
    # ``.env`` into Settings, and a real env var overrides it.
    # Maps ``V2DTEX_GEMINI_API_KEY`` / ``V2DTEX_VOICE_GEMINI_MODEL``.
    gemini_api_key: str | None = None
    voice_gemini_model: str | None = None

    # CORS — browser origins allowed to call the API. ``cors_origins``
    # is a comma-separated list of explicit origins (e.g. a deployed web
    # host) via ``V2DTEX_CORS_ORIGINS``; ``cors_allow_localhost`` (on by
    # default) additionally allows any ``http://localhost:<port>`` /
    # ``http://127.0.0.1:<port>`` so a locally-run web dev server (Vite
    # on :5173) can hit an API running on a server.
    cors_origins: str = ""
    cors_allow_localhost: bool = True

    @property
    def cors_origin_list(self) -> list[str]:
        env_origins = [o.strip() for o in self.cors_origins.split(",") if o.strip()]
        # Built-in origins first, then env additions; de-duped, order kept.
        out: list[str] = []
        for o in (*_BUILTIN_CORS_ORIGINS, *env_origins):
            if o and o not in out:
                out.append(o)
        return out

    @property
    def database_url(self) -> str:
        return self._url(self.db_name)

    @property
    def database_url_test(self) -> str:
        return self._url(self.db_name_test)

    def _url(self, name: str) -> str:
        return f"postgresql+psycopg://{self.db_user}:{self.db_password}@{self.db_host}:{self.db_port}/{name}"


@lru_cache
def get_settings() -> Settings:
    return Settings()
