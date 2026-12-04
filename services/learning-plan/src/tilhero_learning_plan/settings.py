from __future__ import annotations

import json
from functools import lru_cache

from pydantic import Field, SecretStr, field_validator, model_validator

from tilhero_common.settings import ServiceSettings

MIN_SCHEDULER_TOKEN_LEN = 32


class Settings(ServiceSettings):
    service_name: str = "learning-plan"
    # пул Postgres по нагрузке сервиса (сумма максимумов всех сервисов — бюджет max_connections, см. aievent Q10)
    db_pool_size: int = 2
    db_max_overflow: int | None = 1
    db_schema: str | None = "learning_plan"
    port: int = 8102

    # Вход n8n в POST /internal/v1/plan:tick: `Authorization: Bearer <SCHEDULER_TOKEN>`. Пусто — вход выключен (401).
    scheduler_token: SecretStr = SecretStr("")
    # Часовой пояс плана по умолчанию (если клиент не передал ?tz= или передал неизвестную зону)
    default_timezone: str = "Asia/Tashkent"
    # Окно tick (last_tick_at, now] не длиннее этого: после простоя старые слоты не «догоняются»
    tick_max_lookback_hours: int = Field(default=24, ge=1, le=24)
    tick_batch_size: int = Field(default=500, ge=10, le=5000)
    # occurred_at занятия: не раньше N дней назад и не позже допуска часов клиента
    activity_max_age_days: int = Field(default=7, ge=1, le=30)
    activity_future_skew_seconds: int = Field(default=300, ge=0, le=3600)

    # Спринт 3 — траектория уроков (INTERNAL_API §3): снимок курса из catalog с кешем по ETag
    catalog_url: str = "http://127.0.0.1:8110"
    catalog_timeout_seconds: float = Field(default=3.0, gt=0, le=30)
    # Кеш снимка без перепроверки не старше N секунд; событие catalog.version.published.v1 помечает его устаревшим
    # сразу (перепроверка If-None-Match при следующем чтении). TTL — страховка от потерянного события.
    catalog_snapshot_max_age_seconds: int = Field(default=300, ge=0, le=86_400)
    # Языковая пара → курс. Спринт 9 (ревью s3 🟡7): источник — справочник пар catalog (GET /internal/v1/pairs, кеш
    # как у снимка курса — domain/pairs.py); PAIR_COURSES — только запасной вариант, когда catalog недоступен и кеша
    # ещё нет. Неизвестная или неопубликованная пара → 409 PAIR_NOT_AVAILABLE.
    pair_courses: dict[str, str] = Field(default_factory=lambda: {"ru-en": "en-core"})
    default_pair: str = "ru-en"
    optional_lessons_max: int = Field(default=8, ge=0, le=50)
    # Спринт 4: Trajectory.lessons_available — уроки проходятся в Mini App; false — уроки отключены флагом
    lessons_available: bool = True
    # Спринт 9 («Все уроки», CourseTree.levels[].level_check): lessons GET /internal/v1/level-checks/status?band= —
    # когда можно снова «Проверить уровень». Пусто — не спрашивать (available: true, next_attempt_at: null); lessons
    # недоступен — то же. Таймаут — на один уровень (запросы по уровням идут параллельно).
    lessons_url: str = "http://127.0.0.1:8112"
    lessons_timeout_seconds: float = Field(default=1.5, gt=0, le=10)

    @field_validator("pair_courses", mode="before")
    @classmethod
    def _parse_pairs(cls, v: object) -> object:
        if isinstance(v, str):
            return json.loads(v) if v.strip() else {}
        return v

    @field_validator("scheduler_token", mode="before")
    @classmethod
    def _strip_token(cls, v: object) -> object:
        return v.strip() if isinstance(v, str) else v

    @model_validator(mode="after")
    def _scheduler_token_guard(self) -> Settings:
        # stage/prod: пусто (вход выключен) или не короче 32 символов (ревью P-8)
        token = self.scheduler_token.get_secret_value()
        if self.is_secure_env and token and len(token) < MIN_SCHEDULER_TOKEN_LEN:
            raise ValueError(f"SCHEDULER_TOKEN must be empty or >= {MIN_SCHEDULER_TOKEN_LEN} chars in stage/prod")
        return self

    @model_validator(mode="after")
    def _catalog_url_guard(self) -> Settings:
        # stage/prod: CATALOG_URL задаётся явно (как у BFF, решение ревью спринта 3) — без него траектория молча
        # строилась бы против локального адреса
        if self.is_secure_env and ("catalog_url" not in self.model_fields_set or not self.catalog_url.strip()):
            raise ValueError("CATALOG_URL is required in stage/prod")
        if not self.catalog_url.startswith(("http://", "https://")):
            raise ValueError("CATALOG_URL must be an http(s) URL")
        if self.lessons_url.strip() and not self.lessons_url.startswith(("http://", "https://")):
            raise ValueError("LESSONS_URL must be empty or an http(s) URL")
        return self

    @model_validator(mode="after")
    def _pairs_guard(self) -> Settings:
        if self.default_pair not in self.pair_courses:
            raise ValueError("DEFAULT_PAIR must be a key of PAIR_COURSES")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
