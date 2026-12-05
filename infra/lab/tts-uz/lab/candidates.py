"""Кандидаты стенда: где лежат веса в образе, лицензии, голос. Ревизии весов — из переменных окружения (их задают
ARG Dockerfile), фактический коммит Hugging Face и SHA-256 файлов — в MANIFEST.json каталога модели (lab.fetch)."""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

MODELS_DIR = Path(os.environ.get("LAB_MODELS_DIR", "/models"))


@dataclass(frozen=True)
class Candidate:
    name: str
    title: str
    runner: str  # "модуль:класс"
    license: str
    data_license: str
    voice: str
    size: str
    notes: tuple[str, ...] = ()
    questions: tuple[str, ...] = ()
    sources: tuple[str, ...] = field(default=())

    @property
    def model_dir(self) -> Path:
        return MODELS_DIR / self.name

    def info(self) -> dict[str, object]:
        data = asdict(self)
        data["revisions"] = {
            key: value for key, value in os.environ.items() if key.endswith(("_REVISION", "_COMMIT")) and value
        }
        return data


CANDIDATES: dict[str, Candidate] = {
    c.name: c
    for c in (
        Candidate(
            name="navoiy",
            title="Navoiy TTS (aisha-org) на CosyVoice2-0.5B",
            runner="lab.runners.navoiy:NavoiyRunner",
            license="Apache-2.0: веса Navoiy, базовая CosyVoice2-0.5B и код CosyVoice",
            data_license="в карточке не указана (aisha-org/uzbek-tts-corpus-v1, uzbek-emotion-tts)",
            voice=(
                "только по референсу (клонирование). По умолчанию — официальный промпт CosyVoice "
                "asset/zero_shot_prompt.wav (Apache-2.0, китайский женский голос), режим cross_lingual"
            ),
            size="чекпоинт LLM 2,0 ГБ + база CosyVoice2 ≈ 2,1 ГБ (без llm.pt)",
            notes=(
                "чекпоинт emotion_600h_joint.pt заменяет LLM базовой модели (Qwen2.5-0.5B), flow и HiFT — базовые",
                "стили (calm, warm…) — инструкцией; на стенде нейтрально, без инструкции",
                "текст: нормализатор uztts из репозитория модели, если он есть, иначе lab.textnorm (ASCII «'»)",
            ),
            questions=(
                "Референс голоса: модель без него не работает. Встроенного голоса нет — нужен голос с согласием "
                "(свой диктор по договору или CC0-корпус). Промпт CosyVoice — временно, только для прослушивания.",
            ),
            sources=(
                "https://huggingface.co/aisha-org/navoiy-tts",
                "https://huggingface.co/FunAudioLLM/CosyVoice2-0.5B",
                "https://github.com/FunAudioLLM/CosyVoice",
            ),
        ),
        Candidate(
            name="chatterbox-uz",
            title="Chatterbox-uz (UAzimov, LoRA поверх ResembleAI Chatterbox)",
            runner="lab.runners.chatterbox_uz:ChatterboxUzRunner",
            license="MIT: адаптер UAzimov и базовая модель ResembleAI/chatterbox; инструментарий дообучения — Apache-2.0",
            data_license=(
                "USC murodbek/uzbek-speech-corpus — CC-BY-4.0; Common Voice uz — CC0; "
                "«islomov YouTube-derived» — Apache-2.0 по словам автора (происхождение — вопрос)"
            ),
            voice="встроенный голос базовой модели (conds.pt ResembleAI, MIT) — без клонирования",
            size="T3 2,1 ГБ + S3Gen 1,1 ГБ + адаптер 0,4 ГБ",
            notes=(
                "словарь T3 расширен с 704 до 2454 символов (графемный токенизатор Chatterbox Multilingual)",
                "LoRA вливается в веса при загрузке (merge_and_unload) — на CPU без лишних матричных умножений",
                "в звуке — неслышимый водяной знак Perth (так работает Chatterbox)",
                "апострофы — только ASCII «'» (карточка), числа — словами",
            ),
            questions=(
                "Часть обучающих данных — «YouTube-derived» под Apache-2.0 по словам автора: подтвердить "
                "происхождение до прод-использования.",
            ),
            sources=(
                "https://huggingface.co/UAzimov/Uzbek-tts-chatterbox",
                "https://huggingface.co/ResembleAI/chatterbox",
                "https://github.com/gokhaneraslan/chatterbox-finetuning",
            ),
        ),
        Candidate(
            name="speecht5-uz",
            title="SpeechT5-uz (Beehzod/Uzbek_tts_model) + HiFi-GAN",
            runner="lab.runners.speecht5_uz:SpeechT5UzRunner",
            license="MIT: дообучение Beehzod, microsoft/speecht5_tts и speecht5_hifigan",
            data_license="в карточке «unknown dataset» — источник данных неизвестен",
            voice=(
                "x-vector диктора CMU ARCTIC slt (Matthijs/cmu-arctic-xvectors, MIT; корпус ARCTIC — свободная "
                "лицензия) — эмбеддинг, не запись"
            ),
            size="0,58 ГБ + вокодер 0,05 ГБ",
            notes=(
                "лёгкая базовая линия: 0,1B параметров, 16 кГц",
                "2000 шагов дообучения, валидационная потеря росла — ожидаемо слабое качество",
            ),
            questions=("Данные обучения неизвестны — для прода нужна их лицензия.",),
            sources=(
                "https://huggingface.co/Beehzod/Uzbek_tts_model",
                "https://huggingface.co/microsoft/speecht5_hifigan",
                "https://huggingface.co/datasets/Matthijs/cmu-arctic-xvectors",
            ),
        ),
        Candidate(
            name="tone",
            title="Заглушка: тон вместо речи (проверка стенда без весов)",
            runner="lab.runners.tone:ToneRunner",
            license="—",
            data_license="—",
            voice="синусоида",
            size="0",
            notes=(
                "для локальной проверки страницы и замеров; LAB_TONE_FAIL=load или подстрока фразы — проверка сбоя",
            ),
        ),
    )
}


def selected() -> list[Candidate]:
    """LAB_CANDIDATES — через запятую, в порядке прогона; неизвестные имена — ошибка запуска."""
    raw = os.environ.get("LAB_CANDIDATES", "tone")
    names = [n.strip() for n in raw.split(",") if n.strip()]
    unknown = [n for n in names if n not in CANDIDATES]
    if unknown:
        raise SystemExit(f"LAB_CANDIDATES: неизвестные кандидаты {unknown}; есть {sorted(CANDIDATES)}")
    return [CANDIDATES[n] for n in names]
