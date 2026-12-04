"""Спринт 9, поток T (бэклог QA спринта 3): структура курса для админки одним ответом —
`GET /internal/v1/content/course/{id}/tree` (admin.ts AdminCourseTree): курс → модули → уроки → навыки, последние
версии любого статуса; ссылка без версий в списки не попадает; навыки другого курса — нет."""

from __future__ import annotations

import json

import ts_contract as ts
from catalog_kit import CONTENT_MANAGER, READER, SEED_DIR, seed

URL = "/internal/v1/content/course/{}/tree"


def _seed_list(name: str) -> list[dict]:
    data = json.loads((SEED_DIR / f"{name}.json").read_text(encoding="utf-8"))
    return data if isinstance(data, list) else [data]


async def tree(env, course_id: str = "en-core", expect: int = 200) -> dict:
    r = await env.c.get(URL.format(course_id), headers=env.h(READER))
    assert r.status_code == expect, r.text
    return dict(r.json())


async def test_seed_course_tree_in_course_and_module_order(env) -> None:
    course = seed("course", "en-core")
    t = await tree(env)
    assert t["course"] == {"key": "en-core", "title": course["title"], "latest_version": 1,
                           "latest_status": "published", "published_version": 1,
                           "level_start": course["level_start"], "level_end": course["level_end"],
                           "module_ids": course["module_ids"]}
    modules = {m["module_id"]: m for m in _seed_list("modules")}
    assert [m["key"] for m in t["modules"]] == course["module_ids"]
    for m in t["modules"]:
        src = modules[m["key"]]
        assert (m["title"], m["theme"], m["lesson_ids"]) == (src["title"], src["theme"], src["lesson_ids"])
        assert (m["latest_status"], m["published_version"]) == ("published", 1)
    expected_lessons = [lid for mid in course["module_ids"] for lid in modules[mid]["lesson_ids"]]
    lessons = {x["lesson_id"]: x for x in _seed_list("lessons")}
    assert [x["key"] for x in t["lessons"]] == [lid for lid in expected_lessons if lid in lessons]
    for x in t["lessons"]:
        assert (x["level"], x["kind"], x["title"]) == (lessons[x["key"]]["level"], lessons[x["key"]]["kind"],
                                                      lessons[x["key"]]["title"])
    skills = sorted((s for s in _seed_list("skills") if s["course_id"] == "en-core"), key=lambda s: s["skill_id"])
    assert [s["key"] for s in t["skills"]] == [s["skill_id"] for s in skills]
    for got, src in zip(t["skills"], skills, strict=True):
        assert (got["level"], got["area"], got["prerequisites"]) == (src["level"], src["area"], src["prerequisites"])
    # поля ответа — admin.ts 1:1
    assert set(t) == set(ts.fields("admin.ts", "AdminCourseTree"))
    node = set(ts.fields("admin.ts", "AdminCourseTreeNode"))
    for part, iface in (("modules", "AdminCourseTreeModule"), ("lessons", "AdminCourseTreeLesson"),
                        ("skills", "AdminCourseTreeSkill")):
        assert set(t[part][0]) == node | set(ts.fields("admin.ts", iface)), part
    assert set(t["course"]) == node | set(ts.fields("admin.ts", "AdminCourseTreeCourse"))


async def test_latest_versions_drafts_missing_refs_and_other_courses(env) -> None:
    """Новая версия-черновик курса с новым модулем (черновик) и ссылкой на несуществующий модуль: последняя версия
    курса — черновик; черновик модуля — со статусом и без опубликованной версии; несуществующего модуля нет в списке;
    навык другого курса — не в дереве."""
    r = await env.new_version("course", "en-core", 1)
    assert r.status_code == 201, r.text
    draft = r.json()
    module = {**seed("module", "m1-meet"), "module_id": "m9-new", "lesson_ids": ["l-01-greetings", "l-zz-none"]}
    assert (await env.create("module", module)).status_code == 201
    payload = {**draft["payload"], "module_ids": ["m9-new", *draft["payload"]["module_ids"], "m-missing"]}
    r = await env.put("course", "en-core", draft["version"], payload, draft["payload_hash"])
    assert r.status_code == 200, r.text
    other = {**seed("skill", "en.func.greet"), "skill_id": "en.other.skill", "course_id": "de-core"}
    assert (await env.create("skill", other)).status_code == 201

    t = await tree(env)
    assert t["course"]["latest_status"] == "draft" and t["course"]["latest_version"] == 2
    assert t["course"]["published_version"] == 1
    assert t["course"]["module_ids"][0] == "m9-new" and t["course"]["module_ids"][-1] == "m-missing"
    keys = [m["key"] for m in t["modules"]]
    assert keys[0] == "m9-new" and "m-missing" not in keys
    new = t["modules"][0]
    assert (new["latest_status"], new["published_version"], new["latest_version"]) == ("draft", None, 1)
    assert "l-zz-none" not in [x["key"] for x in t["lessons"]]
    assert [x["key"] for x in t["lessons"]].count("l-01-greetings") == 1  # урок в двух модулях — один раз
    assert "en.other.skill" not in [s["key"] for s in t["skills"]]


async def test_not_found_and_validation(env) -> None:
    body = await tree(env, "no-such-course", expect=404)
    assert body["code"] == "CONTENT_NOT_FOUND"
    for bad in ("EN-CORE", "x"):
        r = await env.c.get(URL.format(bad), headers=env.h(CONTENT_MANAGER))
        assert r.status_code == 422, bad
