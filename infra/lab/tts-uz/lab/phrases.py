"""Набор фраз курса для прослушивания: одинаковый для всех моделей.

Текст — в каноне контента (решение К2 спринта 11): oʻ и gʻ — U+02BB «ʻ», тутук белгиси — U+02BC «ʼ».
Модели получают текст после своей нормализации (lab.textnorm и нормализатор модели); исходный и нормализованный
текст пишутся в лог и на страницу.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Phrase:
    id: str
    text: str
    kind: str  # word | short | question | number | sentence
    note: str


PHRASES: tuple[Phrase, ...] = (
    Phrase("p01", "Salom", "word", "приветствие"),
    Phrase("p02", "Rahmat", "word", "спасибо"),
    Phrase("p03", "Oʻqituvchi", "word", "учитель; oʻ"),
    Phrase("p04", "Gʻisht", "word", "кирпич; gʻ"),
    Phrase("p05", "Sanʼat", "word", "искусство; тутук белгиси ʼ"),
    Phrase("p06", "Yoʻq, rahmat, men choy ichmayman.", "short", "отказ; oʻ"),
    Phrase("p07", "Kechirasiz, bu yerdan eng yaqin metro bekati qayerda?", "question", "вопрос, 8 слов"),
    Phrase("p08", "Bozorda bir kilogramm olma oʻn ikki ming soʻm turadi.", "number", "число прописью: 12 000"),
    Phrase("p09", "Darsimiz har kuni ertalab soat toʻqqiz yarimda boshlanadi.", "number", "время прописью: 9:30"),
    Phrase(
        "p10",
        "Bu sanʼat asari haqidagi kitob juda qiziqarli ekan, men uni bir haftada oʻqib chiqdim.",
        "sentence",
        "14 слов; ʼ и oʻ",
    ),
    Phrase(
        "p11",
        "Ertaga ob-havo yaxshi boʻlsa, doʻstlarim bilan togʻlarga sayohatga boramiz.",
        "sentence",
        "условие; oʻ, gʻ, дефис",
    ),
    Phrase(
        "p12",
        "Agar sizga yordam kerak boʻlsa, iltimos, menga qoʻngʻiroq qiling yoki ertalab idoraga keling.",
        "sentence",
        "13 слов; oʻ и gʻ в одном слове",
    ),
)

# Прогрев перед замером (первый вызов включает разовые затраты: JIT, выделение памяти) — в замер фраз не входит.
WARMUP_TEXT = "Salom, doʻstim."
