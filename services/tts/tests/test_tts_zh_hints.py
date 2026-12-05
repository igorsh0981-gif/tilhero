"""Спринт 10, исправления по ревью.

Ревью фронтенда M10-2 — авторский пиньинь в озвучке китайского: G2P читает многочтения не так, как в контенте
(长 cháng → zhǎng, 还 huán → hái, 教 jiāo → jiào, 只 zhī → zhǐ, 塔什干 …gān → gàn). Подсказки catalog (текст → слоги по
иероглифам) при точном совпадении текста дают фонемы из авторского чтения (pypinyin → таблица фонем misaki, без
«иероглифы → пиньинь»), сандхи третьего тона — как раньше; ключ кеша текста с подсказкой — с её версией, без
подсказки — прежний; подсказки обновляются по ETag, сбой catalog — прежние подсказки.

Ревью бэкенда 🟡4 (б): сбой загрузки Kokoro не останавливает tts — английский и распознавание работают, китайский —
503 VOICE_UNAVAILABLE, готовность — по английскому, состояние китайского — `/health/voices`.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx
import jwt
import pytest
from conftest import Env, _env, make_settings
from test_tts_zh import FakeKokoro

from tilhero_common.http_client import ServiceClient, UpstreamError
from tilhero_common.internal_auth import HEADER
from tilhero_tts import synth as synth_mod
from tilhero_tts.api import cache_key
from tilhero_tts.hints import PATH, PinyinHints, digest
from tilhero_tts.settings import Settings
from tilhero_tts.synth import KokoroZhSynthesizer, PiperSynthesizer, RoutingSynthesizer, build_synthesizer
from tilhero_tts.wav import make_wav
from tilhero_tts.zh_g2p import ZHG2P

# реальные тексты сида zh (ревью M10-2) и их авторское чтение — как отдаёт catalog (tts_hints.syllables)
DURATION = ("你等了多长时间？", ["ni3", "deng3", "le5", "duo1", "chang2", "shi2", "jian1"])
CASES = [
    DURATION,
    ("这件衣服比那件长。", ["zhe4", "jian4", "yi1", "fu5", "bi3", "na4", "jian4", "chang2"]),
    ("明天还你。", ["ming2", "tian1", "huan2", "ni3"]),
    ("你能教我吗？", ["ni3", "neng2", "jiao1", "wo3", "ma5"]),
    ("这只小狗很可爱。", ["zhe4", "zhi1", "xiao3", "gou3", "hen3", "ke3", "ai4"]),
    ("我去塔什干。", ["wo3", "qu4", "ta3", "shi2", "gan1"]),
]
# фонемы слога в таблице v1.1 (ZH_MAP): инициаль + финаль + тон
CHANG2, ZHANG3 = "ㄔㄤ2", "ㄓㄤ3"


def body(*items: tuple[str, list[str]], version: str = "v1") -> dict[str, Any]:
    return {"version": version, "items": [{"text": t, "syllables": s} for t, s in items], "ambiguous": 0}


def loaded(*items: tuple[str, list[str]]) -> PinyinHints:
    hints = PinyinHints()
    hints.load(body(*items), '"v1"')
    return hints


# ---------------------------------------------------------------- фонемы из авторского пиньиня


@pytest.fixture(scope="module")
def g2p() -> ZHG2P:
    return ZHG2P()


def test_g2p_reads_polyphones_as_authored(g2p: ZHG2P) -> None:
    text, syl = DURATION
    assert ZHANG3 in g2p(text) and CHANG2 not in g2p(text)  # G2P: 长 — zhǎng (ошибка)
    assert g2p(text, syl) == "ㄋㄧ2ㄉㄥ3/ㄌㄜ5/ㄉ我1ㄔㄤ2ㄕ十2ㄐ言1?"  # 多长时间 — duō cháng shíjiān
    expected = {
        "这件衣服比那件长。": ("ㄓㄤ3.", "ㄔㄤ2."),
        "明天还你。": ("ㄏㄞ2", "ㄏ万2"),  # hái → huán
        "你能教我吗？": ("ㄐ要4", "ㄐ要1"),  # jiào → jiāo
        "这只小狗很可爱。": ("ㄓ十3", "ㄓ十1"),  # zhǐ → zhī
        "我去塔什干。": ("ㄍㄢ4", "ㄍㄢ1"),  # gàn → gān
    }
    for text, syl in CASES[1:]:
        wrong, right = expected[text]
        assert wrong in g2p(text) and right in g2p(text, syl) and wrong not in g2p(text, syl), text


def test_g2p_hint_keeps_sandhi_and_erhua(g2p: ZHG2P) -> None:
    # сандхи третьего тона автор не пишет — применяется, как у G2P (你好 → ní hǎo, 小狗 → xiáo gǒu)
    assert g2p("你好！", ["ni3", "hao3"]) == g2p("你好！") == "ㄋㄧ2ㄏㄠ3!"
    assert "ㄒ要2ㄍㄡ3" in g2p(*CASES[4])
    # 一 и 不 автор пишет как произносятся: 一月 — yī (G2P ошибочно yí)
    assert g2p("一月", ["yi1", "yue4"]) == "ㄧ1月4" and g2p("一月") == "ㄧ2月4"
    assert g2p("不是", ["bu2", "shi4"]) == g2p("不是")
    # эризация по слогам автора: 一点儿 (r за 儿) — слитно, 女儿 (ér) — отдельным слогом
    assert g2p("一点儿", ["yi4", "dian3", "r"]) == "ㄧ4ㄉ言R3"
    assert "ㄋㄩ3ㄦ2" in g2p("我女儿七岁。", ["wo3", "nü3", "er2", "qi1", "sui4"])
    # подсказка не выравнивается с текстом — прежний G2P
    assert g2p("你好", ["ni3"]) == g2p("你好")


async def test_kokoro_synth_uses_hint_phonemes(g2p: ZHG2P) -> None:
    kokoro = FakeKokoro()
    synth = KokoroZhSynthesizer(Settings(env="test"), kokoro=kokoro, g2p=g2p)
    text, syl = DURATION
    await synth.mp3(text, "zh-CN", "normal")
    await synth.mp3(text, "zh-CN", "normal", syl)
    (plain, *_), (hinted, *_) = kokoro.calls
    assert ZHANG3 in plain and CHANG2 in hinted and ZHANG3 not in hinted


# ---------------------------------------------------------------- подсказки: загрузка и проверка


def test_hints_load_validates_items() -> None:
    hints = PinyinHints()
    n = hints.load({"version": "v2", "items": [
        {"text": " 你等了 多长时间？ ", "syllables": DURATION[1]},  # пробелы — как normalize запроса
        {"text": "一点儿", "syllables": ["yi4", "dian3", "r"]},
        {"text": "你好", "syllables": ["ni3"]},  # слогов меньше, чем иероглифов
        {"text": "你好", "syllables": ["ni3", "hǎo"]},  # не «основа + тон»
        {"text": "儿子", "syllables": ["r", "zi5"]},  # r — только за предыдущим слогом
        {"text": "Hello", "syllables": []},
        "junk",
    ]}, '"v2"')
    assert n == 2 and hints.skipped == 5 and hints.version == "v2" and hints.state == "ok"
    hint = hints.lookup("你等了 多长时间？")
    assert hint is not None and hint.syllables == tuple(DURATION[1]) and hint.digest == digest(tuple(DURATION[1]))
    assert hints.lookup("你好") is None and hints.lookup("多长时间") is None  # только точное совпадение
    with pytest.raises(ValueError):
        hints.load({"items": "x"})


def _catalog(responses: list[Callable[[httpx.Request], httpx.Response]], seen: list[httpx.Request]
             ) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return responses.pop(0)(request)
    return httpx.MockTransport(handler)


async def test_hints_refresh_etag_and_failure_keeps_previous() -> None:
    settings = make_settings(catalog_url="http://catalog")
    seen: list[httpx.Request] = []
    responses: list[Callable[[httpx.Request], httpx.Response]] = [
        lambda r: httpx.Response(200, json=body(DURATION), headers={"ETag": '"v1"'}),
        lambda r: httpx.Response(304, headers={"ETag": '"v1"'}),
        lambda r: httpx.Response(503, json={"code": "UNAVAILABLE", "message": "x"}),
        lambda r: httpx.Response(200, json=body(CASES[2], version="v3"), headers={"ETag": '"v3"'}),
    ]
    client = ServiceClient(settings, target="catalog", base_url="http://catalog", retries=0,
                           transport=_catalog(responses, seen))
    hints = PinyinHints()
    assert hints.status()["state"] == "pending"
    assert await hints.refresh(client) is True and len(hints) == 1 and hints.etag == '"v1"'
    assert await hints.refresh(client) is False and seen[1].headers["if-none-match"] == '"v1"'
    with pytest.raises(UpstreamError):
        await hints.refresh(client)
    assert hints.state == "error" and hints.lookup(DURATION[0]) is not None  # прежние подсказки действуют
    assert await hints.refresh(client) is True and hints.lookup(DURATION[0]) is None
    assert hints.lookup(CASES[2][0]) is not None and hints.status()["version"] == "v3"
    await client.aclose()
    # внутренний JWT: издатель tts, аудитория catalog, маршрут — подсказки
    claims = jwt.decode(seen[0].headers[HEADER], options={"verify_signature": False})
    assert (claims["iss"], claims["aud"], seen[0].url.path) == ("tts", "catalog", PATH)


# ---------------------------------------------------------------- API: чтение, ключ кеша


async def test_speech_uses_hint_and_versioned_cache_key() -> None:
    text, syl = DURATION
    hints = loaded(DURATION)
    async for e in _env(hints=hints):
        cache = e.c._transport.app.state.audio_cache  # type: ignore[attr-defined]
        voice = e.settings.voice_key("zh-CN")
        plain_key = cache_key(e.settings, voice, "normal", text)
        hint = hints.lookup(text)
        assert hint is not None
        # звук G2P (до подсказки) лежит в кеше по прежнему ключу — его не отдаём
        await cache.set(plain_key, b"ID3-old-g2p-zhang3")
        r = await e.speak(text, "zh-CN")
        assert r.status_code == 200 and r.headers["x-tts-cache"] == "miss" and r.headers["x-tts-reading"] == "content"
        assert r.content != b"ID3-old-g2p-zhang3" and e.synth.hints == [tuple(syl)]
        assert await cache.get(cache_key(e.settings, voice, "normal", text, hint)) == r.content
        assert cache_key(e.settings, voice, "normal", text, hint) == f"{plain_key}:py{hint.digest}"
        again = await e.speak(f"  {text} ", "zh-CN")
        assert again.headers["x-tts-cache"] == "hit" and again.content == r.content
        # текст без подсказки (не совпадает точно) — G2P и прежний ключ
        other = await e.speak("多长时间？", "zh-CN")
        assert other.headers["x-tts-reading"] == "g2p" and e.synth.hints[-1] is None
        assert await cache.get(cache_key(e.settings, voice, "normal", "多长时间？")) == other.content
        # английский — без подсказок и без нового заголовка, ключ прежний
        en = await e.speak("How long did you wait?", "en-GB")
        assert "x-tts-reading" not in en.headers and e.synth.hints[-1] is None
        status = (await e.c.get("/health/voices")).json()
        assert status["en"] == "ok" and status["zh"] == "ok"
        assert status["zh_pinyin_hints"]["state"] == "ok" and status["zh_pinyin_hints"]["items"] == 1
        assert text not in json.dumps(status, ensure_ascii=False)


async def test_hints_loaded_from_catalog_at_startup() -> None:
    """С CATALOG_URL подсказки грузятся фоном при старте (китайский голос есть) и действуют в озвучке."""
    import asyncio

    from tilhero_common.app import Runtime
    from tilhero_tts.asr import FakeRecognizer
    from tilhero_tts.main import build_app
    from tilhero_tts.synth import FakeSynthesizer

    settings = make_settings(catalog_url="http://catalog")
    seen: list[httpx.Request] = []
    transport = _catalog([lambda r: httpx.Response(200, json=body(DURATION), headers={"ETag": '"v1"'})], seen)
    synth = FakeSynthesizer(settings)
    app = build_app(settings, Runtime(settings), synth=synth, recognizer=FakeRecognizer(), catalog_transport=transport)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://tts") as c:
            for _ in range(100):
                if app.state.pinyin_hints.state == "ok":
                    break
                await asyncio.sleep(0.02)
            assert (await c.get("/health/voices")).json()["zh_pinyin_hints"]["items"] == 1
            env = Env(c, settings, synth, FakeRecognizer())
            r = await env.speak(DURATION[0], "zh-CN")
            assert r.headers["x-tts-reading"] == "content" and synth.hints == [tuple(DURATION[1])]
    assert [q.url.path for q in seen] == [PATH]


async def test_hints_off_without_catalog_url(env: Env) -> None:
    status = (await env.c.get("/health/voices")).json()
    assert status["zh_pinyin_hints"]["state"] == "off"
    r = await env.speak(DURATION[0], "zh-CN")
    assert r.headers["x-tts-reading"] == "g2p"


# ---------------------------------------------------------------- 🟡4 (б): сбой Kokoro не гасит tts


def test_kokoro_load_failure_is_not_fatal(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    monkeypatch.setattr(PiperSynthesizer, "load", lambda self: None)
    monkeypatch.setattr(PiperSynthesizer, "voices_ready", lambda self: True)

    def broken(self: KokoroZhSynthesizer) -> None:
        raise MemoryError("onnx")

    monkeypatch.setattr(KokoroZhSynthesizer, "load", broken)
    settings = Settings(env="test", tts_engine="piper")
    with caplog.at_level("ERROR"):
        synth = build_synthesizer(settings)
    assert isinstance(synth, RoutingSynthesizer) and synth.zh is None and synth.zh_state == "failed"
    assert synth.voices_ready()  # готовность — по английскому
    assert any("Kokoro zh model failed to load" in r.getMessage() for r in caplog.records)
    disabled = build_synthesizer(Settings(env="test", tts_engine="piper", tts_zh_enabled=False))
    assert isinstance(disabled, RoutingSynthesizer) and disabled.zh_state == "disabled"
    assert synth_mod.zh_state(object()) == "ok"


async def test_zh_failed_503_english_and_recognition_work() -> None:
    async for e in _env():
        app = e.c._transport.app  # type: ignore[attr-defined]
        app.state.synth = RoutingSynthesizer(e.synth, None, "failed")
        r = await e.speak("你好！", "zh-CN-m")
        assert r.status_code == 503 and r.json()["code"] == "VOICE_UNAVAILABLE"
        assert r.json()["details"] == {"variant": "zh-CN-m"}
        assert (await e.speak("Hello!", "en-GB")).status_code == 200
        rec = await e.recognize(make_wav(1000, comment="Hello"))
        assert rec.status_code == 200
        assert (await e.c.get("/health/ready")).status_code == 200
        assert (await e.c.get("/health/voices")).json()["zh"] == "failed"


async def test_warm_preflight_waits_for_hints_and_voice() -> None:
    from test_tts_zh import _script

    warm = _script()
    hints = PinyinHints()  # pending: ещё не загружены
    async for e in _env(hints=hints):
        problem = await warm.preflight(e.c)
        assert problem is not None and "pending" in problem
        assert await warm.preflight(e.c, allow_g2p=True) is None
        hints.load(body(DURATION))
        assert await warm.preflight(e.c) is None
        app = e.c._transport.app  # type: ignore[attr-defined]
        app.state.synth = RoutingSynthesizer(e.synth, None, "failed")
        problem = await warm.preflight(e.c, allow_g2p=True)
        assert problem is not None and "failed" in problem
