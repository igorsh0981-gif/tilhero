/** Sprint 10 (Russian): Chinese and the switch of the studied language — «Мои языки», the head of «Уроки», onboarding
 *  «Какой язык учим?», «Показывать пиньинь», «Как пишется», the texts that name the studied language (`*.zh` — the
 *  Chinese variant of a key, domain/zh.ts byTarget). Merged into ru.ts; uz.zh.ts has exactly the same keys. */
export const ruZh = {
  // ---- the names of the languages ----
  "lang.en": "Английский",
  "lang.zh": "Китайский",
  "lang.en.glyph": "Aa",
  "lang.zh.glyph": "中",
  // ---- «Показывать пиньинь» ----
  "zh.pinyin.switch": "Показывать пиньинь",
  "zh.pinyin.note": "Латиница над иероглифами: как читается слово. Хранится на этом телефоне",
  // ---- lesson texts of Chinese ----
  "zh.rp.placeholder": "Напишите иероглифами или пиньинем…",
  // ---- «Как пишется» (stroke order) ----
  "zh.strokes.btn": "Как пишется",
  "zh.strokes.btnAria": "Как пишется {w}",
  "zh.strokes.title": "Как пишется {w}",
  "zh.strokes.note": "Смотрите, в каком порядке рисуются черты каждого иероглифа",
  "zh.strokes.replay": "Ещё раз",
  "zh.strokes.close": "Понятно",
  "zh.strokes.loading": "Загружаем…",
  "zh.strokes.error": "Не получилось показать — попробуйте позже",
  "zh.strokes.aria": "Анимация порядка черт: {w}",
  "zh.rv.hanzi.instr": "Выберите, как это пишется",
  "zh.rv.pinyin.instr": "Как читается? Выберите пиньинь",
  // ---- «Мои языки» and the switch ----
  "zh.langs.text": "Учите английский и китайский по очереди. У каждого языка свой план, уровень, уроки, словарь и повторения. Серия, тилы, герои и подписка — общие.",
  "zh.langs.learn": "Учить",
  "zh.langs.learning": "Учу сейчас",
  "zh.langs.switched": "Теперь учим: {lang}",
  "zh.langs.notAvailable": "Этот язык сейчас недоступен",
  "zh.langs.only": "Пока без дуэлей, уроков вдвоём, кино и музыки, чтения и проверки произношения",
  "zh.langs.sheet": "Какой язык учим?",
  "zh.langs.headAria": "Язык курса: {lang}. Сменить",
  "zh.langs.loadError": "Не удалось загрузить языки",
  "zh.langs.more": "Все языки",
  "zh.busy.title": "Есть начатое занятие",
  "zh.busy.lesson": "«{title}» ещё не закончено. Чтобы сменить язык, закончите его или отмените.",
  "zh.busy.review": "Повторение слов ещё не закончено. Чтобы сменить язык, закончите его или отмените.",
  "zh.busy.finish": "Продолжить занятие",
  "zh.busy.cancel": "Отменить и сменить язык",
  "zh.busy.stay": "Остаться",
  // ---- onboarding «Какой язык учим?» ----
  "ob.lang.title": "Какой язык учим?",
  "ob.lang.text": "Второй язык можно добавить позже — в профиле, «Мои языки».",
  "ob.lang.en.note": "Объяснения на русском · с нуля до B1",
  "ob.lang.zh.note": "Пиньинь, тоны, иероглифы · с нуля до HSK 3",
  "ob.welcome.langNote.multi": "Язык курса выберете на следующих шагах. Язык интерфейса его не меняет.",
  "ob.welcome.title.multi": "Говорите на новом языке с ИИ-коучем",
  "ob.lang.failed": "Не удалось загрузить список языков. Проверьте интернет и повторите — или продолжайте: язык можно сменить позже в профиле, «Мои языки».",
  "ob.lang.failed.skip": "Продолжить с английским",
  "ob.lang.failed.skip.zh": "Продолжить с китайским",
  // ---- the texts that name the studied language ----
  "ob.goal.title.zh": "Зачем вам китайский?",
  "ob.goal.course.zh": "Курс: русский → китайский",
  "ob.level.title.zh": "Как вы сейчас говорите по-китайски?",
  "profile.pair.zh": "Русский → Китайский",
  "inv.shareText.family.zh": "Присоединяйся к нашей семье в TilHero — будем учить китайский вместе",
  "inv.shareText.friend.zh": "Давай учить китайский вместе в TilHero",
  "inv.shareText.referral.zh": "Попробуй TilHero — китайский по 20 минут в день",
  "ref.shareText.zh": "Учу китайский в TilHero — присоединяйся по моей ссылке!",
  "pl.rp.inputLabel.zh": "Ваша реплика по-китайски (иероглифами или пиньинем)",
  "pl.oa.label.zh": "Ваш ответ по-китайски (иероглифами или пиньинем)",
  "mc.pairs.left.zh": "Китайский",
  // ---- sections that are English only ----
  "zh.only.en": "Пока только для английского",
  "zh.only.enNote": "Чтобы открыть этот раздел, переключитесь на английский в «Мои языки».",
} as const;
