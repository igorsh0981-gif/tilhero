import type { ruYear } from "./ru.year";

/** 31.12.2026 (Uzbek, Latin script): «Yil yakunlari» — oʻquvchining shaxsiy yil yakunlari (ru.year.ts bilan bir xil
 *  kalitlar). Bolalar matnlari (`.kid`) — «sen» bilan, yumshoq, taqqoslashsiz. */
export const uzYear: Record<keyof typeof ruYear, string> = {
  "yr.title": "{year} yakunlari",
  "yr.row": "{year}-yil yakunlari",
  "yr.pageOf": "{total} sahifadan {n}-sahifa",
  "yr.next": "Keyingisi",
  "yr.prev": "Orqaga",
  "yr.done": "Tayyor",
  "yr.close": "Yakunlarni yopish",
  "yr.error": "Yakunlarni yigʻib boʻlmadi. Aloqani tekshirib, qayta urinib koʻring.",
  // ---- muqova ----
  "yr.cover.kicker": "Yil yakunlari",
  "yr.cover.title": "TilHero bilan {year}-yilingiz",
  "yr.cover.title.kid": "TilHero bilan {year}-yiling",
  "yr.cover.hello": "{name}, mana nimalarga ulgurdingiz",
  "yr.cover.hello.kid": "{name}, qara, nimalarga erishding",
  "yr.cover.cta": "Koʻrish",
  // ---- kunlar ----
  "yr.days.label": "mashgʻulotli kun",
  "yr.days.word": "kun",
  "yr.days.streak": "Eng yaxshi seriya — ketma-ket {n} {w}",
  "yr.days.streak.kid": "Sening eng yaxshi seriyang — ketma-ket {n} {w}",
  "yr.days.best": "Eng kuchli kun — {date}: {xp} XP",
  "yr.days.note": "Har bir mashgʻulot hisobga olinadi — hatto qisqasi ham.",
  "yr.days.note.kid": "Har bir mashgʻulot hisoblanadi — hatto eng qisqasi ham!",
  // ---- oʻqish ----
  "yr.learn.label": "mashgʻulot yakunlandi",
  "yr.learn.word": "mashgʻulot",
  "yr.learn.minutes": "{n} {w} amaliyot",
  "yr.learn.minutesWord": "daqiqa",
  "yr.learn.lessons": "Darslar",
  "yr.learn.scenarios": "Dialoglar",
  "yr.learn.readings": "Oʻqish",
  "yr.learn.reviews": "Dars takrorlari",
  "yr.learn.media": "Video va audio",
  "yr.learn.langs": "Yil tillari",
  "yr.learn.langN": "{n} {w}",
  "yr.lang.en": "Ingliz tili",
  "yr.lang.zh": "Xitoy tili",
  "yr.lang.uz": "Oʻzbek tili",
  // ---- soʻzlar ----
  "yr.words.label": "yangi soʻz va ibora",
  "yr.words.mastered": "Ulardan {n} tasini allaqachon puxta bilasiz",
  "yr.words.mastered.kid": "Ulardan {n} tasini allaqachon puxta bilasan",
  "yr.words.reviews": "Takrorlashda {n} ta {w}",
  "yr.words.reviewsWord": "javob",
  "yr.words.top": "Yil soʻzlari — ularni eng koʻp takrorladingiz",
  "yr.words.top.kid": "Yil soʻzlari — ularni eng koʻp takrorlading",
  // ---- yutuqlar ----
  "yr.game.label": "yil davomida XP",
  "yr.game.level": "{n}-daraja",
  "yr.game.badges": "Yil nishonlari: {n}",
  "yr.game.tils": "Topilgan tillar: {n}",
  "yr.game.hero": "Qahramoningiz — {name}, «{stage}» bosqichi",
  "yr.game.hero.kid": "Qahramoning — {name}, «{stage}» bosqichi",
  // ---- duellar ----
  "yr.duels.label": "doʻstlar bilan duel",
  "yr.duels.won": "Gʻalabalar: {n}",
  "yr.duels.note": "Duel — birga oʻrganish uchun bahona.",
  // ---- yakun ----
  "yr.end.title": "{year}-yilda biz bilan oʻrganganingiz uchun rahmat",
  "yr.end.title.kid": "{year}-yilda biz bilan oʻrganganing uchun rahmat!",
  "yr.end.text": "{next}-yilingiz qanday boʻladi? Uni qisqa darsdan boshlang.",
  "yr.end.text.kid": "{next}-yiling qanday boʻladi? Uni qisqa darsdan boshla!",
  "yr.end.cta": "Darsni boshlash",
  // ---- mashgʻulotsiz ----
  "yr.empty.title": "{year} — hali boshlanishi",
  "yr.empty.text": "Mashgʻulot qilganingizdan keyin yakunlar paydo boʻladi. Birinchi qisqa darsdan boshlang.",
  "yr.empty.text.kid": "Mashgʻulot qilganingdan keyin yakunlar paydo boʻladi. Birinchi qisqa darsdan boshla!",
};
