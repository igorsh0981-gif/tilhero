/** Sprint 11 (Russian): Uzbek — the third studied language: «Мои языки», the head of «Уроки», onboarding «Какой язык
 *  учим?», the keys of the Uzbek input (oʻ gʻ ʼ), «Пишите латиницей», the texts that name the studied language (`*.uz` —
 *  the Uzbek variant of a key, i18n byTarget). Merged into ru.ts; uz.uz.ts has exactly the same keys. The content of
 *  ru-uz is Russian in both interfaces (К5) — these are texts of the interface only. */
export const ruUz = {
  // ---- the name of the language ----
  "lang.uz": "Узбекский",
  "lang.uz.glyph": "Oʻ",
  // ---- «Мои языки» ----
  "uz.langs.text": "Учите языки по очереди. У каждого языка свой план, уровень, уроки, словарь и повторения. Серия, тилы, герои и подписка — общие.",
  "uz.langs.ruOnly": "Объяснения и переводы курса — на русском",
  // ---- the input of Uzbek (К4): the keys and the Latin script ----
  "uz.keys.group": "Буквы узбекского",
  "uz.keys.insert": "Вставить {ch}",
  "uz.latin": "Пишите латиницей: oʻ, gʻ, sh, ch.",
  "uz.rp.placeholder": "Напишите латиницей…",
  "err.ANSWER_INVALID.script": "Ответ не принят: пишите латиницей.",
  // ---- onboarding «Какой язык учим?» ----
  "ob.lang.uz.note": "Латиница, звуки oʻ, gʻ, q · с нуля до B1",
  "ob.lang.failed.skip.uz": "Продолжить с узбекским",
  // ---- the texts that name the studied language ----
  "ob.goal.title.uz": "Зачем вам узбекский?",
  "ob.goal.course.uz": "Курс: русский → узбекский",
  "ob.level.title.uz": "Как вы сейчас говорите по-узбекски?",
  "profile.pair.uz": "Русский → Узбекский",
  "inv.shareText.family.uz": "Присоединяйся к нашей семье в TilHero — будем учить узбекский вместе",
  "inv.shareText.friend.uz": "Давай учить узбекский вместе в TilHero",
  "inv.shareText.referral.uz": "Попробуй TilHero — узбекский по 20 минут в день",
  "ref.shareText.uz": "Учу узбекский в TilHero — присоединяйся по моей ссылке!",
  "pl.rp.inputLabel.uz": "Ваша реплика по-узбекски — латиницей",
  "pl.oa.label.uz": "Ваш ответ по-узбекски — латиницей",
  "pl.oa.placeholder.uz": "Salom! Men … istayman",
  "mc.pairs.left.uz": "Узбекский",
  "rv.typed.instr.uz": "Как это по-узбекски?",
  "rv.typed.label.uz": "Ваш ответ по-узбекски",
} as const;
