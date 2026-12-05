"""Пиньинь для шагов китайского (спринт 10, INTERNAL_API §0, §2.2, К3): разбор на слоги, смена тона, выравнивание
слогов с иероглифами — чистые функции без зависимостей.

- Слог пиньиня — по таблице реальных слогов путунхуа с тонами (`REAL`, источник — чтения иероглифов GB2312 из
  словаря pypinyin; таблица зашита, библиотека в рантайме не нужна): тоновый вариант «реальный», если такой слог с
  таким тоном есть в языке.
- Разбор слова без пробелов («Zhōngguó», «xièxie», «yìdiǎnr») — перебором с предпочтением длинных слогов; слог, который
  начинается с a / o / e, без апострофа внутри слова не начинается (правило орфографии); у слога не больше одного
  тонового знака; конечное «r» после слога (не «er») — эризация (儿 сливается со слогом).
- Тоновый знак ставится по правилу: a или e; в «ou» — o; иначе последняя гласная (i, o, u, ü).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

# реальные слоги с тонами 1–4 (база без тона → тоны); лёгкий тон есть у любого слога
_TABLE = (
    "a1234 ai1234 an1234 ang124 ao1234 ba1234 bai1234 ban134 bang134 bao1234 bei134 ben134 beng1234 bi1234 bian134 "
    "biao134 bie1234 bin14 bing134 bo1234 bu1234 ca13 cai1234 can1234 cang12 cao1234 ce4 cen12 ceng124 cha1234 "
    "chai124 chan1234 chang1234 chao1234 che134 chen1234 cheng1234 chi1234 chong1234 chou1234 chu1234 chua1 "
    "chuai134 chuan1234 chuang1234 chui124 chun123 chuo14 ci1234 cong12 cou134 cu124 cuan124 cui134 cun1234 cuo1234 "
    "da1234 dai134 dan134 dang134 dao1234 de2 dei3 deng134 di1234 dia3 dian134 diao134 die123 ding134 diu1 dong134 "
    "dou134 du1234 duan134 dui14 dun134 duo1234 e1234 ei2 en14 er234 fa1234 fan1234 fang1234 fei1234 fen1234 "
    "feng1234 fo2 fou13 fu1234 ga1234 gai134 gan134 gang134 gao134 ge1234 gei3 gen1234 geng134 gong134 gou134 "
    "gu1234 gua134 guai134 guan134 guang134 gui134 gun34 guo1234 ha1234 hai1234 han1234 hang1234 hao1234 he124 hei1 "
    "hen234 heng124 hong1234 hou234 hu1234 hua124 huai24 huan1234 huang1234 hui1234 hun124 huo1234 ji1234 jia1234 "
    "jian134 jiang134 jiao1234 jie1234 jin134 jing134 jiong13 jiu134 ju1234 juan134 jue1234 jun14 ka13 kai134 "
    "kan134 kang1234 kao134 ke1234 kei1 ken34 keng13 kong134 kou134 ku134 kua134 kuai34 kuan13 kuang1234 kui1234 "
    "kun134 kuo4 la1234 lai24 lan234 lang1234 lao1234 le14 lei1234 len4 leng1234 li1234 lia3 lian234 liang234 "
    "liao1234 lie1234 lin1234 ling1234 liu1234 long1234 lou1234 lu1234 luan234 lun124 luo1234 lü234 lüe34 ma1234 "
    "mai234 man1234 mang23 mao1234 mei234 men124 meng1234 mi1234 mian234 miao1234 mie14 min23 ming234 miu4 mo1234 "
    "mou123 mu234 na1234 nai234 nan1234 nang123 nao1234 ne24 nei34 nen4 neng2 ni1234 nian1234 niang24 niao34 nie14 "
    "nin2 ning234 niu1234 nong24 nou4 nu234 nuan23 nuo24 nü34 nüe4 o124 ou134 pa124 pai1234 pan124 pang1234 pao1234 "
    "pei124 pen124 peng1234 pi1234 pian1234 piao1234 pie13 pin1234 ping124 po1234 pou1234 pu1234 qi1234 qia134 "
    "qian1234 qiang1234 qiao1234 qie1234 qin1234 qing1234 qiong12 qiu1234 qu1234 quan1234 que124 qun123 ran23 "
    "rang1234 rao234 re234 ren234 reng124 ri4 rong123 rou234 ru234 ruan3 rui234 run4 ruo4 sa134 sai14 san134 "
    "sang134 sao134 se4 sen13 seng1 sha1234 shai134 shan134 shang134 shao1234 she1234 shei2 shen1234 sheng1234 "
    "shi1234 shou1234 shu1234 shua134 shuai134 shuan14 shuang134 shui234 shun34 shuo124 si134 song134 sou134 su124 "
    "suan14 sui1234 sun13 suo134 ta134 tai1234 tan1234 tang1234 tao1234 te4 tei1 teng2 ti1234 tian1234 tiao1234 "
    "tie134 ting1234 tong1234 tou1234 tu1234 tuan1234 tui1234 tun1234 tuo1234 wa1234 wai134 wan1234 wang1234 "
    "wei1234 wen1234 weng134 wo134 wu1234 xi1234 xia124 xian1234 xiang1234 xiao1234 xie1234 xin124 xing1234 "
    "xiong124 xiu134 xu1234 xuan1234 xue1234 xun124 ya1234 yan1234 yang1234 yao1234 ye1234 yi1234 yin1234 ying1234 "
    "yo1 yong1234 you1234 yu1234 yuan1234 yue1234 yun1234 za123 zai134 zan1234 zang134 zao1234 ze24 zei2 zen34 "
    "zeng14 zha1234 zhai1234 zhan134 zhang134 zhao1234 zhe1234 zhei4 zhen134 zheng134 zhi1234 zhong134 zhou1234 "
    "zhu1234 zhua13 zhuai134 zhuan134 zhuang134 zhui14 zhun13 zhuo12 zi134 zong134 zou134 zu123 zuan134 zui134 "
    "zun123 zuo1234"
)
REAL: dict[str, frozenset[int]] = {
    m.group(1): frozenset(int(d) for d in m.group(2))
    for m in re.finditer(r"([a-zü]+)(\d+)", _TABLE)
}
# слоги только с лёгким тоном (么 me) — для разбора
SYLLABLES: frozenset[str] = frozenset({*REAL, "me"})
_MAX_LEN = max(len(s) for s in SYLLABLES)

_MARKS = {
    "ā": ("a", 1), "á": ("a", 2), "ǎ": ("a", 3), "à": ("a", 4),
    "ē": ("e", 1), "é": ("e", 2), "ě": ("e", 3), "è": ("e", 4),
    "ī": ("i", 1), "í": ("i", 2), "ǐ": ("i", 3), "ì": ("i", 4),
    "ō": ("o", 1), "ó": ("o", 2), "ǒ": ("o", 3), "ò": ("o", 4),
    "ū": ("u", 1), "ú": ("u", 2), "ǔ": ("u", 3), "ù": ("u", 4),
    "ǖ": ("ü", 1), "ǘ": ("ü", 2), "ǚ": ("ü", 3), "ǜ": ("ü", 4),
}
_WITH_MARK = {(base, tone): ch for ch, (base, tone) in _MARKS.items()}
_LETTERS = re.compile(r"[A-Za-zÜüĀÁǍÀĒÉĚÈĪÍǏÌŌÓǑÒŪÚǓÙǕǗǙǛāáǎàēéěèīíǐìōóǒòūúǔùǖǘǚǜ]+")
HANZI = re.compile(r"[㐀-䶿一-鿿豈-﫿〇]")
_PUNCT = re.compile(r"^[\s,.!?;:…\-·'\"«»“”()（），。？！：；、—–]+$")
SENT_END = frozenset({"。", "！", "？", "!", "?", "…"})
TONE_NAMES = {1: "ā", 2: "á", 3: "ǎ", 4: "à"}


@dataclass(frozen=True)
class Syllable:
    text: str  # как написано (регистр, знак тона, «r» эризации)
    base: str  # без тона, нижний регистр, без «r» эризации
    tone: int  # 0 — лёгкий тон
    erhua: bool = False


Piece = Syllable | str  # слог или литерал (пробел, апостроф, знак препинания)


def nfc(value: str) -> str:
    return unicodedata.normalize("NFC", value)


def strip_tone(chunk: str) -> tuple[str, int, int]:
    """→ (без тона в нижнем регистре, тон, число тоновых знаков)."""
    out, tone, marks = [], 0, 0
    for ch in chunk.lower():
        if ch in _MARKS:
            base, t = _MARKS[ch]
            out.append(base)
            tone, marks = t, marks + 1
        else:
            out.append(ch)
    return "".join(out), tone, marks


def _segment(word: str) -> list[str] | None:
    """Слово из букв → куски-слоги (как написаны) или None."""
    plain, _, _ = strip_tone(word)
    n = len(plain)
    if n != len(word):  # разложенные знаки (NFD) — не разбираем
        return None

    def ok(start: int, end: int) -> bool:
        return plain[start:end] in SYLLABLES and strip_tone(word[start:end])[2] <= 1

    def go(start: int, strict: bool) -> list[tuple[int, int]] | None:
        if start == n:
            return []
        for end in range(min(n, start + _MAX_LEN), start, -1):
            if not ok(start, end):
                continue
            if strict and end < n and plain[end] in "aoe":
                continue  # следующий слог на a/o/e без апострофа не начинается
            rest = go(end, strict)
            if rest is not None:
                return [(start, end), *rest]
        return None

    spans = go(0, True) or go(0, False)
    if spans is None:
        # эризация: «…r» в конце слова после слога
        if plain.endswith("r") and n > 1:
            head = _segment(word[:-1])
            if head is not None and strip_tone(head[-1])[0] != "er":
                return [*head[:-1], head[-1] + word[-1]]
        return None
    return [word[a:b] for a, b in spans]


def parse(text: str) -> list[Piece] | None:
    """Строка пиньиня → слоги и литералы по порядку; None — не пиньинь (неизвестный слог, цифры тонов)."""
    value = nfc(text or "")
    if not value.strip() or re.search(r"\d", value):
        return None
    pieces: list[Piece] = []
    pos = 0
    for m in _LETTERS.finditer(value):
        if m.start() > pos:
            pieces.append(value[pos:m.start()])
        chunks = _segment(m.group(0))
        if chunks is None:
            return None
        for chunk in chunks:
            plain, tone, _ = strip_tone(chunk)
            erhua = plain not in SYLLABLES and plain.endswith("r")
            pieces.append(Syllable(chunk, plain[:-1] if erhua else plain, tone, erhua))
        pos = m.end()
    if pos < len(value):
        pieces.append(value[pos:])
    if any(isinstance(p, str) and not _PUNCT.match(p) for p in pieces):
        return None
    return pieces if any(isinstance(p, Syllable) for p in pieces) else None


def syllables(pieces: list[Piece]) -> list[Syllable]:
    return [p for p in pieces if isinstance(p, Syllable)]


def render(pieces: list[Piece]) -> str:
    return "".join(p.text if isinstance(p, Syllable) else p for p in pieces)


def retone(s: Syllable, tone: int) -> Syllable:
    """Тот же слог с другим тоном (1–4; 0 — без знака); регистр первой буквы и «r» эризации сохраняются."""
    letters = s.base
    if tone:
        if "a" in letters:
            i = letters.index("a")
        elif "e" in letters:
            i = letters.index("e")
        elif "ou" in letters:
            i = letters.index("o")
        else:
            i = max(letters.rfind(v) for v in "iouü")
        letters = letters[:i] + _WITH_MARK[(letters[i], tone)] + letters[i + 1:]
    if s.erhua:
        letters += "r"
    if s.text[:1].isupper():
        letters = letters[:1].upper() + letters[1:]
    return Syllable(letters, s.base, tone, s.erhua)


def real(base: str, tone: int) -> bool:
    return tone in REAL.get(base, frozenset())


def key(text: str) -> str:
    """Сравнение пиньиня: без регистра, пробелов, апострофов и знаков препинания."""
    return "".join(ch for ch in nfc(text).casefold() if ch.isalpha())


def hanzi_count(text: str) -> int:
    return len(HANZI.findall(text or ""))


def hanzi_of(text: str) -> list[str]:
    """Иероглифы текста без повторов, по порядку (для «Как пишется»)."""
    out: list[str] = []
    for ch in HANZI.findall(text or ""):
        if ch not in out:
            out.append(ch)
    return out


def is_punct(token: str) -> bool:
    return bool(token) and bool(_PUNCT.match(token))


def align(text: str, pieces: list[Piece]) -> list[int] | None:
    """Номер слога для каждого символа текста (−1 — не иероглиф): 儿 после слога с эризацией — тот же слог.
    Не сошлось (число слогов ≠ числу иероглифов, цифры, латиница) — None."""
    syls = syllables(pieces)
    out: list[int] = []
    k = -1
    pending_er = False
    for ch in text:
        if HANZI.match(ch):
            if ch == "儿" and pending_er:
                out.append(k)
                pending_er = False
                continue
            k += 1
            if k >= len(syls):
                return None
            out.append(k)
            pending_er = syls[k].erhua
        elif ch.isalnum():
            return None
        else:
            out.append(-1)
    return out if k == len(syls) - 1 else None


def surface(tones: list[int]) -> list[int]:
    """Произносимые тоны: третий перед третьим звучит как второй (сандхи не отмечается, К3)."""
    out = list(tones)
    for i in range(len(tones) - 1):
        if tones[i] == 3 and tones[i + 1] == 3:
            out[i] = 2
    return out
