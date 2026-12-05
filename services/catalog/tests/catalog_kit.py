"""Набор для тестов catalog: сотрудники, ученики, тела контента (из сида migrations/seed), сквозные помощники."""

from __future__ import annotations

import copy
import json
import shutil
import uuid
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import asyncpg
import httpx
from sqlalchemy.engine import make_url

from tilhero_catalog.content import KEY_FIELDS
from tilhero_catalog.settings import Settings
from tilhero_common.app import Runtime
from tilhero_common.internal_auth import HEADER, Actor, issue_token
from tilhero_common.messaging import Envelope, InMemoryBus
from tilhero_common.testing import TEST_ADMIN_URL, internal_headers

# Маленький собственный сид тестов (полный сид методистов — migrations/seed, его проверяет test_catalog_seed.py)
SEED_DIR = Path(__file__).resolve().parent / "fixtures" / "seed"
# Спринт 10: образец китайского контента (курс zh-core, модуль, 3 урока, сценарий, набор слов) — эталон формата для
# потоков контента и фикстура тестов lessons/memory до готовности сида migrations/seed/zh
ZH_SAMPLE_DIR = Path(__file__).resolve().parent / "fixtures" / "zh_sample"
REAL_SEED_DIR = Path(__file__).resolve().parents[1] / "migrations" / "seed"
# Спринт 11: образец узбекского контента (курс uz-core, модуль A0 из 2 уроков, 2 сценария, 2 набора слов) — эталон
# формата §12.3 для потоков контента U1–U3 и фикстура тестов catalog до готовности сида migrations/seed/uz
UZ_SAMPLE_DIR = Path(__file__).resolve().parent / "fixtures" / "uz_sample"
UZ_STREAMS = ("a0_a1", "a2", "b1")
UZ_STREAM_FILES = ("skills", "modules", "lessons", "scenarios", "word_sets")


def _base_seed_dir(root: Path) -> None:
    """Сид тестов + рубрики сида методистов (сценарии образцов ссылаются на r-roleplay)."""
    root.mkdir(parents=True, exist_ok=True)
    for item in SEED_DIR.iterdir():
        if item.is_file():
            shutil.copy(item, root / item.name)
    rubrics = json.loads((SEED_DIR / "rubrics.json").read_text(encoding="utf-8"))
    have = {r["rubric_id"] for r in rubrics}
    rubrics += [r for r in json.loads((REAL_SEED_DIR / "rubrics.json").read_text(encoding="utf-8"))
                if r["rubric_id"] not in have]
    (root / "rubrics.json").write_text(json.dumps(rubrics, ensure_ascii=False), encoding="utf-8")


def make_uz_seed_dir(root: Path, *, streams: tuple[str, ...] = UZ_STREAMS) -> Path:
    """Сид тестов + узбекский образец как его читает миграция 0010 (полный сид): `uz/course.json`, образец — в
    каталоге потока `uz/a0_a1/`, у остальных потоков из `streams` — пустые файлы (`[]`). Поток не из `streams` —
    без каталога (неполный сид: 0010 падает)."""
    _base_seed_dir(root)
    uz = root / "uz"
    uz.mkdir(parents=True)
    shutil.copy(UZ_SAMPLE_DIR / "course.json", uz / "course.json")
    for stream in streams:
        (uz / stream).mkdir()
        for name in UZ_STREAM_FILES:
            target = uz / stream / f"{name}.json"
            if stream == "a0_a1":
                shutil.copy(UZ_SAMPLE_DIR / f"{name}.json", target)
            else:
                target.write_text("[]", encoding="utf-8")
    return root


def migration_seed_dir(tmp_path: Path) -> str | None:
    """Сид методистов для миграций в тестах: настоящий каталог (None — по умолчанию). Пока потоки контента сдают
    seed/uz по уровням (каталог есть, сид неполный — миграция 0010 падает, это проверяют test_catalog_seed_uz.py и
    test_catalog_uz.py), английский и китайский сид проверяются на копии без seed/uz."""
    from tilhero_catalog.domain.seed import load_lang_seed, missing_seed_parts

    seed = load_lang_seed(REAL_SEED_DIR, "uz")
    if not seed.present or not missing_seed_parts(REAL_SEED_DIR, seed, UZ_STREAMS):
        return None
    target = tmp_path / "seed_without_uz"
    shutil.copytree(REAL_SEED_DIR, target, ignore=lambda d, names: ["uz"] if Path(d) == REAL_SEED_DIR else [],
                    dirs_exist_ok=True)
    return str(target)


def make_zh_seed_dir(root: Path) -> Path:
    """Сид тестов + китайский образец как его читает миграция 0008: `zh/course.json` и каталог потока `zh/sample/`.
    Рубрики — тестовые и рубрики сида методистов (сценарий образца ссылается на r-roleplay)."""
    root.mkdir(parents=True, exist_ok=True)
    for item in SEED_DIR.iterdir():
        if item.is_file():
            shutil.copy(item, root / item.name)
    rubrics = json.loads((SEED_DIR / "rubrics.json").read_text(encoding="utf-8"))
    have = {r["rubric_id"] for r in rubrics}
    rubrics += [r for r in json.loads((REAL_SEED_DIR / "rubrics.json").read_text(encoding="utf-8"))
                if r["rubric_id"] not in have]
    (root / "rubrics.json").write_text(json.dumps(rubrics, ensure_ascii=False), encoding="utf-8")
    stream = root / "zh" / "sample"
    stream.mkdir(parents=True)
    shutil.copy(ZH_SAMPLE_DIR / "course.json", root / "zh" / "course.json")
    for name in ("skills", "modules", "lessons", "scenarios", "word_sets"):
        shutil.copy(ZH_SAMPLE_DIR / f"{name}.json", stream / f"{name}.json")
    return root


def _actor(role: str, *perms: str) -> Actor:
    return Actor(id=str(uuid.uuid4()), role=role, permissions=frozenset(perms))


# PLAN «Права и роли»: content_manager — read/edit/media.rights/dashboard; methodist — read/edit/review/publish
CONTENT_MANAGER = _actor("content_manager", "content.read", "content.edit", "media.rights", "dashboard.read")
EDITOR2 = _actor("content_manager", "content.read", "content.edit")
METHODIST = _actor("methodist", "content.read", "content.edit", "content.review", "content.publish")
REVIEWER = _actor("methodist", "content.read", "content.review")
PUBLISHER = _actor("methodist", "content.read", "content.publish")
RIGHTS = _actor("content_manager", "content.read", "media.rights")
LANG = _actor("super_admin", "content.read", "lang.manage")
READER = _actor("analyst", "content.read")
DASHBOARD = _actor("analyst", "dashboard.read")
SUPPORT = _actor("support", "support.reply", "users.read")
# спринт 5: словарь курса — methodist и content_manager (glossary.manage)
GLOSSARIST = _actor("methodist", "content.read", "glossary.manage")
GLOSSARIST2 = _actor("content_manager", "content.read", "content.edit", "glossary.manage")


def seed(kind: str, key: str) -> dict[str, Any]:
    """Тело из сида миграции 0003 (копия) — основа валидных тел тестов."""
    name = {"course": "course", "skill": "skills", "module": "modules", "lesson": "lessons", "rubric": "rubrics",
            "scenario": "scenarios", "media_asset": "media", "reading": "readings"}[kind]
    data = json.loads((SEED_DIR / f"{name}.json").read_text(encoding="utf-8"))
    items = data if isinstance(data, list) else [data]
    for item in items:
        if item[KEY_FIELDS[kind]] == key:
            return copy.deepcopy(item)
    raise KeyError(key)


def L(ru: str, uz: str) -> dict[str, str]:
    return {"ru": ru, "uz": uz}


def skill(skill_id: str, *, prerequisites: list[str] | None = None, course: str = "en-core",
          level: str = "A1") -> dict[str, Any]:
    p = seed("skill", "en.func.order-drink")
    p.update(skill_id=skill_id, course_id=course, prerequisites=prerequisites or [], level=level,
             diagnostic_tags=[skill_id.removeprefix("en.")])
    return p


def rubric(rubric_id: str) -> dict[str, Any]:
    p = seed("rubric", "r-lesson-core")
    p["rubric_id"] = rubric_id
    return p


def lesson(lesson_id: str, *, module_id: str = "m1-meet", scenario_id: str | None = None,
           audience: list[str] | None = None) -> dict[str, Any]:
    p = seed("lesson", "l-01-greetings")
    p.update(lesson_id=lesson_id, module_id=module_id, scenario_id=scenario_id)
    if audience is not None:
        p["audience"] = audience
    return p


def scenario(scenario_id: str, *, audience: list[str] | None = None) -> dict[str, Any]:
    p = seed("scenario", "sc-cafe-coffee")
    p["scenario_id"] = scenario_id
    if audience is not None:
        p["audience"] = audience
    return p


def media(asset_id: str, **rights: Any) -> dict[str, Any]:
    p = seed("media_asset", "m-own-coffee-order")
    p["asset_id"] = asset_id
    p["rights"].update(rights)
    return p


def exercise(exercise_id: str, *, asset_id: str = "m-own-coffee-order", kind: str = "comprehension") -> dict[str, Any]:
    base: dict[str, Any] = {
        "exercise_id": exercise_id, "asset_id": asset_id, "type": kind, "skill_id": "en.func.order-drink",
        "level": "A1", "instruction": L("Ответьте на вопрос", "Savolga javob bering"),
        "prompt_en": "What does Tim order?", "options": ["A hot chocolate", "A tea", "A juice"], "answer": 0,
        "line_index": None, "rubric_id": "r-lesson-core",
    }
    return base


def reading(reading_id: str, *, kids: bool = False, **changes: Any) -> dict[str, Any]:
    """Текст для чтения из фикстуры сида (r-a1-coffee-shop или детский r-a0-my-cat) с новым ключом."""
    p = seed("reading", "r-a0-my-cat" if kids else "r-a1-coffee-shop")
    p["reading_id"] = reading_id
    p.update(changes)
    return p


WORD_SET_WORDS: list[tuple[str, list[str], str, str, str, str, str, str]] = [
    # en, forms, ru, uz, пример, перевод примера RU, UZ, часть речи — набор «глаголы A0» (неправильные — с V2/V3)
    ("go", ["went", "gone"], "идти", "bormoq", "We go to school.", "Мы идём в школу.", "Biz maktabga boramiz.", "verb"),
    ("eat", ["ate", "eaten"], "есть", "yemoq", "I eat an apple.", "Я ем яблоко.", "Men olma yeyman.", "verb"),
    ("drink", ["drank", "drunk"], "пить", "ichmoq", "I drink tea.", "Я пью чай.", "Men choy ichaman.", "verb"),
    ("see", ["saw", "seen"], "видеть", "koʻrmoq", "I saw a cat.", "Я увидел кошку.", "Men mushukni koʻrdim.", "verb"),
    ("play", [], "играть", "oʻynamoq", "We play football.", "Мы играем в футбол.", "Biz futbol oʻynaymiz.", "verb"),
    ("read", ["read", "read"], "читать", "oʻqimoq", "I read a book.", "Я читаю книгу.", "Men kitob oʻqiyman.", "verb"),
    ("swim", ["swam", "swum"], "плавать", "suzmoq", "Fish swim.", "Рыбы плавают.", "Baliqlar suzadi.", "verb"),
    ("wake up", ["woke up", "woken up"], "просыпаться", "uygʻonmoq", "I wake up at seven.",
     "Я просыпаюсь в семь.", "Men yettida uygʻonaman.", "verb"),
]


def word_set(set_id: str, *, n: int = 8, **changes: Any) -> dict[str, Any]:
    """Набор слов «глаголы A0» для всех аудиторий (n ≤ 8 слов из WORD_SET_WORDS, больше — повтор с суффиксом)."""
    words = []
    for i in range(n):
        en, forms, ru, uz, ex, ex_ru, ex_uz, pos = WORD_SET_WORDS[i % len(WORD_SET_WORDS)]
        suffix = "" if i < len(WORD_SET_WORDS) else f"-{i}"
        words.append({"word_id": en.replace(" ", "-") + suffix, "en": en if not suffix else f"{en} {i}",
                      "part_of_speech": pos, "forms": list(forms), "gloss": L(ru, uz),
                      "example_en": ex if not suffix else f"{ex[:-1]} {en} {i}.",
                      "example_gloss": L(ex_ru, ex_uz)})
    p: dict[str, Any] = {
        "set_id": set_id, "course_id": "en-core", "title": L("Глаголы: первые слова", "Feʼllar: ilk soʻzlar"),
        "description": L("Самые нужные действия", "Eng kerakli harakatlar"), "category": "pos",
        "part_of_speech": "verb", "topic": None, "level": "A0", "audience": ["kids", "teens", "adults"],
        "icon": "verb", "order": 1, "words": words,
    }
    p.update(changes)
    return p


def module(module_id: str, lesson_ids: list[str]) -> dict[str, Any]:
    p = seed("module", "m1-meet")
    p.update(module_id=module_id, lesson_ids=lesson_ids)
    return p


class Env:
    def __init__(self, settings: Settings, client: httpx.AsyncClient, runtime: Runtime, bus: InMemoryBus,
                 schema: str) -> None:
        self.settings = settings
        self.c = client
        self.runtime = runtime
        self.bus = bus
        self.schema = schema

    # ---------------------------------------------------------------- заголовки

    def h(self, actor: Actor | None = None, issuer: str = "admin-bff", **extra: str) -> dict[str, str]:
        return {**internal_headers(self.settings, issuer=issuer, actor=actor), **extra}

    def svc(self, issuer: str = "telegram-bff", subject: str | None = None, **claims: Any) -> dict[str, str]:
        token = issue_token(self.settings.internal_jwt_secret.get_secret_value(), issuer=issuer,
                            audience=self.settings.service_name, subject=subject, extra=claims or None)
        return {HEADER: token}

    def learner(self, user_id: uuid.UUID | str, **claims: Any) -> dict[str, str]:
        return self.svc("telegram-bff", str(user_id), **claims)

    def memory(self, user_id: uuid.UUID | str | None = None, **claims: Any) -> dict[str, str]:
        """Вызывающий memory (спринт 5): словарь курса, версии, проверки удержания."""
        return self.svc("memory", str(user_id or uuid.uuid4()), **claims)

    def set_today(self, day: date) -> None:
        """«Сегодня» сервиса (11:00 по Ташкенту выбранного дня)."""
        self.runtime.clock = lambda: datetime(day.year, day.month, day.day, 6, 0, tzinfo=UTC)  # type: ignore[attr-defined]

    def scheduler(self, token: str | None = None) -> dict[str, str]:
        return {"Authorization": f"Bearer {token or self.settings.scheduler_token.get_secret_value()}"}

    # ---------------------------------------------------------------- события и БД

    async def flush(self) -> None:
        assert self.runtime.relay is not None
        await self.runtime.relay.drain()

    def events(self, event_type: str) -> list[Envelope]:
        return self.bus.of_type(event_type)

    async def audit(self, action: str) -> list[dict[str, Any]]:
        await self.flush()
        return [e.payload for e in self.events("admin.audit.recorded.v1") if e.payload["action"] == action]

    async def sql(self, query: str, *args: Any) -> list[asyncpg.Record]:
        url = make_url(TEST_ADMIN_URL).set(drivername="postgresql").render_as_string(hide_password=False)
        conn = await asyncpg.connect(url, server_settings={"search_path": self.schema})
        try:
            return await conn.fetch(query, *args)
        finally:
            await conn.close()

    # ---------------------------------------------------------------- контент

    def url(self, kind: str, key: str | None = None, version: int | None = None, action: str | None = None) -> str:
        out = f"/admin/v1/content/{kind}"
        if key is not None:
            out += f"/{key}"
        if version is not None:
            out += f"/versions/{version}"
        if action is not None:
            out += f"/{action}"
        return out

    async def create(self, kind: str, payload: dict[str, Any], actor: Actor = CONTENT_MANAGER,
                     **headers: str) -> httpx.Response:
        return await self.c.post(self.url(kind), json={"payload": payload}, headers=self.h(actor, **headers))

    async def act(self, kind: str, key: str, version: int, action: str, actor: Actor,
                  body: dict[str, Any] | None = None, **headers: str) -> httpx.Response:
        return await self.c.post(self.url(kind, key, version, action), json=body,
                                 headers=self.h(actor, **headers))

    async def submit(self, kind: str, key: str, version: int, actor: Actor = CONTENT_MANAGER) -> httpx.Response:
        return await self.act(kind, key, version, "submit", actor)

    async def approve(self, kind: str, key: str, version: int, actor: Actor = REVIEWER) -> httpx.Response:
        return await self.act(kind, key, version, "review", actor,
                              {"decision": "approve", "note": "Проверено методистом",
                               "locale_checks": {"ru": "checked", "uz": "checked"}})

    async def publish(self, kind: str, key: str, version: int, actor: Actor = PUBLISHER,
                      **headers: str) -> httpx.Response:
        return await self.act(kind, key, version, "publish", actor, {"reason": "Публикация в тесте"}, **headers)

    async def to_approved(self, kind: str, payload: dict[str, Any], *, version: int | None = None,
                          author: Actor = CONTENT_MANAGER) -> int:
        """Черновик (новый ключ или новая версия) → на проверке → одобрен (+ прогон / права). Возвращает версию."""
        key = payload[KEY_FIELDS[kind]]
        if version is None:
            r = await self.create(kind, payload, author)
            assert r.status_code == 201, r.text
            version = int(r.json()["version"])
        if kind == "scenario":
            r = await self.act(kind, key, version, "test-run", author)
            assert r.status_code == 200 and r.json()["ok"], r.text
        if kind == "media_asset":
            r = await self.act(kind, key, version, "rights-approve", RIGHTS, {"note": "Права проверены"})
            assert r.status_code == 200, r.text
        r = await self.submit(kind, key, version, author)
        assert r.status_code == 200, r.text
        r = await self.approve(kind, key, version)
        assert r.status_code == 200, r.text
        return version

    async def published_new(self, kind: str, payload: dict[str, Any], author: Actor = CONTENT_MANAGER) -> int:
        version = await self.to_approved(kind, payload, author=author)
        r = await self.publish(kind, payload[KEY_FIELDS[kind]], version)
        assert r.status_code == 200, r.text
        return version

    async def new_version(self, kind: str, key: str, from_version: int,
                          actor: Actor = CONTENT_MANAGER) -> httpx.Response:
        return await self.c.post(self.url(kind, key) + "/versions", json={"from_version": from_version},
                                 headers=self.h(actor))

    async def put(self, kind: str, key: str, version: int, payload: dict[str, Any], expected_hash: str,
                  actor: Actor = CONTENT_MANAGER) -> httpx.Response:
        return await self.c.put(self.url(kind, key, version), json={"payload": payload,
                                                                    "expected_hash": expected_hash},
                                headers=self.h(actor))

    async def get_version(self, kind: str, key: str, version: int) -> dict[str, Any]:
        r = await self.c.get(self.url(kind, key, version), headers=self.h(READER))
        assert r.status_code == 200, r.text
        return dict(r.json())

    async def edit_published(self, kind: str, key: str, from_version: int, change: dict[str, Any],
                             author: Actor = CONTENT_MANAGER) -> int:
        """Новая версия из опубликованной с правкой полей → одобрена; возвращает её номер."""
        r = await self.new_version(kind, key, from_version, author)
        assert r.status_code == 201, r.text
        v = r.json()
        payload = {**v["payload"], **change}
        r = await self.put(kind, key, v["version"], payload, v["payload_hash"], author)
        assert r.status_code == 200, r.text
        return await self.to_approved(kind, payload, version=v["version"], author=author)


def codes(response: httpx.Response) -> list[str]:
    return [e["code"] for e in response.json()["details"]["errors"]]


def paths(response: httpx.Response, code: str) -> list[str]:
    return [e["path"] for e in response.json()["details"]["errors"] if e["code"] == code]
