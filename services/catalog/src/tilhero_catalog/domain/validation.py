"""Проверка тел версий контента (INTERNAL_API §1.2, AT-27/28/29). Чистые функции без БД.

Уровни:
1. **Схема** вида (`content.py`, pydantic 1:1 с content.ts) — при создании и правке черновика; ошибка → 422
   CONTENT_INVALID c кодом SCHEMA_INVALID.
2. **Бизнес-правила** — при отправке на проверку (`mode="submit"`) и при публикации/откате/сухой проверке
   (`mode="publish"`). Коды: LOCALE_MISSING, LOCALE_SCRIPT, LOCALE_NOT_CHECKED, UNKNOWN_REF, REF_MISMATCH, PREREQ_CYCLE,
   NO_CONTROL_ITEMS, STAGES_INVALID, RUBRIC_WEIGHTS, RUBRIC_BANDS, RUBRIC_MISMATCH, SCENARIO_TEST_FAILED, коды графа
   сценария (UNREACHABLE_NODE, DEAD_END, …), END_HAS_TRANSITIONS, RIGHTS_REQUIRED, EXTERNAL_SOURCE_DISABLED,
   TRANSCRIPT_INVALID, MEDIA_TOO_LONG, MEDIA_TOO_SHORT, EMBED_INVALID, AUDIENCE_EMPTY, KIDS_CONTENT,
   COUNT_OUT_OF_RANGE, DUPLICATE_ID, VALUE_REQUIRED, ANSWER_INVALID, LEVEL_RANGE; тексты для чтения (спринт 5) —
   ещё READING_WORDS (60..250 слов), SENTENCE_TOO_LONG (> 30 слов), GLOSSARY_NOT_IN_TEXT, TEXT_TOO_LONG; наборы слов
   (спринт 9, INTERNAL_API §1.1) — WORDS_COUNT (8..30 слов), WORD_DUPLICATE (word_id или en без учёта регистра),
   EXAMPLE_NO_WORD (пример без слова и его форм по границе слова), CATEGORY_MISMATCH (category ↔ part_of_speech /
   topic), POS_MISMATCH (часть речи слова ≠ части речи набора pos), FORMS_INVALID (> 4 форм, пустая форма; в наборе
   неправильных глаголов — ровно [V2, V3]), TEXT_TOO_LONG (название ≤ 40, описание ≤ 160, перевод ≤ 80, перевод
   примера ≤ 200), LOCALE_SCRIPT (EN-текст кириллицей), KIDS_CONTENT (детский набор с темой стоп-списка),
   а также общие LOCALE_MISSING, AUDIENCE_EMPTY, DUPLICATE_ID (аудитория), VALUE_REQUIRED, UNKNOWN_REF (курс).

Спринт 10 — китайский (INTERNAL_API спринта 10 §1.3). Целевой язык: курс — по `pair_id`, урок, набор слов, навык и
модуль — по паре своего курса, сценарий — по `pair_id` (нет — ru-en); язык пары — `pair.target` (справочник catalog).
Для `en` проверки прежние. Для `zh` текст на изучаемом языке (`en`, `*_en`) проверяется так:
- HANZI_SCRIPT — без иероглифов или с латиницей/кириллицей (цифры можно);
- PINYIN_MISSING / PINYIN_FORMAT / PINYIN_MISMATCH — пиньинь у каждого такого текста (у вариантов и образцов реплик —
  по одному на элемент), по формату §0, слогов столько же, сколько иероглифов (domain/pinyin.py);
- TOKENS_MISSING / TOKENS_MISMATCH — разбиение примеров (Example, KeyWord.example_*, WordSetWord.example_*), склейка
  без пробелов = текст;
- EXAMPLE_NO_WORD — подстрокой (у ключевых слов урока — тоже); FORMS_INVALID — у слова zh форм нет; набор с иконкой
  irregular — CATEGORY_MISMATCH; LOCALE_SCRIPT для изучаемого языка не применяется (его заменяет HANZI_SCRIPT);
- сверх контракта: ITEM_TYPE_NOT_ALLOWED — контрольные задания только single_choice, translate_choice, order_words
  (К8: без ввода текста); VOICE_MISMATCH — голос персонажа не языка пары сценария (en-* / zh-*); REF_MISMATCH — урок
  ссылается на сценарий другой пары; LEVEL_RANGE — подпись уровня вне полос курса.
PINYIN_SUSPECT — **предупреждение** (`check(...)` → warnings), публикацию не блокирует: слог или тон расходится со
словарём pypinyin.

Спринт 11 — узбекский (INTERNAL_API спринта 11 §3.3, §3.4). Правила текста — только общий модуль `tilhero_common.uz`
(своих копий правил апострофов здесь нет).
- **Локали контента** (К5, §3.3): Localized контента курса пары (курс, модуль, урок, навык, набор слов — по паре курса,
  сценарий — по `pair_id`) проверяются по `pair.ui_locales`: LOCALE_MISSING, LOCALE_SCRIPT и LOCALE_NOT_CHECKED —
  только по ним; текст в локали вне списка — LOCALE_NOT_ALLOWED (ru-uz: поле UZ пустое). Отметка локали вне пары не
  требуется: `locale_state` ставит ей `checked` (система). Рубрики, медиа, тексты для чтения — RU+UZ, как раньше.
- **Текст изучаемого языка uz** (`en`, `*_en`, варианты и ответы заданий, имя персонажа, формы слова набора):
  UZ_SCRIPT (`script_issue`: кириллица, иероглифы, чужие буквы; вместо LOCALE_SCRIPT «EN-текст кириллицей»),
  UZ_APOSTROPHE (`apostrophe_issues`: не-канонический знак, ʻ не после o/g); предупреждения UZ_SCRIPT_SUSPECT
  (`script_suspect`: c не в ch, буква w) и UZ_APOSTROPHE_SUSPECT (ʼ после o/g вне исключений).
- EXAMPLE_NO_WORD у ключевых слов урока и слов набора — с учётом аффиксов (`contains_word`, К3); формы слова набора —
  его `forms`, у ключевого слова урока (у KeyWord форм нет) — `forms` того же слова в наборах курса (решение
  координатора: формы глаголов с короткой основой de-, ye-, et- даёт контент); VOICE_MISMATCH — голос не uz-*;
  FORMS_INVALID — форма не uz-текст; набор irregular — CATEGORY_MISMATCH (как zh). ITEM_TYPE_NOT_ALLOWED к uz не
  применяется (все четыре типа заданий, К4).

Ссылки:
- «вниз» (зависимости: курс → модули → уроки → навыки/сценарий/рубрика, навык → предпосылки, упражнение → медиа) —
  при отправке ключ должен существовать (любая версия), при публикации — быть опубликованным;
- «вверх» (на контейнер: навык/модуль/урок → курс, урок → модуль) — только существование: иначе курс и модули
  нельзя было бы опубликовать (курс ждёт модули, модули — курс).
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Final, Literal

from pydantic import BaseModel, ValidationError

from tilhero_catalog.content import (
    BANDS,
    KEY_FIELDS,
    PAYLOAD_MODELS,
    STAGE_ORDER,
    Localized,
)
from tilhero_catalog.domain import pinyin as pinyin_rules
from tilhero_catalog.domain.scenario_test import run_test
from tilhero_catalog.domain.text import (
    Lang,
    contains,
    form_key,
    has_hanzi,
    join_tokens,
    split_alternatives,
    without_spaces,
    word_count,
)
from tilhero_common import uz as uz_text

Mode = Literal["submit", "publish"]
Ref = tuple[str, str]

LOCALES: Final = ("ru", "uz")
# спринт 11 (§0): справочник пар без строки пары — для пары с изучаемым uz локали контента только ru
UZ_TARGET_LOCALES: Final = ("ru",)
_CYRILLIC: Final = re.compile("[Ѐ-ӿ]")
# oʻ / gʻ — U+02BB, а не апостроф; исключение — английское o'clock внутри узбекского текста (ревью M9-4: пишется
# ASCII ' или ’, как в ключах заданий; U+02BC в нём ученик перепишет и получит «неверно»)
_BAD_OKINA: Final = re.compile(r"[oOgG]['‘’`](?!clock\b)")
_EXTERNAL_ORIGINS: Final = ("licensed", "platform_embed")
_LINK: Final = re.compile(r"(https?://|www\.|\b[a-z0-9-]+\.(com|ru|uz|org|net|io|me)\b)", re.IGNORECASE)
# поля, которые ученик не видит (номер договора и т. п.): ссылки в них детям не показываются
_HIDDEN_FROM_LEARNER: Final = ("payload.rights.license_ref",)
_LICENSES_BY_ORIGIN: Final[dict[str, tuple[str, ...]]] = {
    "own_recording": ("own",),
    "public_domain": ("public_domain", "cc0"),
    "open_license": ("cc0", "cc_by", "cc_by_sa"),
    "licensed": ("contract",),
    "platform_embed": ("contract",),
}
MEDIA_MIN_S, MEDIA_MAX_S = 5, 90
# тексты для чтения (INTERNAL_API §2.1, content.ts ReadingPayload)
READING_WORDS_MIN, READING_WORDS_MAX = 60, 250
SENTENCE_WORDS_MAX = 30
READING_GLOSS_MAX, READING_NOTE_MAX = 80, 160
# наборы слов (INTERNAL_API спринта 9 §1.1, content.ts WordSetPayload)
WORD_SET_WORDS_MIN, WORD_SET_WORDS_MAX = 8, 30
WORD_FORMS_MAX = 4
WORD_SET_TITLE_MAX, WORD_SET_DESCRIPTION_MAX = 40, 160
WORD_GLOSS_MAX, WORD_EXAMPLE_GLOSS_MAX = 80, 200
IRREGULAR_ICON: Final = "irregular"  # набор неправильных глаголов: у каждого слова forms = [V2, V3]
# темы не для детей (стоп-список, как KIDS_CONTENT сценариев и медиа): детский набор с такой темой не публикуется
KIDS_STOP_TOPICS: Final = frozenset({"work", "interview"})
# спринт 10: пара по умолчанию (сценарий без pair_id) и китайский
DEFAULT_PAIR: Final = "ru-en"
ZH_ITEM_TYPES: Final = ("single_choice", "translate_choice", "order_words")  # К8: без ввода текста
_LATIN_OR_CYRILLIC: Final = re.compile("[A-Za-zЀ-ӿ]")
VOICE_PREFIX: Final[dict[str, str]] = {"en": "en-", "zh": "zh-", "uz": "uz-"}
LANG_LABELS: Final[dict[str, str]] = {"en": "EN", "zh": "ZH", "uz": "UZ"}
# спринт 11: сообщения проверок узбекского текста (коды — content.ts / admin.ts «Спринт 11»)
UZ_SCRIPT_MESSAGES: Final[dict[str, str]] = {
    "cyrillic": "Узбекский текст — только латиницей, без кириллицы",
    "hanzi": "В узбекском тексте не бывает иероглифов",
    "foreign_letter": "Буквы вне узбекской латиницы (ş, ğ, ç, ö, ü, ı и другие с диакритикой): oʻ и gʻ пишутся с ʻ",
}
UZ_APOSTROPHE_MESSAGES: Final[dict[str, str]] = {
    "non_canonical": "Апостроф не по канону: oʻ, gʻ — ʻ (U+02BB), тутук — ʼ (U+02BC) — «Привести апострофы»",
    "okina_position": "ʻ (U+02BB) ставится только после o и g; тутук после других букв — ʼ (U+02BC)",
}
UZ_SUSPECT_MESSAGES: Final[dict[str, str]] = {
    "c_not_ch": "Буква c в узбекском — только в ch (кроме имён и брендов): проверьте написание",
    "letter_w": "Буквы w в узбекском нет (кроме имён и брендов): проверьте написание",
    "tutuk_after_og": "ʼ после o/g — обычно это oʻ/gʻ (ʻ U+02BB); тутук после o — в moʼjiza, moʼtadil, moʼmin…",
}


def uz_text_issues(text: str) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """Спринт 11 (§3.4): (ошибки, предупреждения) узбекского текста — пары (код, сообщение) по tilhero_common.uz:
    UZ_SCRIPT, UZ_APOSTROPHE; UZ_SCRIPT_SUSPECT, UZ_APOSTROPHE_SUSPECT. Пустой текст — без замечаний."""
    errors: list[tuple[str, str]] = []
    warnings: list[tuple[str, str]] = []
    if not text.strip():
        return errors, warnings
    script = uz_text.script_issue(text)
    if script is not None:
        errors.append(("UZ_SCRIPT", UZ_SCRIPT_MESSAGES[script]))
    apostrophes = uz_text.apostrophe_issues(text)
    if apostrophes.errors:
        errors.append(("UZ_APOSTROPHE", "; ".join(UZ_APOSTROPHE_MESSAGES[e] for e in apostrophes.errors)))
    suspect = uz_text.script_suspect(text)
    if suspect is not None:
        warnings.append(("UZ_SCRIPT_SUSPECT", UZ_SUSPECT_MESSAGES[suspect]))
    if apostrophes.warnings:
        warnings.append(("UZ_APOSTROPHE_SUSPECT", UZ_SUSPECT_MESSAGES[apostrophes.warnings[0]]))
    return errors, warnings


def locale_not_allowed_message(pair_id: str | None, locale: str, allowed: tuple[str, ...]) -> str:
    """LOCALE_NOT_ALLOWED (К5, §3.3)."""
    names = {"ru": ("русском", "русский"), "uz": ("узбекском", "узбекский")}
    only = " и ".join(names.get(a, (a.upper(), a.upper()))[0] for a in allowed)
    target = names.get(locale, (locale.upper(), locale.upper()))[1]
    return (f"Для пары {pair_id or '—'} тексты ученику — только на {only}: перевод на {target} выдаёт ответ (К5). "
            f"Очистите поле {locale.upper()}")


@dataclass(frozen=True)
class Issue:
    path: str
    code: str
    message: str

    def as_dict(self) -> dict[str, str]:
        return {"path": self.path, "code": self.code, "message": self.message}


@dataclass
class RefContext:
    """Что видит проверка: последние версии ключей (любой статус) и опубликованные, пары, аудио, мета версии."""

    mode: Mode
    today: date
    external_sources: bool = False
    existing: dict[Ref, dict[str, Any]] = field(default_factory=dict)
    published: dict[Ref, dict[str, Any]] = field(default_factory=dict)
    pairs: set[str] = field(default_factory=set)
    # спринт 10: пара → изучаемый язык (нет в справочнике — по коду пары: ru-zh → zh)
    pair_targets: dict[str, str] = field(default_factory=dict)
    # спринт 11 (§3.3): пара → локали контента (ui_locales); нет в справочнике — uz: ru, остальные: ru, uz
    pair_locales: dict[str, list[str]] = field(default_factory=dict)
    blobs: set[str] = field(default_factory=set)
    # только mode=publish: мета проверяемой версии
    locale_checks: dict[str, str] | None = None
    rights_approved: bool = False
    test_run_ok: bool = False
    _word_forms: dict[tuple[str, str], tuple[str, ...]] | None = field(default=None, init=False, repr=False)

    def down(self, kind: str, key: str) -> dict[str, Any] | None:
        """Зависимость: при публикации — только опубликованная версия, при отправке — любая последняя."""
        return (self.published if self.mode == "publish" else self.existing).get((kind, key))

    def up(self, kind: str, key: str) -> dict[str, Any] | None:
        """Контейнер: достаточно существования (последняя версия), иначе — опубликованная."""
        return self.existing.get((kind, key)) or self.published.get((kind, key))

    def target_of(self, pair_id: str | None) -> Lang:
        """Изучаемый язык пары: zh, uz или en (остальные языки — по правилам en)."""
        if not pair_id:
            return "en"
        target = self.pair_targets.get(pair_id) or pair_id.rsplit("-", 1)[-1]
        return "zh" if target == "zh" else "uz" if target == "uz" else "en"

    def locales_of(self, pair_id: str | None) -> tuple[str, ...]:
        """Спринт 11 (К5, §3.3): локали текстов контента пары — ui_locales справочника в порядке ru, uz; пары нет в
        справочнике — для изучаемого uz только ru, иначе ru и uz."""
        if not pair_id:
            return LOCALES
        known = self.pair_locales.get(pair_id)
        if known is not None:
            return tuple(lang for lang in LOCALES if lang in known) or LOCALES
        return UZ_TARGET_LOCALES if self.target_of(pair_id) == "uz" else LOCALES

    def word_forms(self, course_id: str, word: str) -> tuple[str, ...]:
        """Спринт 11: формы слова (`forms`) из наборов слов курса (последние и опубликованные версии в контексте) —
        для ключевого слова урока uz (у KeyWord своих форм нет). Слово сравнивается по ключу uz_key."""
        if self._word_forms is None:
            found: dict[tuple[str, str], list[str]] = {}
            for source in (self.published, self.existing):
                for (kind, _), payload in source.items():
                    if kind != "word_set":
                        continue
                    for w in payload.get("words") or []:
                        if not isinstance(w, dict) or not isinstance(w.get("en"), str):
                            continue
                        forms = found.setdefault((str(payload.get("course_id")), uz_text.uz_key(w["en"])), [])
                        for f in w.get("forms") or []:
                            if isinstance(f, str) and f not in forms:
                                forms.append(f)
            self._word_forms = {k: tuple(v) for k, v in found.items()}
        return self._word_forms.get((course_id, uz_text.uz_key(word)), ())


def content_pair(kind: str, p: dict[str, Any], ctx: RefContext) -> str | None:
    """Пара контента: курс — его pair_id; урок, набор слов, навык, модуль — пара курса; сценарий — pair_id (нет —
    ru-en); рубрика, медиа, чтение — без пары (None)."""
    if kind in ("course", "scenario"):
        return str(p.get("pair_id") or DEFAULT_PAIR)
    if kind in ("lesson", "word_set", "skill", "module"):
        course = ctx.up("course", str(p.get("course_id") or ""))
        pair = course.get("pair_id") if course else None
        return str(pair) if pair else None
    return None


def target_language(kind: str, p: dict[str, Any], ctx: RefContext) -> Lang:
    """Целевой язык тела (INTERNAL_API спринта 10 §1.3): курс — его пара; урок, набор слов, навык, модуль — пара курса;
    сценарий — pair_id (нет — ru-en); чтение и медиа — английский."""
    if kind in ("course", "lesson", "word_set", "skill", "module", "scenario"):
        return ctx.target_of(content_pair(kind, p, ctx))
    return "en"


def content_locales(kind: str, p: dict[str, Any], ctx: RefContext) -> tuple[str, ...]:
    """Спринт 11 (§3.3): локали текстов ученику в теле — по паре контента (без пары — ru, uz)."""
    return ctx.locales_of(content_pair(kind, p, ctx))


# ---------------------------------------------------------------- ссылки тела (для загрузки контекста)


def refs_of(kind: str, p: dict[str, Any]) -> set[Ref]:
    """Ключи, на которые ссылается тело (вверх и вниз) — их версии загружает слой БД перед проверкой."""
    refs: set[Ref] = set()

    def add(k: str, key: Any) -> None:
        if isinstance(key, str) and key:
            refs.add((k, key))

    if kind == "course":
        for m in p.get("module_ids") or []:
            add("module", m)
    elif kind == "skill":
        add("course", p.get("course_id"))
        add("rubric", p.get("rubric_id"))
        for s in p.get("prerequisites") or []:
            add("skill", s)
    elif kind == "module":
        add("course", p.get("course_id"))
        for les in p.get("lesson_ids") or []:
            add("lesson", les)
    elif kind == "lesson":
        add("course", p.get("course_id"))
        add("module", p.get("module_id"))
        add("scenario", p.get("scenario_id"))
        add("rubric", p.get("rubric_id"))
        for s in [p.get("primary_skill_id"), *(p.get("secondary_skill_ids") or []),
                  *(p.get("prerequisite_skill_ids") or [])]:
            add("skill", s)
        for item in p.get("control_items") or []:
            if isinstance(item, dict):
                add("skill", item.get("skill_id"))
    elif kind == "scenario":
        add("rubric", p.get("rubric_id"))
        for s in p.get("skill_ids") or []:
            add("skill", s)
    elif kind == "media_asset":
        for s in p.get("skill_ids") or []:
            add("skill", s)
    elif kind == "media_exercise":
        add("media_asset", p.get("asset_id"))
        add("skill", p.get("skill_id"))
        add("rubric", p.get("rubric_id"))
    elif kind == "reading":
        for s in p.get("skill_ids") or []:
            add("skill", s)
    elif kind == "word_set":
        add("course", p.get("course_id"))
    return refs


DOWN_REFS: Final[dict[str, tuple[str, ...]]] = {
    "course": ("module",),
    "module": ("lesson",),
    "lesson": ("skill", "scenario", "rubric"),
    "skill": ("skill", "rubric"),
    "scenario": ("skill", "rubric"),
    "media_asset": ("skill",),
    "media_exercise": ("media_asset", "skill", "rubric"),
    "reading": ("skill",),
}


def down_refs_of(kind: str, p: dict[str, Any]) -> set[Ref]:
    """Только зависимости (без контейнеров): по ним считается CONTENT_IN_USE при снятии с публикации."""
    allowed = DOWN_REFS.get(kind, ())
    return {r for r in refs_of(kind, p) if r[0] in allowed}


# ---------------------------------------------------------------- схема


def _loc_path(loc: tuple[Any, ...]) -> str:
    out = "payload"
    for part in loc:
        out += f"[{part}]" if isinstance(part, int) else f".{part}"
    return out


def parse_schema(kind: str, payload: Any) -> tuple[BaseModel | None, list[Issue]]:
    model = PAYLOAD_MODELS[kind]
    try:
        return model.model_validate(payload), []
    except ValidationError as exc:
        issues = [Issue(_loc_path(tuple(e["loc"])), "SCHEMA_INVALID", str(e["msg"]))
                  for e in exc.errors()[:50]]
        return None, issues


def normalized(model: BaseModel) -> dict[str, Any]:
    return model.model_dump(mode="json")


# ---------------------------------------------------------------- локализации


def _walk_localized(value: Any, path: str) -> Iterator[tuple[str, Localized]]:
    if isinstance(value, Localized):
        yield path, value
    elif isinstance(value, BaseModel):
        for name in type(value).model_fields:
            yield from _walk_localized(getattr(value, name), f"{path}.{name}")
    elif isinstance(value, list):
        for i, item in enumerate(value):
            yield from _walk_localized(item, f"{path}[{i}]")
    elif isinstance(value, dict):
        for k, item in value.items():
            yield from _walk_localized(item, f"{path}.{k}")


def locale_issues(model: BaseModel, locales: tuple[str, ...] = LOCALES, pair_id: str | None = None) -> list[Issue]:
    """LOCALE_MISSING / LOCALE_SCRIPT — по локалям контента пары; спринт 11 (К5): текст в локали вне них —
    LOCALE_NOT_ALLOWED (ru-uz: поле UZ — пустое)."""
    issues: list[Issue] = []
    for path, loc in _walk_localized(model, "payload"):
        for lang in LOCALES:
            text = getattr(loc, lang)
            if lang not in locales:
                if text.strip():
                    issues.append(Issue(f"{path}.{lang}", "LOCALE_NOT_ALLOWED",
                                        locale_not_allowed_message(pair_id, lang, locales)))
            elif not text.strip():
                issues.append(Issue(f"{path}.{lang}", "LOCALE_MISSING", f"Пустой текст на {lang.upper()}"))
        if "uz" not in locales:
            continue
        if _CYRILLIC.search(loc.uz):
            issues.append(Issue(f"{path}.uz", "LOCALE_SCRIPT", "Узбекский текст — только латиницей"))
        elif _BAD_OKINA.search(loc.uz):
            issues.append(Issue(f"{path}.uz", "LOCALE_SCRIPT", "oʻ и gʻ пишутся с ʻ (U+02BB), а не с апострофом"))
    return issues


def locale_state(model: BaseModel, locales: tuple[str, ...] = LOCALES) -> dict[str, str]:
    """Отметки локализаций черновика: missing — есть пустой текст на языке, иначе draft (ждёт проверки). Спринт 11
    (§3.3): локаль вне локалей контента пары проверки сотрудником не ждёт — `checked` (ставит система)."""
    state = {lang: "draft" if lang in locales else "checked" for lang in LOCALES}
    for _, loc in _walk_localized(model, "payload"):
        for lang in locales:
            if lang in state and not getattr(loc, lang).strip():
                state[lang] = "missing"
    return state


# ---------------------------------------------------------------- правила по видам


class _Checker:
    def __init__(self, kind: str, p: dict[str, Any], ctx: RefContext) -> None:
        self.kind = kind
        self.p = p
        self.ctx = ctx
        self.issues: list[Issue] = []
        self.warnings: list[Issue] = []
        self.lang: Lang = target_language(kind, p, ctx)
        self.label = LANG_LABELS[self.lang]  # подпись изучаемого языка в сообщениях

    def add(self, path: str, code: str, message: str) -> None:
        self.issues.append(Issue(path, code, message))

    def warn(self, path: str, code: str, message: str) -> None:
        self.warnings.append(Issue(path, code, message))

    # -------------------------------------------------------------- спринт 11: текст на узбекском (§3.4)

    def uz(self, path: str, text: str) -> None:
        """UZ_SCRIPT / UZ_APOSTROPHE и предупреждения UZ_SCRIPT_SUSPECT / UZ_APOSTROPHE_SUSPECT."""
        errors, warnings = uz_text_issues(text)
        for code, message in errors:
            self.add(path, code, message)
        for code, message in warnings:
            self.warn(path, code, message)

    def uz_has_word(self, path: str, word: str, example: str, forms: tuple[str, ...] | list[str] = ()) -> None:
        """EXAMPLE_NO_WORD для uz — слово (варианты через « / ») или его формы с учётом аффиксов (К3)."""
        if not example.strip() or not form_key(word, "uz"):
            return
        if not uz_text.contains_word(example, word, forms):
            self.add(path, "EXAMPLE_NO_WORD", f"В примере нет слова «{word}» или его формы (с учётом аффиксов)")

    # -------------------------------------------------------------- спринт 10: текст на китайском (§1.3)

    def hanzi(self, path: str, text: str) -> None:
        """HANZI_SCRIPT: текст изучаемого языка zh — иероглифами, без латиницы и кириллицы (цифры можно)."""
        if not text.strip():
            return
        if not has_hanzi(text):
            self.add(path, "HANZI_SCRIPT", "Текст на китайском — иероглифами (упрощёнными)")
        elif _LATIN_OR_CYRILLIC.search(text):
            self.add(path, "HANZI_SCRIPT", "В китайском тексте не бывает латиницы и кириллицы — пиньинь в своём поле")

    def pinyin(self, path: str, text: str, value: str | None) -> None:
        """PINYIN_MISSING / PINYIN_FORMAT / PINYIN_MISMATCH и предупреждение PINYIN_SUSPECT."""
        if not text.strip():
            return
        if value is None or not value.strip():
            self.add(path, "PINYIN_MISSING", "Нужен пиньинь (тоновыми знаками)")
            return
        problem = pinyin_rules.problem(value)
        if problem is not None:
            self.add(path, "PINYIN_FORMAT", problem)
            return
        texts, values = split_alternatives(text), split_alternatives(value)
        pairs = list(zip(texts, values, strict=True)) if len(texts) == len(values) > 1 else [(text, value)]
        for t, v in pairs:
            mismatch = pinyin_rules.count_problem(t, v)
            if mismatch is not None:
                self.add(path, "PINYIN_MISMATCH", f"«{t}»: {mismatch}")
                return
        suspects = [s for t, v in pairs for s in pinyin_rules.suspects(t, v)]
        if suspects:
            self.warn(path, "PINYIN_SUSPECT", "Проверьте тоны и слоги: " + "; ".join(suspects[:5]))

    def pinyin_list(self, path: str, texts: list[str], values: list[str] | None, what: str) -> None:
        """Пиньинь списка (варианты, образцы реплик): по одному на элемент."""
        if not any(t.strip() for t in texts):
            return
        if values is None or len(values) != len(texts):
            self.add(path, "PINYIN_MISSING", f"Нужен пиньинь для каждого элемента: {what} — {len(texts)}, "
                                             f"пиньиня — {len(values or [])}")
            return
        for j, (t, v) in enumerate(zip(texts, values, strict=True)):
            self.pinyin(f"{path}[{j}]", t, v)

    def zh_text(self, path: str, pinyin_path: str, text: str, value: str | None) -> None:
        self.hanzi(path, text)
        self.pinyin(pinyin_path, text, value)

    def tokens(self, path: str, text: str, value: list[str] | None) -> None:
        """TOKENS_MISSING / TOKENS_MISMATCH: разбиение примера, склейка без пробелов = текст (К2)."""
        if not text.strip():
            return
        if not value:
            self.add(path, "TOKENS_MISSING", "Нужно разбиение примера на слова (tokens)")
            return
        if any(not t.strip() or without_spaces(t) != t for t in value):
            self.add(path, "TOKENS_MISMATCH", "Слово разбиения — непустое и без пробелов")
            return
        if join_tokens(value) != without_spaces(text):
            self.add(path, "TOKENS_MISMATCH", f"Склейка слов «{join_tokens(value)}» не совпадает с текстом")

    def example_has_word(self, path: str, word: str, example: str) -> None:
        """EXAMPLE_NO_WORD для zh — подстрокой (вариант через « / » — любой)."""
        if not example.strip() or not form_key(word, "zh"):
            return
        if not any(contains(example, alt, "zh") for alt in split_alternatives(word)):
            self.add(path, "EXAMPLE_NO_WORD", f"В примере нет слова «{word}»")

    def count(self, path: str, items: list[Any], lo: int, hi: int | None, what: str) -> None:
        n = len(items)
        if n < lo or (hi is not None and n > hi):
            rng = f"{lo}..{hi}" if hi is not None else f"не меньше {lo}"
            self.add(path, "COUNT_OUT_OF_RANGE", f"{what}: {n}, нужно {rng}")

    def unique(self, path: str, values: list[Any], what: str) -> None:
        seen: set[Any] = set()
        for i, v in enumerate(values):
            if v in seen:
                self.add(f"{path}[{i}]", "DUPLICATE_ID", f"{what} «{v}» повторяется")
            seen.add(v)

    def required(self, path: str, value: str | None, what: str) -> None:
        if value is None or not value.strip():
            self.add(path, "VALUE_REQUIRED", f"Заполните: {what}")

    def ref_down(self, path: str, kind: str, key: str | None) -> dict[str, Any] | None:
        if key is None:
            return None
        found = self.ctx.down(kind, key)
        if found is None:
            state = "не опубликован" if self.ctx.mode == "publish" else "не существует"
            self.add(path, "UNKNOWN_REF", f"{kind} «{key}» {state}")
        return found

    def ref_up(self, path: str, kind: str, key: str) -> dict[str, Any] | None:
        found = self.ctx.up(kind, key)
        if found is None:
            self.add(path, "UNKNOWN_REF", f"{kind} «{key}» не существует")
        return found

    def audience(self) -> None:
        if not self.p.get("audience"):
            self.add("payload.audience", "AUDIENCE_EMPTY", "Укажите аудиторию: kids, teens или adults")

    def rubric_for(self, path: str, rubric_id: str | None, target: str) -> None:
        rubric = self.ref_down(path, "rubric", rubric_id)
        if rubric is not None and target not in (rubric.get("applies_to") or []):
            self.add(path, "RUBRIC_MISMATCH", f"Рубрика «{rubric_id}» не применяется к {target}")

    def skill_in_course(self, path: str, skill_id: str, course_id: str) -> None:
        skill = self.ref_down(path, "skill", skill_id)
        if skill is not None and skill.get("course_id") != course_id:
            self.add(path, "REF_MISMATCH", f"Навык «{skill_id}» из другого курса")

    # -------------------------------------------------------------- виды

    def course(self) -> None:
        p = self.p
        self.count("payload.module_ids", p["module_ids"], 1, None, "Модулей")
        self.unique("payload.module_ids", p["module_ids"], "Модуль")
        if BANDS.index(p["level_start"]) > BANDS.index(p["level_end"]):
            self.add("payload.level_end", "LEVEL_RANGE", "Конечный уровень ниже начального")
        if p["pair_id"] not in self.ctx.pairs:
            self.add("payload.pair_id", "UNKNOWN_REF", f"Языковая пара «{p['pair_id']}» не существует")
        labels = p.get("level_labels") or {}
        lo, hi = BANDS.index(p["level_start"]), BANDS.index(p["level_end"])
        for band in labels:
            if not lo <= BANDS.index(band) <= hi:
                self.add(f"payload.level_labels.{band}", "LEVEL_RANGE",
                         f"Подпись уровня {band} — вне уровней курса {p['level_start']}–{p['level_end']}")
        for i, module_id in enumerate(p["module_ids"]):
            module = self.ref_down(f"payload.module_ids[{i}]", "module", module_id)
            if module is not None and module.get("course_id") != p["course_id"]:
                self.add(f"payload.module_ids[{i}]", "REF_MISMATCH", f"Модуль «{module_id}» из другого курса")

    def skill(self) -> None:
        p = self.p
        self.ref_up("payload.course_id", "course", p["course_id"])
        self.unique("payload.prerequisites", p["prerequisites"], "Предпосылка")
        for i, pre in enumerate(p["prerequisites"]):
            path = f"payload.prerequisites[{i}]"
            if pre == p["skill_id"]:
                self.add(path, "PREREQ_CYCLE", "Навык не может быть предпосылкой самого себя")
                continue
            self.skill_in_course(path, pre, p["course_id"])
        if p["rubric_id"] is not None:
            self.ref_down("payload.rubric_id", "rubric", p["rubric_id"])
        self.unique("payload.diagnostic_tags", p["diagnostic_tags"], "Тег")
        cycle = self._prereq_cycle()
        if cycle:
            self.add("payload.prerequisites", "PREREQ_CYCLE", "Цикл предпосылок: " + " → ".join(cycle))

    def _prereq_cycle(self) -> list[str] | None:
        source = self.ctx.published if self.ctx.mode == "publish" else self.ctx.existing
        graph: dict[str, list[str]] = {
            key: [str(x) for x in payload.get("prerequisites") or []]
            for (kind, key), payload in source.items() if kind == "skill"
        }
        me = self.p["skill_id"]
        graph[me] = [x for x in self.p["prerequisites"] if x != me]
        # путь от предпосылок обратно к себе
        stack: list[tuple[str, list[str]]] = [(x, [me, x]) for x in graph[me]]
        seen: set[str] = set()
        while stack:
            node, path = stack.pop()
            if node == me:
                return path
            if node in seen:
                continue
            seen.add(node)
            for nxt in graph.get(node, []):
                stack.append((nxt, [*path, nxt]))
        return None

    def module(self) -> None:
        p = self.p
        self.ref_up("payload.course_id", "course", p["course_id"])
        self.count("payload.lesson_ids", p["lesson_ids"], 1, None, "Уроков")
        self.unique("payload.lesson_ids", p["lesson_ids"], "Урок")
        for i, lesson_id in enumerate(p["lesson_ids"]):
            lesson = self.ref_down(f"payload.lesson_ids[{i}]", "lesson", lesson_id)
            if lesson is not None and (lesson.get("module_id") != p["module_id"]
                                       or lesson.get("course_id") != p["course_id"]):
                self.add(f"payload.lesson_ids[{i}]", "REF_MISMATCH",
                         f"Урок «{lesson_id}» относится к другому модулю или курсу")

    def lesson(self) -> None:
        p = self.p
        course_id = p["course_id"]
        self.ref_up("payload.course_id", "course", course_id)
        module = self.ref_up("payload.module_id", "module", p["module_id"])
        if module is not None and module.get("course_id") != course_id:
            self.add("payload.module_id", "REF_MISMATCH", "Модуль из другого курса")
        self.audience()
        self.skill_in_course("payload.primary_skill_id", p["primary_skill_id"], course_id)
        self.count("payload.secondary_skill_ids", p["secondary_skill_ids"], 0, 3, "Дополнительных навыков")
        self.unique("payload.secondary_skill_ids", p["secondary_skill_ids"], "Навык")
        for i, s in enumerate(p["secondary_skill_ids"]):
            if s == p["primary_skill_id"]:
                self.add(f"payload.secondary_skill_ids[{i}]", "DUPLICATE_ID", "Основной навык не дублируется")
            else:
                self.skill_in_course(f"payload.secondary_skill_ids[{i}]", s, course_id)
        self.unique("payload.prerequisite_skill_ids", p["prerequisite_skill_ids"], "Навык")
        for i, s in enumerate(p["prerequisite_skill_ids"]):
            self.skill_in_course(f"payload.prerequisite_skill_ids[{i}]", s, course_id)
        self._stages()
        self.count("payload.key_words", p["key_words"], 4, 12, "Опорных слов")
        for i, kw in enumerate(p["key_words"]):
            self.required(f"payload.key_words[{i}].en", kw["en"], f"слово ({self.label})")
            self.required(f"payload.key_words[{i}].example_en", kw["example_en"], f"пример ({self.label})")
            if self.lang == "zh":
                self._zh_key_word(f"payload.key_words[{i}]", kw)
            elif self.lang == "uz":
                self._uz_key_word(f"payload.key_words[{i}]", kw)
        self.count("payload.examples", p["examples"], 2, 8, "Примеров")
        for i, ex in enumerate(p["examples"]):
            self.required(f"payload.examples[{i}].en", ex["en"], f"пример ({self.label})")
            if self.lang == "zh":
                path = f"payload.examples[{i}]"
                self.zh_text(f"{path}.en", f"{path}.pinyin", ex["en"], ex.get("pinyin"))
                self.tokens(f"{path}.tokens", ex["en"], ex.get("tokens"))
            elif self.lang == "uz":
                self.uz(f"payload.examples[{i}].en", ex["en"])
        self.count("payload.hints", p["hints"], 0, 5, "Подсказок")
        if p["scenario_id"] is not None:
            scenario = self.ref_down("payload.scenario_id", "scenario", p["scenario_id"])
            if scenario is not None and "kids" in p["audience"] and "kids" not in (scenario.get("audience") or []):
                self.add("payload.scenario_id", "KIDS_CONTENT",
                         f"Урок для детей ссылается на недетский сценарий «{p['scenario_id']}»")
            if scenario is not None and self.ctx.target_of(scenario.get("pair_id") or DEFAULT_PAIR) != self.lang:
                self.add("payload.scenario_id", "REF_MISMATCH",
                         f"Сценарий «{p['scenario_id']}» другой языковой пары, чем курс урока")
        self.rubric_for("payload.rubric_id", p["rubric_id"], "lesson")
        self._control_items()

    def _zh_key_word(self, path: str, kw: dict[str, Any]) -> None:
        self.zh_text(f"{path}.en", f"{path}.pinyin", kw["en"], kw.get("pinyin"))
        self.zh_text(f"{path}.example_en", f"{path}.example_pinyin", kw["example_en"], kw.get("example_pinyin"))
        self.tokens(f"{path}.example_tokens", kw["example_en"], kw.get("example_tokens"))
        self.example_has_word(f"{path}.example_en", kw["en"], kw["example_en"])

    def _uz_key_word(self, path: str, kw: dict[str, Any]) -> None:
        """Ключевое слово урока uz: письмо и апострофы слова и примера; слово в примере — с учётом аффиксов и форм
        этого слова в наборах курса."""
        self.uz(f"{path}.en", kw["en"])
        self.uz(f"{path}.example_en", kw["example_en"])
        forms = self.ctx.word_forms(str(self.p["course_id"]), kw["en"])
        self.uz_has_word(f"{path}.example_en", kw["en"], kw["example_en"], forms)

    def _stages(self) -> None:
        p = self.p
        stages = p["stages"]
        types = [s["type"] for s in stages]
        if types != list(STAGE_ORDER):
            self.add("payload.stages", "STAGES_INVALID",
                     "Этапы — все пять по одному в порядке: " + " → ".join(STAGE_ORDER))
        for i, s in enumerate(stages):
            if not 1 <= s["minutes"] <= 10:
                self.add(f"payload.stages[{i}].minutes", "STAGES_INVALID", "Этап — от 1 до 10 минут")
        total = sum(s["minutes"] for s in stages)
        if total != p["duration_min"]:
            self.add("payload.stages", "STAGES_INVALID",
                     f"Сумма минут этапов {total} ≠ длительности урока {p['duration_min']}")

    def _control_items(self) -> None:
        p = self.p
        items = p["control_items"]
        if len(items) < 3:
            self.add("payload.control_items", "NO_CONTROL_ITEMS",
                     f"Контрольных заданий {len(items)} — нужно не меньше 3")
        self.unique("payload.control_items", [it["item_id"] for it in items], "Задание")
        for i, it in enumerate(items):
            path = f"payload.control_items[{i}]"
            self.skill_in_course(f"{path}.skill_id", it["skill_id"], p["course_id"])
            self.required(f"{path}.prompt_en", it["prompt_en"], f"текст задания ({self.label})")
            options, answer, kind = it["options"], it["answer"], it["type"]
            if self.lang == "zh":
                self._zh_control_item(path, it)
            elif self.lang == "uz":
                self._uz_control_item(path, it)
            if kind in ("single_choice", "translate_choice"):
                if len(options) < 2:
                    self.add(f"{path}.options", "ANSWER_INVALID", "Нужно не меньше двух вариантов")
                if not isinstance(answer, int) or answer >= max(len(options), 1):
                    self.add(f"{path}.answer", "ANSWER_INVALID", "Ответ — индекс одного из вариантов")
            elif kind == "gap_fill":
                if not isinstance(answer, list) or not answer or any(not a.strip() for a in answer):
                    self.add(f"{path}.answer", "ANSWER_INVALID", "Укажите допустимые ответы")
            elif kind == "order_words":
                # R1-13: варианты — слова для порядка (ученику показываются перемешанными); не пусто и не в порядке
                # ответа, иначе задание решается без знаний
                if not isinstance(answer, list) or len(answer) < 2:
                    self.add(f"{path}.answer", "ANSWER_INVALID", "Ответ — слова в правильном порядке")
                elif not options:
                    self.add(f"{path}.options", "ANSWER_INVALID", "Укажите слова для порядка")
                elif sorted(options) != sorted(answer):
                    self.add(f"{path}.answer", "ANSWER_INVALID", "Порядок слов должен состоять из слов вариантов")
                elif list(options) == list(answer):
                    self.add(f"{path}.options", "ANSWER_INVALID",
                             "Слова в вариантах стоят в порядке ответа — перемешайте их")

    def _zh_control_item(self, path: str, it: dict[str, Any]) -> None:
        if it["type"] not in ZH_ITEM_TYPES:
            self.add(f"{path}.type", "ITEM_TYPE_NOT_ALLOWED",
                     "Для китайского — только задания с выбором и порядком слов: " + ", ".join(ZH_ITEM_TYPES))
        self.zh_text(f"{path}.prompt_en", f"{path}.prompt_pinyin", it["prompt_en"], it.get("prompt_pinyin"))
        for j, option in enumerate(it["options"]):
            self.hanzi(f"{path}.options[{j}]", option)
        self.pinyin_list(f"{path}.options_pinyin", it["options"], it.get("options_pinyin"), "вариантов")

    def _uz_control_item(self, path: str, it: dict[str, Any]) -> None:
        """Задание uz (все четыре типа, К4): текст задания, варианты и допустимые ответы — узбекская латиница."""
        self.uz(f"{path}.prompt_en", it["prompt_en"])
        for j, option in enumerate(it["options"]):
            self.uz(f"{path}.options[{j}]", option)
        if isinstance(it["answer"], list):
            for j, answer in enumerate(it["answer"]):
                self.uz(f"{path}.answer[{j}]", answer)

    def rubric(self) -> None:
        p = self.p
        self.count("payload.applies_to", p["applies_to"], 1, None, "Областей применения")
        self.unique("payload.applies_to", p["applies_to"], "Область")
        criteria = p["criteria"]
        self.count("payload.criteria", criteria, 2, None, "Критериев")
        self.unique("payload.criteria", [c["code"] for c in criteria], "Критерий")
        weights = [c["weight"] for c in criteria]
        for i, w in enumerate(weights):
            if not 0 < w <= 1:
                self.add(f"payload.criteria[{i}].weight", "RUBRIC_WEIGHTS", "Вес критерия — больше 0 и не больше 1")
        if abs(sum(weights) - 1) > 1e-6:
            self.add("payload.criteria", "RUBRIC_WEIGHTS", f"Сумма весов {round(sum(weights), 4)} ≠ 1")
        for i, c in enumerate(criteria):
            if [b["score"] for b in c["bands"]] != [0, 1, 2, 3]:
                self.add(f"payload.criteria[{i}].bands", "RUBRIC_BANDS",
                         "Нужны все четыре балла 0, 1, 2, 3 по возрастанию")

    def scenario(self) -> None:
        p = self.p
        self.audience()
        self.count("payload.characters", p["characters"], 1, None, "Персонажей")
        self.unique("payload.characters", [c["id"] for c in p["characters"]], "Персонаж")
        self.count("payload.nodes", list(p["nodes"]), 5, 30, "Узлов")
        self._scenario_pair()
        for node_id, node in p["nodes"].items():
            path = f"payload.nodes.{node_id}"
            self.required(f"{path}.line_en", node["line_en"], f"реплика ({self.label})")
            if self.lang == "zh":
                self.zh_text(f"{path}.line_en", f"{path}.line_pinyin", node["line_en"], node.get("line_pinyin"))
            elif self.lang == "uz":
                self.uz(f"{path}.line_en", node["line_en"])
            if node["end"] is not None and node["transitions"]:
                self.add(f"{path}.transitions", "END_HAS_TRANSITIONS", "У конечного узла не бывает переходов")
            for i, t in enumerate(node["transitions"]):
                self.count(f"{path}.transitions[{i}].examples_en", t["examples_en"], 1, 4, "Образцов реплик")
                for j, ex in enumerate(t["examples_en"]):
                    self.required(f"{path}.transitions[{i}].examples_en[{j}]", ex, f"образец реплики ({self.label})")
                    if self.lang == "zh":
                        self.hanzi(f"{path}.transitions[{i}].examples_en[{j}]", ex)
                    elif self.lang == "uz":
                        self.uz(f"{path}.transitions[{i}].examples_en[{j}]", ex)
                if self.lang == "zh":
                    self.pinyin_list(f"{path}.transitions[{i}].examples_pinyin", t["examples_en"],
                                     t.get("examples_pinyin"), "образцов реплик")
        run = run_test(p, "")
        for item in run["issues"]:
            node_id = item["node_id"]
            path = f"payload.nodes.{node_id}" if node_id else (
                "payload.start_node" if item["code"] == "START_MISSING" else "payload.nodes")
            self.add(path, str(item["code"]), str(item["detail"]))
        for i, s in enumerate(p["skill_ids"]):
            self.ref_down(f"payload.skill_ids[{i}]", "skill", s)
        self.rubric_for("payload.rubric_id", p["rubric_id"], "scenario")
        if self.ctx.mode == "publish" and not self.ctx.test_run_ok:
            self.add("test_run", "SCENARIO_TEST_FAILED",
                     "Нужен успешный тестовый прогон этой версии (после последней правки)")

    def _scenario_pair(self) -> None:
        """Спринт 10: пара сценария существует; голоса персонажей — языка пары (en-* / zh-*; спринт 11 — uz-*); имя
        персонажа uz — узбекская латиница."""
        p = self.p
        pair_id = p.get("pair_id")
        if pair_id is not None and pair_id not in self.ctx.pairs:
            self.add("payload.pair_id", "UNKNOWN_REF", f"Языковая пара «{pair_id}» не существует")
        prefix = VOICE_PREFIX[self.lang]
        for i, c in enumerate(p["characters"]):
            if self.lang == "uz":
                self.uz(f"payload.characters[{i}].name", c["name"])
            if not str(c["voice"]).startswith(prefix):
                self.add(f"payload.characters[{i}].voice", "VOICE_MISMATCH",
                         f"Голос «{c['voice']}» — не того языка: нужен {prefix}*")

    def media_asset(self) -> None:
        p = self.p
        self.audience()
        dur = p["duration_s"]
        if dur > MEDIA_MAX_S:
            self.add("payload.duration_s", "MEDIA_TOO_LONG", f"Фрагмент {dur} с — допустимо не больше {MEDIA_MAX_S}")
        elif dur < MEDIA_MIN_S:
            self.add("payload.duration_s", "MEDIA_TOO_SHORT", f"Фрагмент {dur} с — нужно не меньше {MEDIA_MIN_S}")
        self._transcript(dur * 1000)
        if not self.ctx.external_sources and (p["origin"] in _EXTERNAL_ORIGINS or p["embed"] is not None):
            self.add("payload.origin", "EXTERNAL_SOURCE_DISABLED",
                     "Лицензированные материалы и встраивание платформ закрыты флагом media.external_sources")
        embed = p["embed"]
        if embed is not None:
            if p["origin"] != "platform_embed":
                self.add("payload.embed", "EMBED_INVALID", "Встраивание — только для origin platform_embed")
            span = embed["end_s"] - embed["start_s"]
            if span <= 0 or span > MEDIA_MAX_S:
                self.add("payload.embed", "EMBED_INVALID", f"Фрагмент встраивания — от 1 до {MEDIA_MAX_S} с")
        if p["audio_blob_id"] is not None and p["audio_blob_id"] not in self.ctx.blobs:
            self.add("payload.audio_blob_id", "UNKNOWN_REF", "Аудиофайл не найден — загрузите его заново")
        for i, s in enumerate(p["skill_ids"]):
            self.ref_down(f"payload.skill_ids[{i}]", "skill", s)
        self._rights()

    def _transcript(self, limit_ms: int) -> None:
        lines = self.p["transcript"]
        if not lines:
            self.add("payload.transcript", "TRANSCRIPT_INVALID", "Нужна хотя бы одна строка транскрипта")
        prev_end = -1
        for i, line in enumerate(lines):
            path = f"payload.transcript[{i}]"
            if line["t_start_ms"] >= line["t_end_ms"]:
                self.add(path, "TRANSCRIPT_INVALID", "Начало строки должно быть раньше конца")
            if line["t_end_ms"] > limit_ms:
                self.add(path, "TRANSCRIPT_INVALID", "Строка выходит за длительность фрагмента")
            if line["t_start_ms"] < prev_end:
                self.add(path, "TRANSCRIPT_INVALID", "Строки идут по времени и не перекрываются")
            prev_end = max(prev_end, line["t_end_ms"])
            if not line["text_en"].strip() or not line["speaker"].strip():
                self.add(path, "TRANSCRIPT_INVALID", "Нужны говорящий и текст строки")
        for i, ph in enumerate(self.p["phrases"]):
            self.required(f"payload.phrases[{i}].en", ph["en"], "фраза (EN)")
            if ph["t_ms"] > limit_ms:
                self.add(f"payload.phrases[{i}].t_ms", "TRANSCRIPT_INVALID", "Фраза за пределами фрагмента")

    def _rights(self) -> None:
        r = self.p["rights"]

        def need(path: str, message: str) -> None:
            self.add(f"payload.rights.{path}", "RIGHTS_REQUIRED", message)

        if not r["owner"].strip():
            need("owner", "Укажите правообладателя")
        if r["license_type"] not in _LICENSES_BY_ORIGIN[self.p["origin"]]:
            need("license_type", f"Лицензия {r['license_type']} не подходит для источника {self.p['origin']}")
        if r["license_type"] in ("cc_by", "cc_by_sa") and not (r["attribution"] or "").strip():
            need("attribution", "Для CC BY нужна атрибуция — она показывается ученику")
        if r["license_type"] == "contract" and not (r["license_ref"] or "").strip():
            need("license_ref", "Укажите номер договора или ссылку на лицензию")
        if "UZ" not in r["territories"]:
            need("territories", "Права должны действовать в Узбекистане (UZ)")
        if not r["allowed_uses"]:
            need("allowed_uses", "Укажите разрешённые действия")
        valid_from = date.fromisoformat(r["valid_from"])
        if r["valid_to"] is not None:
            valid_to = date.fromisoformat(r["valid_to"])
            if valid_to < valid_from:
                need("valid_to", "Срок окончания раньше начала")
            elif valid_to < self.ctx.today:
                need("valid_to", "Срок прав истёк")
        if self.ctx.mode == "publish" and not self.ctx.rights_approved:
            self.add("rights_approved", "RIGHTS_REQUIRED", "Права не подтверждены (media.rights)")

    def media_exercise(self) -> None:
        p = self.p
        asset = self.ref_down("payload.asset_id", "media_asset", p["asset_id"])
        if asset is not None and "exercises" not in ((asset.get("rights") or {}).get("allowed_uses") or []):
            self.add("payload.asset_id", "RIGHTS_REQUIRED", "Лицензия материала не разрешает упражнения")
        self.ref_down("payload.skill_id", "skill", p["skill_id"])
        if p["rubric_id"] is not None:
            self.rubric_for("payload.rubric_id", p["rubric_id"], "media_exercise")
        kind, options, answer = p["type"], p["options"], p["answer"]
        if kind in ("comprehension", "phrase_meaning"):
            self.required("payload.prompt_en", p["prompt_en"], "вопрос (EN)")
            if len(options) < 2:
                self.add("payload.options", "ANSWER_INVALID", "Нужно не меньше двух вариантов")
            if not isinstance(answer, int) or answer >= max(len(options), 1):
                self.add("payload.answer", "ANSWER_INVALID", "Ответ — индекс одного из вариантов")
        elif kind == "gap_fill":
            if "___" not in (p["prompt_en"] or ""):
                self.add("payload.prompt_en", "ANSWER_INVALID", "Строка с пропуском ___")
            if not isinstance(answer, list) or not answer or not all(isinstance(a, str) and a.strip()
                                                                    for a in answer):
                self.add("payload.answer", "ANSWER_INVALID", "Укажите допустимые ответы")
        elif kind == "order_lines":
            self._order_lines(options, answer, asset)
        elif kind == "shadowing":
            if p["line_index"] is None:
                self.add("payload.line_index", "ANSWER_INVALID", "Укажите строку транскрипта")
            if answer is not None:
                self.add("payload.answer", "ANSWER_INVALID", "У повторения за диктором нет ответа")
        elif kind == "roleplay" and answer is not None:
            self.add("payload.answer", "ANSWER_INVALID", "У ролевой игры нет ответа — цель в инструкции")
        # line_index — реплика-источник (shadowing — обязательно; gap_fill и другие — чтобы плеер её проиграл)
        if p["line_index"] is not None and asset is not None and p["line_index"] >= len(asset.get("transcript") or []):
            self.add("payload.line_index", "ANSWER_INVALID", "Строки с таким номером нет в транскрипте")

    def _order_lines(self, options: list[str], answer: Any, asset: dict[str, Any] | None) -> None:
        """options — перемешанные реплики транскрипта, answer — индексы options в правильном порядке. Реплики в порядке
        ответа (answer = 0, 1, 2, …) — задание решается без знаний (R1-13)."""
        if len(options) < 2:
            self.add("payload.options", "ANSWER_INVALID", "Нужно не меньше двух реплик")
        if not isinstance(answer, list) or len(answer) != len(options) or sorted(
                a for a in answer if isinstance(a, int)) != list(range(len(options))):
            self.add("payload.answer", "ANSWER_INVALID", "Ответ — правильный порядок индексов реплик")
            return
        if len(options) >= 2 and list(answer) == list(range(len(options))):
            self.add("payload.options", "ANSWER_INVALID", "Реплики в вариантах стоят в порядке ответа — перемешайте их")
        if asset is None:
            return
        lines = [str(t.get("text_en")) for t in asset.get("transcript") or []]
        if any(o not in lines for o in options):
            self.add("payload.options", "ANSWER_INVALID", "Реплики берутся из транскрипта материала")
            return
        positions = [lines.index(options[a]) for a in answer]
        if positions != sorted(positions):
            self.add("payload.answer", "ANSWER_INVALID", "Порядок ответа не совпадает с порядком реплик транскрипта")

    # -------------------------------------------------------------- спринт 5: текст для чтения

    def reading(self) -> None:
        p = self.p
        self.audience()
        if "kids" in p["audience"] and p["audience"] != ["kids"]:
            self.add("payload.audience", "KIDS_CONTENT", "Детский текст — только для аудитории kids")
        self.count("payload.skill_ids", p["skill_ids"], 0, 3, "Навыков")
        self.unique("payload.skill_ids", p["skill_ids"], "Навык")
        for i, s in enumerate(p["skill_ids"]):
            self.ref_down(f"payload.skill_ids[{i}]", "skill", s)
        if not 3 <= p["est_minutes"] <= 15:
            self.add("payload.est_minutes", "COUNT_OUT_OF_RANGE", f"Минут: {p['est_minutes']}, нужно 3..15")
        self._reading_text()
        self._reading_glossary()
        self._reading_questions()

    def _reading_text(self) -> None:
        paragraphs = self.p["paragraphs"]
        self.count("payload.paragraphs", paragraphs, 1, 8, "Абзацев")
        self.unique("payload.paragraphs", [para["p_id"] for para in paragraphs], "Абзац")
        seen: set[str] = set()
        total = 0
        for i, para in enumerate(paragraphs):
            path = f"payload.paragraphs[{i}]"
            self.count(f"{path}.sentences", para["sentences"], 1, 8, "Предложений в абзаце")
            for j, sentence in enumerate(para["sentences"]):
                s_path = f"{path}.sentences[{j}]"
                if sentence["s_id"] in seen:
                    self.add(f"{s_path}.s_id", "DUPLICATE_ID", f"Предложение «{sentence['s_id']}» повторяется")
                seen.add(sentence["s_id"])
                self.required(f"{s_path}.text_en", sentence["text_en"], "предложение (EN)")
                words = word_count(sentence["text_en"])
                total += words
                if words > SENTENCE_WORDS_MAX:
                    self.add(f"{s_path}.text_en", "SENTENCE_TOO_LONG",
                             f"В предложении {words} слов — не больше {SENTENCE_WORDS_MAX}")
        if not READING_WORDS_MIN <= total <= READING_WORDS_MAX:
            self.add("payload.paragraphs", "READING_WORDS",
                     f"В тексте {total} слов — нужно {READING_WORDS_MIN}..{READING_WORDS_MAX}")

    def _reading_glossary(self) -> None:
        glossary = self.p["glossary"]
        self.count("payload.glossary", glossary, 3, 20, "Слов глоссария")
        sentences = [s["text_en"] for para in self.p["paragraphs"] for s in para["sentences"]]
        keys: set[str] = set()
        for i, item in enumerate(glossary):
            path = f"payload.glossary[{i}]"
            self.required(f"{path}.en", item["en"], "слово или выражение (EN)")
            key = form_key(item["en"])
            if key and key in keys:
                self.add(f"{path}.en", "DUPLICATE_ID", f"Слово «{item['en']}» повторяется в глоссарии")
            keys.add(key)
            if key and not any(contains(text, item["en"]) for text in sentences):
                self.add(f"{path}.en", "GLOSSARY_NOT_IN_TEXT", f"«{item['en']}» не встречается в тексте")
            for lang in LOCALES:
                if len(item["gloss"][lang]) > READING_GLOSS_MAX:
                    self.add(f"{path}.gloss.{lang}", "TEXT_TOO_LONG", f"Перевод — до {READING_GLOSS_MAX} знаков")
                if item["note"] is not None and len(item["note"][lang]) > READING_NOTE_MAX:
                    self.add(f"{path}.note.{lang}", "TEXT_TOO_LONG", f"Пояснение — до {READING_NOTE_MAX} знаков")

    def _reading_questions(self) -> None:
        questions = self.p["questions"]
        self.count("payload.questions", questions, 3, 8, "Вопросов")
        self.unique("payload.questions", [q["question_id"] for q in questions], "Вопрос")
        for i, q in enumerate(questions):
            path = f"payload.questions[{i}]"
            self.required(f"{path}.prompt_en", q["prompt_en"], "вопрос (EN)")
            options, answer, kind = q["options"], q["answer"], q["type"]
            if kind == "single_choice":
                if not 3 <= len(options) <= 4:
                    self.add(f"{path}.options", "ANSWER_INVALID", "У вопроса с выбором 3–4 варианта")
                if any(not o.strip() for o in options) or len(set(options)) != len(options):
                    self.add(f"{path}.options", "ANSWER_INVALID", "Варианты непустые и не повторяются")
                if not isinstance(answer, int) or answer >= max(len(options), 1):
                    self.add(f"{path}.answer", "ANSWER_INVALID", "Ответ — индекс одного из вариантов")
            elif kind == "true_false":
                if options != ["True", "False"]:
                    self.add(f"{path}.options", "ANSWER_INVALID", "Варианты «верно / неверно» — [\"True\", \"False\"]")
                if not isinstance(answer, int) or answer > 1:
                    self.add(f"{path}.answer", "ANSWER_INVALID", "Ответ — 0 (True) или 1 (False)")
            elif kind == "gap_fill":
                if options:
                    self.add(f"{path}.options", "ANSWER_INVALID", "У вопроса с пропуском нет вариантов")
                if not isinstance(answer, list) or not answer or any(not a.strip() for a in answer):
                    self.add(f"{path}.answer", "ANSWER_INVALID", "Укажите допустимые ответы")

    # -------------------------------------------------------------- спринт 9: набор слов

    def _text_limit(self, path: str, loc: dict[str, str], limit: int, what: str) -> None:
        for lang in LOCALES:
            if len(loc[lang]) > limit:
                self.add(f"{path}.{lang}", "TEXT_TOO_LONG", f"{what} — до {limit} знаков")

    def _english(self, path: str, value: str, what: str) -> None:
        if _CYRILLIC.search(value):
            self.add(path, "LOCALE_SCRIPT", f"{what} — на изучаемом языке (EN), без кириллицы")

    def word_set(self) -> None:
        p = self.p
        self.ref_up("payload.course_id", "course", p["course_id"])
        self.audience()
        self.unique("payload.audience", p["audience"], "Аудитория")
        self._text_limit("payload.title", p["title"], WORD_SET_TITLE_MAX, "Название набора")
        self._text_limit("payload.description", p["description"], WORD_SET_DESCRIPTION_MAX, "Описание набора")
        self._word_set_category()
        if "kids" in p["audience"] and p["topic"] in KIDS_STOP_TOPICS:
            self.add("payload.topic", "KIDS_CONTENT", f"Тема «{p['topic']}» — не для детей: уберите kids из аудитории")
        words = p["words"]
        if not WORD_SET_WORDS_MIN <= len(words) <= WORD_SET_WORDS_MAX:
            self.add("payload.words", "WORDS_COUNT",
                     f"Слов в наборе: {len(words)}, нужно {WORD_SET_WORDS_MIN}..{WORD_SET_WORDS_MAX}")
        if self.lang in ("zh", "uz") and p["icon"] == IRREGULAR_ICON:
            language = "китайском" if self.lang == "zh" else "узбекском"
            self.add("payload.icon", "CATEGORY_MISMATCH",
                     f"Неправильных глаголов в {language} нет — выберите другую иконку")
        ids: set[str] = set()
        ens: set[str] = set()
        for i, w in enumerate(words):
            path = f"payload.words[{i}]"
            if w["word_id"] in ids:
                self.add(f"{path}.word_id", "WORD_DUPLICATE", f"Идентификатор слова «{w['word_id']}» повторяется")
            ids.add(w["word_id"])
            en_key = form_key(w["en"], self.lang) or w["en"].strip().casefold()
            if en_key and en_key in ens:
                self.add(f"{path}.en", "WORD_DUPLICATE", f"Слово «{w['en']}» повторяется в наборе")
            ens.add(en_key)
            self._word(path, w)

    def _word_set_category(self) -> None:
        p = self.p
        if p["category"] == "pos":
            if p["part_of_speech"] is None:
                self.add("payload.part_of_speech", "CATEGORY_MISMATCH", "Набор «Части речи» — укажите часть речи")
            if p["topic"] is not None:
                self.add("payload.topic", "CATEGORY_MISMATCH", "У набора «Части речи» темы нет — уберите её")
        else:
            if p["topic"] is None:
                self.add("payload.topic", "CATEGORY_MISMATCH", "Набор «Темы» — укажите тему")
            if p["part_of_speech"] is not None:
                self.add("payload.part_of_speech", "CATEGORY_MISMATCH",
                         "У набора «Темы» части речи нет — уберите её")

    def _word(self, path: str, w: dict[str, Any]) -> None:
        p = self.p
        self.required(f"{path}.en", w["en"], f"слово ({self.label})")
        self.required(f"{path}.example_en", w["example_en"], f"пример ({self.label})")
        if self.lang == "zh":
            self._zh_word(path, w)
            return
        if self.lang == "uz":
            self._uz_word(path, w)
            return
        self._english(f"{path}.en", w["en"], "Слово")
        self._english(f"{path}.example_en", w["example_en"], "Пример")
        if p["category"] == "pos" and p["part_of_speech"] is not None and w["part_of_speech"] != p["part_of_speech"]:
            self.add(f"{path}.part_of_speech", "POS_MISMATCH",
                     f"Часть речи слова «{w['part_of_speech']}» ≠ части речи набора «{p['part_of_speech']}»")
        forms = w["forms"]
        if len(forms) > WORD_FORMS_MAX:
            self.add(f"{path}.forms", "FORMS_INVALID", f"Форм: {len(forms)}, не больше {WORD_FORMS_MAX}")
        elif p["icon"] == IRREGULAR_ICON and len(forms) != 2:
            self.add(f"{path}.forms", "FORMS_INVALID", "Неправильный глагол — две формы: [V2, V3]")
        for j, form in enumerate(forms):
            if not form_key(form):
                self.add(f"{path}.forms[{j}]", "FORMS_INVALID", "Форма — слово (EN), не пустая")
            else:
                self._english(f"{path}.forms[{j}]", form, "Форма")
        variants = [*split_alternatives(w["en"]), *forms]
        if w["example_en"].strip() and form_key(w["en"]) and not any(
                form_key(v) and contains(w["example_en"], v) for v in variants):
            self.add(f"{path}.example_en", "EXAMPLE_NO_WORD", f"В примере нет слова «{w['en']}» или его формы")
        self._text_limit(f"{path}.gloss", w["gloss"], WORD_GLOSS_MAX, "Перевод слова")
        self._text_limit(f"{path}.example_gloss", w["example_gloss"], WORD_EXAMPLE_GLOSS_MAX, "Перевод примера")

    def _zh_word(self, path: str, w: dict[str, Any]) -> None:
        """Слово набора на китайском: иероглифы и пиньинь, пример с разбиением и словом (подстрокой), без форм."""
        p = self.p
        self.zh_text(f"{path}.en", f"{path}.pinyin", w["en"], w.get("pinyin"))
        self.zh_text(f"{path}.example_en", f"{path}.example_pinyin", w["example_en"], w.get("example_pinyin"))
        self.tokens(f"{path}.example_tokens", w["example_en"], w.get("example_tokens"))
        if p["category"] == "pos" and p["part_of_speech"] is not None and w["part_of_speech"] != p["part_of_speech"]:
            self.add(f"{path}.part_of_speech", "POS_MISMATCH",
                     f"Часть речи слова «{w['part_of_speech']}» ≠ части речи набора «{p['part_of_speech']}»")
        if w["forms"]:
            self.add(f"{path}.forms", "FORMS_INVALID", "У китайского слова нет форм — оставьте список пустым")
        self.example_has_word(f"{path}.example_en", w["en"], w["example_en"])
        self._text_limit(f"{path}.gloss", w["gloss"], WORD_GLOSS_MAX, "Перевод слова")
        self._text_limit(f"{path}.example_gloss", w["example_gloss"], WORD_EXAMPLE_GLOSS_MAX, "Перевод примера")

    def _uz_word(self, path: str, w: dict[str, Any]) -> None:
        """Спринт 11: слово набора на узбекском — письмо и апострофы слова и примера; формы — только реальные формы с
        изменением основы (≤ 4, каждая — uz-текст); слово в примере — с учётом аффиксов и форм (К3)."""
        p = self.p
        self.uz(f"{path}.en", w["en"])
        self.uz(f"{path}.example_en", w["example_en"])
        if p["category"] == "pos" and p["part_of_speech"] is not None and w["part_of_speech"] != p["part_of_speech"]:
            self.add(f"{path}.part_of_speech", "POS_MISMATCH",
                     f"Часть речи слова «{w['part_of_speech']}» ≠ части речи набора «{p['part_of_speech']}»")
        forms = w["forms"]
        if len(forms) > WORD_FORMS_MAX:
            self.add(f"{path}.forms", "FORMS_INVALID", f"Форм: {len(forms)}, не больше {WORD_FORMS_MAX}")
        for j, form in enumerate(forms):
            errors, _ = uz_text_issues(form)
            if not form_key(form, "uz"):
                self.add(f"{path}.forms[{j}]", "FORMS_INVALID", "Форма — слово (UZ), не пустая")
            elif errors:
                self.add(f"{path}.forms[{j}]", "FORMS_INVALID",
                         "Форма — узбекская латиница в каноне апострофов: " + "; ".join(m for _, m in errors))
        self.uz_has_word(f"{path}.example_en", w["en"], w["example_en"], forms)
        self._text_limit(f"{path}.gloss", w["gloss"], WORD_GLOSS_MAX, "Перевод слова")
        self._text_limit(f"{path}.example_gloss", w["example_gloss"], WORD_EXAMPLE_GLOSS_MAX, "Перевод примера")


def _strings(value: Any, path: str) -> Iterator[tuple[str, str]]:
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, dict):
        for k, item in value.items():
            yield from _strings(item, f"{path}.{k}")
    elif isinstance(value, list):
        for i, item in enumerate(value):
            yield from _strings(item, f"{path}[{i}]")


def kids_issues(kind: str, p: dict[str, Any]) -> list[Issue]:
    """Детский контент (audience ∋ kids, CONVENTIONS §8): без внешних ссылок в текстах ученику и без встраивания."""
    if "kids" not in (p.get("audience") or []):
        return []
    out = [Issue(path, "KIDS_CONTENT", "В детском контенте не бывает внешних ссылок")
           for path, text in _strings(p, "payload")
           if path not in _HIDDEN_FROM_LEARNER and _LINK.search(text)]
    if kind == "media_asset" and p.get("embed") is not None:
        out.append(Issue("payload.embed", "KIDS_CONTENT", "Детям — только собственные материалы, без встраивания"))
    return out


def check(kind: str, payload: dict[str, Any], ctx: RefContext) -> tuple[list[Issue], list[Issue]]:
    """Полная проверка тела: (ошибки, предупреждения). Ошибки: схема → локализации (спринт 11 — по локалям контента
    пары) → правила вида → (publish) отметки локализаций. Предупреждения (спринт 10: PINYIN_SUSPECT; спринт 11:
    UZ_SCRIPT_SUSPECT, UZ_APOSTROPHE_SUSPECT) публикацию не блокируют."""
    model, issues = parse_schema(kind, payload)
    if model is None:
        return issues, []
    body = normalized(model)
    locales = content_locales(kind, body, ctx)
    issues = locale_issues(model, locales, content_pair(kind, body, ctx))
    checker = _Checker(kind, body, ctx)
    getattr(checker, kind)()
    issues.extend(checker.issues)
    issues.extend(kids_issues(kind, body))
    if ctx.mode == "publish":
        checks = ctx.locale_checks or {}
        for lang in locales:
            if checks.get(lang) != "checked":
                issues.append(Issue(f"locale_checks.{lang}", "LOCALE_NOT_CHECKED",
                                    f"Локализация {lang.upper()} не проверена"))
    return issues, checker.warnings


def validate(kind: str, payload: dict[str, Any], ctx: RefContext) -> list[Issue]:
    """Ошибки проверки тела (предупреждения — `check`)."""
    return check(kind, payload, ctx)[0]


def key_of(kind: str, payload: dict[str, Any]) -> str | None:
    value = payload.get(KEY_FIELDS[kind]) if isinstance(payload, dict) else None
    return value if isinstance(value, str) else None
