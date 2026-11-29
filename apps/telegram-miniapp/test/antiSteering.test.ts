/**
 * Sprint 8 — anti-steering (owner decision В1, PLAN decision 3, AT-100): inside the Mini App digital goods are sold for
 * Telegram Stars only. Neither the code, nor the RU / UZ dictionaries, nor `public/`, nor the build (`dist/`) carry the
 * address of the payment site, links to it, the names of the other payment providers (Payme, Click, Uzum), prices in
 * sums / tiyins or words about «another way to pay» / «cheaper on the site» — nor hints without names that the payment is
 * different elsewhere: «здесь — оплата…», «в приложении оплата…», «только Telegram Stars», «прямо в TilHero» and the
 * Uzbek «bu yerda toʻlov», «ilovada toʻlov», «faqat Telegram Stars», «TilHero ichida» (review F8-3). The texts telegram-bff
 * puts into the errors of the Mini App channel (ErrorBody.message) are held to the same rules.
 *
 * The build: `npm run build` first (CI — stream I). Without `dist/` the build part is skipped, unless
 * `ANTI_STEERING_REQUIRE_DIST=1` (CI) — then a missing build fails the test.
 */
import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative, resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { ru } from "../src/i18n/ru";
import { uz } from "../src/i18n/uz";

const ROOT = resolve(__dirname, "..");
const DIST = join(ROOT, "dist");
const TEXT_EXT = /\.(ts|tsx|js|mjs|cjs|css|html|json|svg|txt|md|webmanifest)$/;

/** What must never appear in the Mini App (any case; word-like boundaries so «PAYMENTS» or «onClick» do not count). */
export const STEERING: ReadonlyArray<[string, RegExp]> = [
  ["Payme", /(?<![a-z])(payme|paycom)(?![a-z])/i],
  ["Click (provider)", /\bClick\b|click\.uz|my\.click/],
  ["Uzum", /(?<![a-z])uzum(?![a-z])/i],
  ["sums / tiyins", /(?<![\p{L}\d_])сум(?!\p{L})|(?<![a-z])so[ʻ'’`]m(?![a-z])|\bUZS\b|tiyin|тийин|amount_tiyin|price_tiyin/iu],
  ["the payment site", /web-?pay|\/web\/v1|pay\.tilhero|WEB_PAY|contracts\/web\b/i],
  [
    "another way / cheaper / the site",
    /друг\p{L}*\s+способ\p{L}*|дешевле|на\s+сайт\p{L}*|сайт\p{L}*\s+оплат|оплат\p{L}*\s+на\s+сайт|boshqa\s+(?:usul|yo[ʻ'’`]l|to[ʻ'’`]lov)|arzonroq|(?<!\p{L})sayt\p{L}*/iu,
  ],
  // review F8-3: no names, but «here / in the app / only Stars» implies that elsewhere the payment is different
  [
    "a hint at another payment channel",
    /здесь\s*[—–-]?\s*(?:\p{L}+\s+){0,3}оплат|в\s+приложении\s*[—–-]?\s*(?:\p{L}+\s+){0,3}оплат|оплат\p{L}*\s+(?:только\s+)?в\s+приложении|только\s+(?:через\s+|за\s+|в\s+)?(?:telegram\s+stars|звёзд|звезд)|прямо\s+в\s+(?:tilhero|приложени)|bu\s+yerda\s*[—–-]?\s*(?:\p{L}+\s+){0,4}to[ʻ'’`]lov|ilova(?:da|sida|\s+ichida)\s*[—–-]?\s*(?:\p{L}+\s+){0,4}to[ʻ'’`]lov|faqat\s+(?:telegram\s+stars|yulduz)|tilhero\s+ichida(?!\p{L})|ilova(?:ning)?\s+o[ʻ'’`]zida|ilova\s+ichida(?!\p{L})/iu,
  ],
];

/** The phrases of review F8-3 (and their kin) — the patterns above must catch every one of them. */
export const STEERING_SAMPLES = [
  "Здесь — оплаты звёздами Telegram Stars.",
  "Здесь оплата — звёздами Telegram Stars.",
  "В приложении оплата — только Telegram Stars",
  "Оплата только через Telegram Stars",
  "Оформите «Плюс» прямо в TilHero",
  "Оформите «Плюс» за звёзды Telegram прямо в приложении.",
  "оплатите другим способом",
  "Другой способ оплаты",
  "дешевле на сайте",
  "Bu yerda — Telegram Stars yulduzlari bilan toʻlovlar.",
  "Bu yerda toʻlov — Telegram Stars yulduzlari bilan.",
  "Ilovada toʻlov — faqat Telegram Stars",
  "«Plus»ni TilHero ichida rasmiylashtiring",
  "«Plus»ni ilovaning oʻzida rasmiylashtiring",
  "boshqa usul bilan toʻlang",
  "saytda arzonroq",
];
/** In the dictionaries any «click» is forbidden (the texts never speak of clicking — «нажмите»). */
const DICT_EXTRA: [string, RegExp] = ["click (any)", /(?<![a-z])click(?![a-z])/i];

function filesOf(dir: string): string[] {
  if (!existsSync(dir)) return [];
  const out: string[] = [];
  for (const name of readdirSync(dir)) {
    const p = join(dir, name);
    if (statSync(p).isDirectory()) out.push(...filesOf(p));
    else if (TEXT_EXT.test(name)) out.push(p);
  }
  return out;
}

function hits(files: string[]): string[] {
  const out: string[] = [];
  for (const f of files) {
    const text = readFileSync(f, "utf8");
    for (const [what, re] of STEERING) {
      const m = re.exec(text);
      if (m) out.push(`${relative(ROOT, f)}: ${what} «${text.slice(Math.max(0, m.index - 30), m.index + m[0].length + 30).replace(/\s+/g, " ")}»`);
    }
  }
  return out;
}

describe("anti-steering: the Mini App knows no other way to pay", () => {
  it("the patterns catch the hints of review F8-3 (the guard is not vacuous) and pass the neutral texts", () => {
    const missed = STEERING_SAMPLES.filter((s) => !STEERING.some(([, re]) => re.test(s)));
    expect(missed).toEqual([]);
    for (const ok of [
      "Покупки за Telegram Stars и продления подписки.",
      "Оплата — звёздами Telegram Stars, в окне Telegram.",
      "Оплата звёздами работает в приложении Telegram. Обновите Telegram и откройте TilHero снова.",
      "Отключить можно здесь или в настройках Telegram.",
      "Bu CEFR sertifikati emas — TilHero ichidagi taxminiy baho.",
      "Ota-onangizdan TilHero ilovasida rozilikni tasdiqlashni soʻrang.",
    ]) {
      expect(STEERING.filter(([, re]) => re.test(ok)).map(([what]) => what), ok).toEqual([]);
    }
  });

  it("dictionaries RU / UZ: no provider names, sums, the site, «другим способом / дешевле», no «здесь / в приложении / только Stars»", () => {
    const bad: string[] = [];
    for (const [lang, dict] of [["ru", ru], ["uz", uz]] as const) {
      for (const [key, value] of Object.entries(dict)) {
        for (const [what, re] of [...STEERING, DICT_EXTRA]) if (re.test(value)) bad.push(`${lang} ${key}: ${what} «${value}»`);
      }
    }
    expect(bad).toEqual([]);
  });

  it("the payment texts speak of Telegram Stars only", () => {
    const pay = Object.entries(ru).filter(([k]) => k.startsWith("bill.") || k.startsWith("err.") && /PAY|STARS|ORDER|PROVIDER|BILLING/.test(k));
    expect(pay.length).toBeGreaterThan(20);
    const values = pay.map(([, v]) => v).join("\n");
    expect(values).toMatch(/Telegram Stars/);
    expect(values).not.toMatch(/карт[аоу]|card|банк|bank/i);
  });

  it("source, index.html and public/: no address, link or name of another payment, no sums", () => {
    const files = [...filesOf(join(ROOT, "src")), ...filesOf(join(ROOT, "public")), join(ROOT, "index.html")];
    expect(files.length).toBeGreaterThan(100);
    expect(hits(files)).toEqual([]);
  });

  it("the only way to pay — Telegram.WebApp.openInvoice through src/tg/invoice.ts; no window.open / openLink of payments", () => {
    const src = filesOf(join(ROOT, "src")).filter((f) => !f.includes(`${join("src", "tg")}`));
    const invoiceCalls = src.filter((f) => /\.openInvoice\s*\(/.test(readFileSync(f, "utf8")));
    expect(invoiceCalls.map((f) => relative(ROOT, f))).toEqual([]);
    const tg = readFileSync(join(ROOT, "src", "tg", "invoice.ts"), "utf8");
    expect(tg).toMatch(/wa\.openInvoice!\(url, done\)/);
    expect(tg).toMatch(/\^https:\\\/\\\/t\\\.me\\\//);
  });

  // the texts of telegram-bff for the Mini App channel: ErrorBody.message of /v1/billing/* (the screen shows its own words by
  // the code, but the API answer is held to the same rules — INTERNAL_API §0.2); its own test: services/telegram-bff
  const BFF_SRC = resolve(ROOT, "..", "..", "services", "telegram-bff", "src");
  it.skipIf(!existsSync(BFF_SRC))("telegram-bff: the texts of /v1/billing/* errors — none of it either", () => {
    const files = [join(BFF_SRC, "contractBilling.ts"), join(BFF_SRC, "routes", "billing.ts")];
    const texts = files.flatMap((f) =>
      [...readFileSync(f, "utf8").matchAll(/"((?:[^"\\\n]|\\.)*)"/g)].map((m) => m[1]!).filter((s) => /[А-Яа-яЁё]/.test(s)),
    );
    expect(texts.length).toBeGreaterThan(20);
    expect(texts).toContain("Подписка Telegram Stars уже оформлена");
    const bad = texts.flatMap((s) => STEERING.filter(([, re]) => re.test(s)).map(([what]) => `${what} «${s}»`));
    expect(bad).toEqual([]);
  });

  const requireDist = process.env.ANTI_STEERING_REQUIRE_DIST === "1";
  it.skipIf(!requireDist && !existsSync(join(DIST, "index.html")))("the build dist/: none of it either", () => {
    expect(existsSync(join(DIST, "index.html")), "run `npm run build` first").toBe(true);
    const files = filesOf(DIST);
    expect(files.some((f) => f.endsWith(".js"))).toBe(true);
    // sprint 9: screens are lazy chunks — every chunk the build can load (index.html, static and dynamic imports of every
    // chunk) is among the scanned files, so a screen fetched later is checked as well as the start bundle
    const scanned = new Set(files.map((f) => relative(DIST, f).split("\\").join("/")));
    const js = [...scanned].filter((f) => f.endsWith(".js"));
    expect(js.length, "the build is split into chunks").toBeGreaterThan(20);
    const referenced = new Set<string>();
    for (const m of readFileSync(join(DIST, "index.html"), "utf8").matchAll(/(?:src|href)="\/(assets\/[^"]+\.js)"/g)) referenced.add(m[1]!);
    for (const f of js) {
      for (const m of readFileSync(join(DIST, f), "utf8").matchAll(/(?:\bfrom\s*|\bimport\s*\(?\s*)["']\.\/([^"']+\.js)["']/g)) referenced.add(`assets/${m[1]}`);
    }
    expect([...referenced].filter((f) => !scanned.has(f))).toEqual([]);
    expect(js.filter((f) => f.startsWith("assets/") && !referenced.has(f) && !/^assets\/index-/.test(f))).toEqual([]);
    expect(hits(files)).toEqual([]);
    // the build does contain the Stars payment (the guard above is not vacuous)
    expect(files.some((f) => f.endsWith(".js") && readFileSync(f, "utf8").includes("Telegram Stars"))).toBe(true);
  });
});
