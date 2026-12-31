import type { BadgeView, GameImage, YearOpponent, YearReview } from "@tilhero/contracts/bff";
import { useCallback, useEffect, useRef, useState, type CSSProperties, type ReactNode, type RefObject } from "react";
import {
  calendarMonths,
  DAY_STEPS,
  duelParts,
  duelTier,
  initials,
  learningRows,
  learningTotal,
  LEARN_STEPS,
  targetOf,
  tier,
  wordLang,
  WORD_STEPS,
  yearBadges,
  yearPages,
  YEAR_REVIEW,
  type LearningKind,
  type YearPage,
} from "../../domain/year";
import { DICTS, useI18n, type MessageKey } from "../../i18n";
import { useApp } from "../../state/app";
import { useLoad } from "../../state/hooks";
import { Icon, type IconName } from "../../ui/Icon";
import { Btn, Skeleton } from "../../ui/kit";
import { Bar } from "../../ui/shell";
import { AssetImg } from "../game/parts";

/**
 * «Итоги года» (31.12.2026, переделано по замечанию владельца: «красочно, показать дуэли — с кем были, где позитив»):
 * личный альбом года. Каждая страница — яркий лист своего цвета (--yr-*): наклейка-тема, похвала по числу (никогда не
 * упрёк), большое число на наклейке, картинка смысла — календарь дней, плитки занятий, слова года стикерами, герой на
 * лучах, соперники дуэлей карточками с ником, героем и счётом; конфетти — украшение (aria-hidden).
 *
 * Листание: «Дальше» / «Назад», стрелки, горизонтальный свайп; без автолистания. Заголовок новой страницы (похвала)
 * получает фокус; «Страница N из M» читается вслух, полоса прогресса — украшение. Дети — на «ты», без дуэлей. Открывается
 * само при первом входе (App.tsx), из «Профиля», заставки y2026 и кнопки рассылки.
 */
export function YearReviewScreen({ year = YEAR_REVIEW }: { year?: number }) {
  const { bff, nav, session } = useApp();
  const { t } = useI18n();
  const res = useLoad<YearReview>(() => bff.yearReview(year), [session.learner.learner_id, year]);
  // значки года — украшение страницы «Игра»: без них страница показывается без ряда значков
  const badges = useLoad<BadgeView[]>(() => bff.gameBadges().then((b) => yearBadges(b.items, year), () => []), [session.learner.learner_id, year]);
  return (
    <>
      <Bar title={t("yr.title", { year })} onBack={nav.back} />
      <main className="scroll yr" data-testid="year-review">
        {res.data ? (
          <Story y={res.data} badges={badges.data ?? []} />
        ) : res.loading ? (
          <div className="pad"><Skeleton lines={6} /></div>
        ) : (
          <div className="pad stack">
            <p className="sub" role="alert">{t("yr.error")}</p>
            <Btn onClick={() => void res.reload()} data-testid="yr-retry">{t("c.retry")}</Btn>
          </div>
        )}
      </main>
    </>
  );
}

function Story({ y, badges }: { y: YearReview; badges: BadgeView[] }) {
  const { nav, session } = useApp();
  const { t } = useI18n();
  const kid = session.learner.kind === "child";
  const pages = yearPages(y, kid);
  const [idx, setIdx] = useState(0);
  const heading = useRef<HTMLHeadingElement>(null);
  const touch = useRef<{ x: number; y: number } | null>(null);
  const moved = useRef(false);
  const last = idx >= pages.length - 1;
  const page = pages[Math.min(idx, pages.length - 1)]!;

  const go = useCallback((d: number) => {
    moved.current = true;
    setIdx((i) => Math.max(0, Math.min(pages.length - 1, i + d)));
  }, [pages.length]);
  useEffect(() => {
    if (moved.current) heading.current?.focus();
  }, [idx]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "ArrowRight") go(1);
      else if (e.key === "ArrowLeft") go(-1);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [go]);

  return (
    <div
      className="yr-story"
      data-testid="yr-story"
      data-page={page}
      onTouchStart={(e) => {
        const p = e.touches[0];
        touch.current = p ? { x: p.clientX, y: p.clientY } : null;
      }}
      onTouchEnd={(e) => {
        const s = touch.current;
        const p = e.changedTouches[0];
        touch.current = null;
        if (!s || !p) return;
        const dx = p.clientX - s.x;
        // a horizontal swipe only: a vertical move scrolls the page
        if (Math.abs(dx) > 50 && Math.abs(dx) > Math.abs(p.clientY - s.y)) go(dx < 0 ? 1 : -1);
      }}
    >
      <Confetti page={page} />
      <ol className="yr-progress" aria-hidden="true">
        {pages.map((p, i) => <li key={p} className={i <= idx ? "on" : undefined} />)}
      </ol>
      <p className="yr-vh" aria-live="polite" data-testid="yr-page-of">{t("yr.pageOf", { n: idx + 1, total: pages.length })}</p>
      <section className="yr-page" key={page} aria-labelledby="yr-h" data-testid={`yr-page-${page}`}>
        <PageBody page={page} y={y} kid={kid} badges={badges} heading={heading} onStart={() => nav.route("lessons")} />
      </section>
      <div className="yr-nav">
        {idx > 0 ? <button type="button" className="yr-btn ghost" onClick={() => go(-1)} data-testid="yr-prev">{t("yr.prev")}</button> : <span />}
        {last ? (
          <button type="button" className="yr-btn ghost" onClick={nav.back} data-testid="yr-done">{t("yr.done")}</button>
        ) : (
          <button type="button" className="yr-btn" onClick={() => go(1)} data-testid="yr-next">{idx === 0 ? t("yr.cover.cta") : t("yr.next")}</button>
        )}
      </div>
    </div>
  );
}

interface BodyProps {
  page: YearPage;
  y: YearReview;
  kid: boolean;
  badges: BadgeView[];
  heading: RefObject<HTMLHeadingElement>;
  onStart: () => void;
}

function useYearText(kid: boolean) {
  const i = useI18n();
  /** the children's variant of a text when the dictionary has it */
  const k = (key: MessageKey): MessageKey => (kid && `${key}.kid` in DICTS.ru ? (`${key}.kid` as MessageKey) : key);
  const n = (v: number) => v.toLocaleString(i.lang === "uz" ? "uz-Latn-UZ" : "ru-RU");
  return { ...i, k, n };
}

function PageBody({ page, y, kid, badges, heading, onStart }: BodyProps) {
  const { session } = useApp();
  const { t, tp, l, fmt, k, n } = useYearText(kid);
  const H = ({ children }: { children: ReactNode }) => <h2 className="yr-praise" id="yr-h" tabIndex={-1} ref={heading}>{children}</h2>;

  switch (page) {
    case "cover":
      return (
        <div className="yr-cover">
          <Kicker icon="star" text={t("yr.cover.kicker")} />
          <p className="yr-year" aria-hidden="true">{y.year}</p>
          <H>{t(k("yr.cover.title"), { year: y.year })}</H>
          <p className="yr-hand">{t(k("yr.cover.hello"), { name: session.learner.display_name })}</p>
          <Hero image={y.game?.hero?.image} testId="yr-hero" always />
          <p className="yr-soft">{t(k("yr.cover.sub"))}</p>
        </div>
      );
    case "days": {
      const d = y.days!;
      return (
        <>
          <Kicker icon="calendar" text={t("yr.days.kicker")} />
          <H>{t(k(`yr.days.praise${tier(d.active_days, DAY_STEPS)}` as MessageKey))}</H>
          <Stat value={n(d.active_days)} label={tp("yr.days.label", d.active_days)} />
          <Calendar dates={d.dates} year={y.year} />
          <div className="yr-chips">
            {d.streak_best > 0 ? <Chip icon="flame" text={t("yr.days.streak", { n: n(d.streak_best), w: tp("yr.days.word", d.streak_best) })} /> : null}
            {d.best_day ? <Chip icon="star" text={t("yr.days.best", { date: fmt.localDate(d.best_day.date), xp: n(d.best_day.xp) })} /> : null}
          </div>
        </>
      );
    }
    case "learning": {
      const le = y.learning!;
      const total = learningTotal(le);
      return (
        <>
          <Kicker icon="lessons" text={t("yr.learn.kicker")} />
          <H>{t(k(`yr.learn.praise${tier(total, LEARN_STEPS)}` as MessageKey))}</H>
          <Stat value={n(total)} label={tp("yr.learn.label", total)} />
          {le.minutes > 0 ? <Chip icon="clock" text={t("yr.learn.minutes", { n: n(le.minutes), w: tp("yr.learn.minutesWord", le.minutes) })} big /> : null}
          <ul className="yr-tiles" data-testid="yr-kinds">
            {learningRows(le).map((r, i) => (
              <li key={r.key} className="yr-tile" style={tilt(i)}>
                <Icon name={KIND_ICON[r.key]} size={22} />
                <b>{n(r.n)}</b>
                <span>{t(`yr.learn.${r.key}` as MessageKey)}</span>
              </li>
            ))}
          </ul>
          {le.pairs.length ? (
            <div className="yr-block">
              <p className="yr-soft">{t("yr.learn.langs")}</p>
              <ul className="yr-chips" data-testid="yr-langs">
                {le.pairs.map((p) => {
                  const target = targetOf(p.pair_id);
                  const key = `yr.lang.${target}` as MessageKey;
                  return (
                    <li key={p.pair_id} className="yr-chip">
                      <Icon name="lang" size={18} />
                      <span><b>{target && key in DICTS.ru ? t(key) : p.pair_id}</b> · {t("yr.learn.langN", { n: n(p.sessions), w: tp("yr.learn.word", p.sessions) })}</span>
                    </li>
                  );
                })}
              </ul>
            </div>
          ) : null}
          {le.first_at ? <p className="yr-hand">{t("yr.learn.first", { date: fmt.date(le.first_at) })}</p> : null}
        </>
      );
    }
    case "words": {
      const w = y.words!;
      return (
        <>
          <Kicker icon="book" text={t("yr.words.kicker")} />
          <H>{t(k(`yr.words.praise${tier(w.added, WORD_STEPS)}` as MessageKey))}</H>
          <Stat value={n(w.added)} label={tp("yr.words.label", w.added)} />
          {w.top.length ? (
            <div className="yr-block">
              <p className="yr-soft">{t(k("yr.words.top"))}</p>
              <ul className="yr-words" data-testid="yr-top-words">
                {w.top.slice(0, 4).map((x, i) => (
                  <li key={`${x.pair_id}:${x.text}`} className={`yr-note-card c${i % 5}`} style={tilt(i)}>
                    <span className="yr-word-text" lang={wordLang(x.pair_id)}>{x.text}</span>
                    {x.pinyin ? <span className="yr-word-py" lang="zh-Latn-pinyin">{x.pinyin}</span> : null}
                    <span className="yr-word-gloss">{l(x.gloss)}</span>
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
          {w.mastered > 0 ? (
            <div className="yr-meter" data-testid="yr-mastered">
              <p>{t(k("yr.words.mastered"), { n: n(w.mastered), total: n(w.added) })}</p>
              <span className="yr-meter-track" aria-hidden="true"><span style={{ width: `${Math.min(100, Math.round((w.mastered / Math.max(1, w.added)) * 100))}%` }} /></span>
            </div>
          ) : null}
          {w.reviews > 0 ? <Chip icon="review" text={t("yr.words.reviews", { n: n(w.reviews), w: tp("yr.words.reviewsWord", w.reviews) })} /> : null}
        </>
      );
    }
    case "game": {
      const g = y.game!;
      return (
        <>
          <Kicker icon="trophy" text={t("yr.game.kicker")} />
          <H>{t(k("yr.game.praise"), { n: g.level })}</H>
          {g.hero ? (
            <figure className="yr-hero-fig">
              <Hero image={g.hero.image} />
              <figcaption>
                <span className="yr-soft">{t(k("yr.game.heroCaption"))}</span>
                <b>{t("yr.game.hero", { name: l(g.hero.name), stage: l(g.hero.stage_name) })}</b>
              </figcaption>
            </figure>
          ) : null}
          <Stat value={n(g.xp_earned)} label={t("yr.game.label")} />
          <div className="yr-chips">
            {g.badges_earned > 0 ? <Chip icon="medal" text={t("yr.game.badges", { n: n(g.badges_earned) })} /> : null}
            {g.til_earned > 0 ? <Chip icon="coin" text={t("yr.game.tils", { n: n(g.til_earned) })} /> : null}
          </div>
          {badges.length ? (
            <div className="yr-block">
              <p className="yr-soft">{t("yr.game.badgesTitle")}</p>
              <ul className="yr-badges" data-testid="yr-badges">
                {badges.map((b, i) => (
                  <li key={b.code} style={tilt(i)}>
                    <span className="yr-badge-img"><AssetImg image={b.image} fallback={<Icon name="medal" size={28} />} /></span>
                    <span>{l(b.title)}</span>
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </>
      );
    }
    case "duels": {
      const d = y.duels!;
      const parts = duelParts(d);
      return (
        <>
          <Kicker icon="target" text={t("yr.duels.kicker")} />
          <H>{t(`yr.duels.praise${duelTier(d)}` as MessageKey)}</H>
          <Stat value={n(d.played)} label={tp("yr.duels.label", d.played)} />
          <p className="yr-record" data-testid="yr-record">
            {parts.map((p) => t("yr.duels.part", { n: n(p.n), w: tp(`yr.duels.${p.key}` as MessageKey, p.n) })).join(" · ")}
            {d.won === 0 ? <span className="yr-hand"> {t("yr.duels.rematch", { next: y.year + 1 })}</span> : null}
          </p>
          {d.opponents.length ? (
            <div className="yr-block">
              <p className="yr-soft">{t("yr.duels.rivals")}</p>
              <ul className="yr-rivals" data-testid="yr-rivals">
                {d.opponents.map((o, i) => <Rival key={o.member_id} o={o} i={i} />)}
              </ul>
            </div>
          ) : null}
          <p className="yr-hand">{t("yr.duels.note")}</p>
        </>
      );
    }
    case "end": {
      const bits: Array<{ key: string; icon: IconName; text: string }> = [];
      if (y.days && y.days.active_days > 0) bits.push({ key: "days", icon: "calendar", text: `${n(y.days.active_days)} ${tp("yr.days.word", y.days.active_days)}` });
      if (y.learning && learningTotal(y.learning) > 0) bits.push({ key: "learn", icon: "lessons", text: `${n(learningTotal(y.learning))} ${tp("yr.learn.word", learningTotal(y.learning))}` });
      if (y.words && y.words.added > 0) bits.push({ key: "words", icon: "book", text: `${n(y.words.added)} ${tp("yr.words.word", y.words.added)}` });
      if (y.game && y.game.xp_earned > 0) bits.push({ key: "xp", icon: "star", text: t("yr.end.xp", { n: n(y.game.xp_earned) }) });
      return (
        <div className="yr-end">
          <Kicker icon="gift" text={t(k("yr.end.kicker"), { year: y.year })} />
          <H>{t(k("yr.end.title"), { year: y.year })}</H>
          <ul className="yr-collage" data-testid="yr-collage">
            {bits.map((b, i) => (
              <li key={b.key} className={`c${i % 5}`} style={tilt(i + 1)}><Icon name={b.icon} size={20} />{b.text}</li>
            ))}
          </ul>
          <p className="yr-lead">{t(k("yr.end.text"), { next: y.year + 1 })}</p>
          <button type="button" className="yr-btn wide" onClick={onStart} data-testid="yr-start">{t("yr.end.cta")}</button>
        </div>
      );
    }
    case "empty":
      return (
        <div className="yr-end">
          <Kicker icon="star" text={t("yr.cover.kicker")} />
          <H>{t("yr.empty.title", { year: y.year })}</H>
          <Hero image={y.game?.hero?.image} always />
          <p className="yr-lead">{t(k("yr.empty.text"))}</p>
          <button type="button" className="yr-btn wide" onClick={onStart} data-testid="yr-start">{t("yr.end.cta")}</button>
        </div>
      );
  }
}

const KIND_ICON: Record<LearningKind, IconName> = { lessons: "lessons", scenarios: "chat", readings: "book", reviews: "review", media: "film" };

/** a small alternating tilt of stickers (−2°…2°): the album look */
function tilt(i: number): CSSProperties {
  return { "--tilt": `${[-2, 1.5, -1, 2, -1.5, 1][i % 6]}deg` } as CSSProperties;
}

function Kicker({ icon, text }: { icon: IconName; text: string }) {
  return <p className="yr-kicker"><Icon name={icon} size={16} />{text}</p>;
}

function Stat({ value, label }: { value: string; label: string }) {
  return (
    <p className="yr-stat" data-testid="yr-big">
      <span className="yr-num">{value}</span>
      <span className="yr-label">{label}</span>
    </p>
  );
}

function Chip({ icon, text, big }: { icon: IconName; text: string; big?: boolean }) {
  return <span className={big ? "yr-chip big" : "yr-chip"}><Icon name={icon} size={18} />{text}</span>;
}

/** the hero on a sunburst sticker; the picture is decoration (its name is said in the text next to it) */
function Hero({ image, testId, always }: { image: GameImage | null | undefined; testId?: string; always?: boolean }) {
  if (!image && !always) return null;
  // no hero (not chosen yet) or the picture failed: a big star on the same sticker — the page never shows a hole
  const star = <Icon name="star" size={72} />;
  return (
    <div className="yr-hero" aria-hidden="true">
      <svg className="yr-rays" viewBox="0 0 200 200" focusable="false">
        {Array.from({ length: 16 }, (_, i) => (
          <path key={i} d="M100 100 L94 0 L106 0 Z" transform={`rotate(${i * 22.5} 100 100)`} />
        ))}
        <circle cx="100" cy="100" r="62" />
      </svg>
      <span className="yr-hero-img">{image ? <AssetImg image={image} fallback={star} testId={testId} /> : star}</span>
    </div>
  );
}

function Calendar({ dates, year }: { dates: string[]; year: number }) {
  const { t, fmt } = useI18n();
  const months = calendarMonths(dates, year);
  if (!months.length) return null;
  const names = t("yr.months").split("|");
  const wd = t("yr.weekdays").split("|");
  const two = (v: number) => String(v).padStart(2, "0");
  return (
    <div className="yr-cal" role="group" aria-label={t("yr.days.calendar")} data-testid="yr-calendar">
      {months.map((m) => (
        <div key={m.month} className="yr-month">
          <p className="yr-month-name">{names[m.month]}</p>
          <div className="yr-grid" aria-hidden="true">
            {wd.map((d) => <span key={d} className="yr-wd">{d}</span>)}
          </div>
          <ul className="yr-grid">
            {m.weeks.flat().map((day, i) =>
              day == null ? <li key={`e${i}`} className="yr-day empty" aria-hidden="true" /> : (
                <li key={day} className={m.active.has(day) ? "yr-day on" : "yr-day"} aria-hidden={!m.active.has(day)} data-day={day}>
                  {m.active.has(day) ? <span className="yr-vh">{t("yr.days.active", { date: fmt.localDate(`${m.year}-${two(m.month + 1)}-${two(day)}`) })}</span> : null}
                  <span aria-hidden="true">{day}</span>
                </li>
              ),
            )}
          </ul>
        </div>
      ))}
    </div>
  );
}

function Rival({ o, i }: { o: YearOpponent; i: number }) {
  const { t, tp } = useI18n();
  const name = o.nickname ?? t("yr.duels.noNick");
  const parts = duelParts(o);
  return (
    <li className="yr-rival" style={tilt(i)} data-testid="yr-rival">
      <span className={`yr-avatar c${i % 5}`} aria-hidden="true">
        {o.hero ? <AssetImg image={o.hero.image} fallback={initials(o.nickname)} /> : initials(o.nickname)}
      </span>
      <span className="yr-rival-name">{name}</span>
      <span className="yr-rival-games">{o.played} {tp("yr.duels.games", o.played)}</span>
      <span className="yr-rival-score">{parts.map((p) => `${p.n} ${tp(`yr.duels.${p.key}` as MessageKey, p.n)}`).join(" · ")}</span>
    </li>
  );
}

/** confetti of the page: deterministic shapes in the colours of the other pages — decoration only */
const SHAPES: Array<[number, number, number, number]> = [
  // x% (0 = left edge, 100 = right edge: the piece pokes in from the edge, never over the text), y%, size, kind
  // (0 square, 1 circle, 2 strip, 3 star)
  [0, 14, 12, 3], [100, 9, 11, 1], [0, 33, 10, 0], [100, 27, 12, 2], [0, 51, 12, 1], [100, 45, 10, 3],
  [0, 69, 11, 2], [100, 63, 12, 0], [0, 86, 10, 3], [100, 80, 11, 1],
];
function Confetti({ page }: { page: YearPage }) {
  const heavy = page === "cover" || page === "end" || page === "empty";
  return (
    <div className="yr-confetti" aria-hidden="true">
      {SHAPES.filter((_, i) => heavy || i % 2 === 0).map(([x, y, s, kind], i) => (
        <svg key={i} className={`c${i % 5}`} viewBox="-10 -10 20 20" focusable="false" style={{ left: `calc(${x}% - ${s * 0.8}px)`, top: `${y}%`, width: s * 1.6, height: s * 1.6, rotate: `${i * 37}deg` }}>
          {kind === 1 ? <circle r="7" /> : kind === 2 ? <rect x="-2.5" y="-9" width="5" height="18" rx="2" /> : kind === 3 ? <path d="M0 -10 L2.6 -2.6 L10 0 L2.6 2.6 L0 10 L-2.6 2.6 L-10 0 L-2.6 -2.6 Z" /> : <rect x="-6.5" y="-6.5" width="13" height="13" rx="2" />}
        </svg>
      ))}
    </div>
  );
}
