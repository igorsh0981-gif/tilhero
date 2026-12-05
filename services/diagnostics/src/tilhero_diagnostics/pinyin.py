"""Пиньинь в заданиях теста китайского (спринт 10, INTERNAL_API §2.4, К3): формат (тоновые знаки, без цифр) и число
слогов = числу иероглифов текста (儿 после слога может сливаться в «r»). Чистые функции, без зависимостей.

Разбор слова без пробелов («Zhōngguórén», «yìdiǎnr») — перебором по таблице слогов путунхуа с предпочтением длинных;
слог на a / o / e внутри слова без апострофа не начинается; у слога не больше одного тонового знака.
"""

from __future__ import annotations

import re
import unicodedata

_INVENTORY = (
    "a ai an ang ao ba bai ban bang bao bei ben beng bi bian biao bie bin bing bo bu ca cai can cang cao ce cen ceng "
    "cha chai chan chang chao che chen cheng chi chong chou chu chua chuai chuan chuang chui chun chuo ci cong cou cu "
    "cuan cui cun cuo da dai dan dang dao de dei deng di dia dian diao die ding diu dong dou du duan dui dun duo e ei "
    "en er fa fan fang fei fen feng fo fou fu ga gai gan gang gao ge gei gen geng gong gou gu gua guai guan guang gui "
    "gun guo ha hai han hang hao he hei hen heng hong hou hu hua huai huan huang hui hun huo ji jia jian jiang jiao "
    "jie jin jing jiong jiu ju juan jue jun ka kai kan kang kao ke kei ken keng kong kou ku kua kuai kuan kuang kui "
    "kun kuo la lai lan lang lao le lei len leng li lia lian liang liao lie lin ling liu long lou lu luan lun luo lü "
    "lüe ma mai man mang mao me mei men meng mi mian miao mie min ming miu mo mou mu na nai nan nang nao ne nei nen "
    "neng ni nian niang niao nie nin ning niu nong nou nu nuan nuo nü nüe o ou pa pai pan pang pao pei pen peng pi "
    "pian piao pie pin ping po pou pu qi qia qian qiang qiao qie qin qing qiong qiu qu quan que qun ran rang rao re "
    "ren reng ri rong rou ru ruan rui run ruo sa sai san sang sao se sen seng sha shai shan shang shao she shei shen "
    "sheng shi shou shu shua shuai shuan shuang shui shun shuo si song sou su suan sui sun suo ta tai tan tang tao te "
    "tei teng ti tian tiao tie ting tong tou tu tuan tui tun tuo wa wai wan wang wei wen weng wo wu xi xia xian xiang "
    "xiao xie xin xing xiong xiu xu xuan xue xun ya yan yang yao ye yi yin ying yo yong you yu yuan yue yun za zai "
    "zan zang zao ze zei zen zeng zha zhai zhan zhang zhao zhe zhei zhen zheng zhi zhong zhou zhu zhua zhuai zhuan "
    "zhuang zhui zhun zhuo zi zong zou zu zuan zui zun zuo"
)
SYLLABLES = frozenset(_INVENTORY.split())
_MAX = max(len(s) for s in SYLLABLES)
_MARKS = dict(zip("āáǎàēéěèīíǐìōóǒòūúǔùǖǘǚǜ", "aaaaeeeeiiiioooouuuuüüüü", strict=True))
_LETTERS = re.compile(r"[A-Za-zÜüĀÁǍÀĒÉĚÈĪÍǏÌŌÓǑÒŪÚǓÙǕǗǙǛāáǎàēéěèīíǐìōóǒòūúǔùǖǘǚǜ]+")
# допустимые знаки препинания и пробелы в пиньине (INTERNAL_API §0) и «___» — пропуск задания
_PUNCT = re.compile(r"^[\s,.!?;:…\-·'\"«»“”()（），。？！：；、—–_]+$")
HANZI = re.compile(r"[㐀-䶿一-鿿豈-﫿〇]")


def _plain(chunk: str) -> tuple[str, int]:
    """→ (без тона в нижнем регистре, число тоновых знаков)."""
    out, marks = [], 0
    for ch in chunk.lower():
        if ch in _MARKS:
            out.append(_MARKS[ch])
            marks += 1
        else:
            out.append(ch)
    return "".join(out), marks


def _segment(word: str) -> list[tuple[str, bool]] | None:
    """Слово → слоги (без тона) с отметкой эризации; None — не пиньинь."""
    plain, _ = _plain(word)
    n = len(plain)

    def ok(a: int, b: int) -> bool:
        return plain[a:b] in SYLLABLES and _plain(word[a:b])[1] <= 1

    def go(start: int, strict: bool) -> list[str] | None:
        if start == n:
            return []
        for end in range(min(n, start + _MAX), start, -1):
            if not ok(start, end) or (strict and end < n and plain[end] in "aoe"):
                continue
            rest = go(end, strict)
            if rest is not None:
                return [plain[start:end], *rest]
        return None

    found = go(0, True) or go(0, False)
    if found is not None:
        return [(s, False) for s in found]
    if plain.endswith("r") and n > 1:  # эризация: «…r» после слога
        head = _segment(word[:-1])
        if head and head[-1][0] != "er":
            return [*head[:-1], (head[-1][0], True)]
    return None


def syllables(text: str) -> list[tuple[str, bool]] | None:
    """Строка пиньиня → слоги (без тона, эризация); None — недопустимые символы, цифры тонов, неизвестный слог."""
    value = unicodedata.normalize("NFC", text or "")
    if not value.strip() or re.search(r"\d", value):
        return None
    out: list[tuple[str, bool]] = []
    pos = 0
    for m in _LETTERS.finditer(value):
        if m.start() > pos and not _PUNCT.match(value[pos:m.start()]):
            return None
        seg = _segment(m.group(0))
        if seg is None:
            return None
        out += seg
        pos = m.end()
    if pos < len(value) and not _PUNCT.match(value[pos:]):
        return None
    return out or None


def matches(text: str, pin: str) -> bool:
    """Число слогов пиньиня = числу иероглифов текста (儿 после слога с эризацией — без своего слога)."""
    syls = syllables(pin)
    if syls is None:
        return False
    hanzi = HANZI.findall(text)
    merged = sum(1 for _, er in syls if er)
    return len(syls) == len(hanzi) or (merged > 0 and len(syls) + merged == len(hanzi) and "儿" in hanzi)
