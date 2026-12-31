import type { YearReview } from "@tilhero/contracts/bff";
import { useCallback, useEffect, useRef, useState, type ReactNode, type RefObject } from "react";
import { learningRows, targetOf, wordLang, yearPages, YEAR_REVIEW, type YearPage } from "../../domain/year";
import { DICTS, useI18n, type MessageKey } from "../../i18n";
import { useApp } from "../../state/app";
import { useLoad } from "../../state/hooks";
import { Btn, Skeleton } from "../../ui/kit";
import { Bar } from "../../ui/shell";
import { AssetImg } from "../game/parts";

/**
 * «Итоги года» (31.12.2026): the learner's own year as pages of a notebook — one big number per page written in the
 * display face, a handwritten note in pen beside it, the key words under a highlighter. Pages: cover, days, lessons and
 * minutes with the languages of the year, words (with the words of the year), XP / level / badges / the hero, duels
 * (14+), the end with «Начать урок». A section the server could not collect (null) or a zero count — no page.
 *
 * Moving: «Дальше» / «Назад» buttons, the arrow keys, a horizontal swipe; no auto-advance (the learner reads at their own
 * pace). The heading of a new page takes the focus; «Страница N из M» is read out, the progress strip is decoration.
 * Children: on «ты», no duels, no comparisons — the numbers are only the learner's own.
 */
export function YearReviewScreen({ year = YEAR_REVIEW }: { year?: number }) {
  const { bff, nav, session } = useApp();
  const { t } = useI18n();
  const res = useLoad<YearReview>(() => bff.yearReview(year), [session.learner.learner_id, year]);
  return (
    <>
      <Bar title={t("yr.title", { year })} onBack={nav.back} />
      <main className="scroll yr" data-testid="year-review">
        {res.data ? (
          <Story y={res.data} />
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

function Story({ y }: { y: YearReview }) {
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

  const start = () => nav.route("lessons");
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
      <ol className="yr-progress" aria-hidden="true">
        {pages.map((p, i) => <li key={p} className={i <= idx ? "on" : undefined} />)}
      </ol>
      <p className="yr-vh" aria-live="polite" data-testid="yr-page-of">{t("yr.pageOf", { n: idx + 1, total: pages.length })}</p>
      <section className="yr-page" key={page} aria-labelledby="yr-h" data-testid={`yr-page-${page}`}>
        <PageBody page={page} y={y} kid={kid} heading={heading} onStart={start} />
      </section>
      <div className="yr-nav">
        {idx > 0 ? <Btn variant="secondary" onClick={() => go(-1)} data-testid="yr-prev">{t("yr.prev")}</Btn> : <span />}
        {last ? (
          <Btn variant={page === "end" || page === "empty" ? "secondary" : "primary"} onClick={nav.back} data-testid="yr-done">{t("yr.done")}</Btn>
        ) : (
          <Btn onClick={() => go(1)} data-testid="yr-next">{idx === 0 ? t("yr.cover.cta") : t("yr.next")}</Btn>
        )}
      </div>
    </div>
  );
}

function PageBody({ page, y, kid, heading, onStart }: { page: YearPage; y: YearReview; kid: boolean; heading: RefObject<HTMLHeadingElement>; onStart: () => void }) {
  const { session } = useApp();
  const { t, tp, l, fmt, lang } = useI18n();
  /** the children's variant of a text when the dictionary has it */
  const k = (key: MessageKey): MessageKey => (kid && `${key}.kid` in DICTS.ru ? (`${key}.kid` as MessageKey) : key);
  const n = (v: number) => v.toLocaleString(lang === "uz" ? "uz-Latn-UZ" : "ru-RU");
  const H = ({ children }: { children: ReactNode }) => <h2 className="yr-h" id="yr-h" tabIndex={-1} ref={heading}>{children}</h2>;
  const Big = ({ v, label }: { v: number; label: string }) => (
    <H>
      <span className="yr-big" data-testid="yr-big">{n(v)}</span>
      <span className="yr-label">{label}</span>
    </H>
  );

  switch (page) {
    case "cover":
      return (
        <div className="yr-cover">
          <p className="yr-kicker hand">{t("yr.cover.kicker")}</p>
          <H>
            <span className="yr-year disp"><mark>{y.year}</mark></span>
            <span className="yr-title">{t(k("yr.cover.title"), { year: y.year })}</span>
          </H>
          <p className="yr-note hand">{t(k("yr.cover.hello"), { name: session.learner.display_name })}</p>
          {y.game?.hero ? (
            <div className="yr-hero"><AssetImg image={y.game.hero.image} fallback={null} testId="yr-hero" /></div>
          ) : null}
        </div>
      );
    case "days": {
      const d = y.days!;
      return (
        <>
          <Big v={d.active_days} label={tp("yr.days.label", d.active_days)} />
          {d.streak_best > 0 ? <p className="yr-line"><mark>{t(k("yr.days.streak"), { n: n(d.streak_best), w: tp("yr.days.word", d.streak_best) })}</mark></p> : null}
          {d.best_day ? <p className="yr-line">{t("yr.days.best", { date: fmt.localDate(d.best_day.date), xp: n(d.best_day.xp) })}</p> : null}
          <p className="yr-note hand">{t(k("yr.days.note"))}</p>
        </>
      );
    }
    case "learning": {
      const le = y.learning!;
      return (
        <>
          <Big v={le.sessions} label={tp("yr.learn.label", le.sessions)} />
          {le.minutes > 0 ? <p className="yr-line"><mark>{t("yr.learn.minutes", { n: n(le.minutes), w: tp("yr.learn.minutesWord", le.minutes) })}</mark></p> : null}
          <dl className="yr-rows">
            {learningRows(le).map((r) => (
              <div key={r.key} className="yr-row"><dt>{t(`yr.learn.${r.key}` as MessageKey)}</dt><dd>{n(r.n)}</dd></div>
            ))}
          </dl>
          {le.pairs.length ? (
            <div className="yr-langs">
              <p className="yr-sub">{t("yr.learn.langs")}</p>
              <ul className="yr-chips" data-testid="yr-langs">
                {le.pairs.map((p) => {
                  const target = targetOf(p.pair_id);
                  const key = `yr.lang.${target}` as MessageKey;
                  return (
                    <li key={p.pair_id} className="yr-chip">
                      <b>{target && key in DICTS.ru ? t(key) : p.pair_id}</b> {t("yr.learn.langN", { n: n(p.sessions), w: tp("yr.learn.word", p.sessions) })}
                    </li>
                  );
                })}
              </ul>
            </div>
          ) : null}
        </>
      );
    }
    case "words": {
      const w = y.words!;
      return (
        <>
          <Big v={w.added} label={tp("yr.words.label", w.added)} />
          {w.mastered > 0 ? <p className="yr-line"><mark>{t(k("yr.words.mastered"), { n: n(w.mastered) })}</mark></p> : null}
          {w.reviews > 0 ? <p className="yr-line">{t("yr.words.reviews", { n: n(w.reviews), w: tp("yr.words.reviewsWord", w.reviews) })}</p> : null}
          {w.top.length ? (
            <div className="yr-words">
              <p className="yr-note hand">{t(k("yr.words.top"))}</p>
              <ul data-testid="yr-top-words">
                {w.top.map((x) => (
                  <li key={`${x.pair_id}:${x.text}`} className="yr-word">
                    <span className="yr-word-text" lang={wordLang(x.pair_id)}>{x.text}</span>
                    {x.pinyin ? <span className="yr-word-py" lang="zh-Latn-pinyin">{x.pinyin}</span> : null}
                    <span className="yr-word-gloss">{l(x.gloss)}</span>
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </>
      );
    }
    case "game": {
      const g = y.game!;
      return (
        <>
          <Big v={g.xp_earned} label={t("yr.game.label")} />
          <ul className="yr-facts">
            <li>{t("yr.game.level", { n: g.level })}</li>
            {g.badges_earned > 0 ? <li>{t("yr.game.badges", { n: n(g.badges_earned) })}</li> : null}
            {g.til_earned > 0 ? <li>{t("yr.game.tils", { n: n(g.til_earned) })}</li> : null}
          </ul>
          {g.hero ? (
            <div className="yr-hero-row">
              <div className="yr-hero small"><AssetImg image={g.hero.image} fallback={null} /></div>
              <p className="yr-note hand">{t(k("yr.game.hero"), { name: l(g.hero.name), stage: l(g.hero.stage_name) })}</p>
            </div>
          ) : null}
        </>
      );
    }
    case "duels": {
      const d = y.duels!;
      return (
        <>
          <Big v={d.played} label={tp("yr.duels.label", d.played)} />
          <p className="yr-line"><mark>{t("yr.duels.won", { n: n(d.won) })}</mark></p>
          <p className="yr-note hand">{t("yr.duels.note")}</p>
        </>
      );
    }
    case "end":
      return (
        <div className="yr-end">
          <H><span className="yr-title">{t(k("yr.end.title"), { year: y.year })}</span></H>
          <p className="yr-line">{t(k("yr.end.text"), { next: y.year + 1 })}</p>
          <Btn onClick={onStart} data-testid="yr-start">{t("yr.end.cta")}</Btn>
        </div>
      );
    case "empty":
      return (
        <div className="yr-end">
          <H><span className="yr-title">{t("yr.empty.title", { year: y.year })}</span></H>
          <p className="yr-line">{t(k("yr.empty.text"))}</p>
          <Btn onClick={onStart} data-testid="yr-start">{t("yr.end.cta")}</Btn>
        </div>
      );
  }
}
