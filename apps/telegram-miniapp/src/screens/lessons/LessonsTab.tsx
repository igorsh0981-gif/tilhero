import type { LessonHistoryItem, LessonPartsInfo } from "@tilhero/contracts/bff";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { errorText } from "../../api/errors";
import { completedMark, isOpen, planLists } from "../../domain/lessons";
import { cardIds, partsMinutes } from "../../domain/micro";
import { useI18n, type MessageKey } from "../../i18n";
import { useApp } from "../../state/app";
import { useLoad } from "../../state/hooks";
import { Icon } from "../../ui/Icon";
import { Btn, ErrorLine, Margin, NavRow, NoBreakHyphens, Pill, Seg, Skeleton } from "../../ui/kit";
import { ReasonPills, Stages } from "../plan/PlanScreen";
import { ActiveCard } from "./ActiveCard";
import { AllLessons, useParts } from "./AllLessons";
import { useStudy } from "../../state/study";
import { LanguageHead } from "../profile/languageSwitch";
import { fallbackLang, Lc } from "../../ui/lc";

type LessonsView = "plan" | "all";
/** The view survives opening a lesson and coming back (the tab root unmounts under a pushed screen) — per learner. */
const memory: { learner: string | null; view: LessonsView } = { learner: null, view: "plan" };

/** «Слова 5 · Фразы 4 · Диалог 6 мин» — the parts of a short lesson on a card (sprint 9). */
function PartsLine({ info }: { info: LessonPartsInfo }) {
  const { t } = useI18n();
  const m = (p: string) => info.parts.find((x) => x.part === p)?.minutes ?? 0;
  return <p className="sub small" data-testid={`ls-parts-${info.lesson_id}`}>{t("mc.partsLine", { a: m("words"), b: m("phrases"), c: m("dialogue") })}</p>;
}

/**
 * The «Уроки» tab (APP-LESS, APP-PROG-03 partly): an unfinished session («Продолжить урок»), the next lesson of the plan,
 * mandatory and optional lessons, the lessons passed («зачтено / повторить»), the history of sessions (lessons, scenarios,
 * media, reviews) with their summaries; links to «Мой план» and «Практика». Sprint 9: «Мой план» / «Все уроки» (the course
 * tree with statuses, the working level, «Проверить уровень»); the cards show the minutes of the parts of a short lesson.
 */
export function LessonsTab() {
  const { bff, nav, session, plan } = useApp();
  const { t, l, fmt, lang } = useI18n();
  const study = useStudy();
  const me = session.learner.learner_id;
  if (memory.learner !== me) Object.assign(memory, { learner: me, view: "plan" });
  // a route «Все уроки» («Что нового», a notification) opens the tab in that mode — once: the learner's own choice after it
  // is kept (the section ends with the next pushed screen, state/nav.ts)
  const [view, setViewState] = useState<LessonsView>(() => (nav.section === "all_lessons" ? (memory.view = "all") : memory.view));
  const setView = (v: LessonsView) => setViewState((memory.view = v));
  useEffect(() => {
    if (nav.section === "all_lessons") setViewState((memory.view = "all"));
  }, [nav.section]);
  const [planVersion, setPlanVersion] = useState(0);
  const active = useLoad(() => bff.activeSession(true), [me, study.pairId]);
  const tr = useLoad(() => bff.trajectory(true), [me, plan?.version, planVersion]);
  const d = tr.data;
  const lists = d ? planLists(d) : null;
  const ids = useMemo(() => (d && lists ? cardIds([d.next, ...lists.mandatory, ...lists.optional, ...d.completed]) : []), [d, lists]);
  const parts = useParts(view === "plan" ? ids : []);
  const minutes = (c: { lesson_id: string; duration_min: number }) => partsMinutes(parts.get(c.lesson_id)?.parts, c.duration_min);

  return (
    <main className="scroll" data-testid="lessons-tab">
      <div className="stack loose">
        <ActiveCard session={active.data?.session ?? null} />

        <div className="pad">
          {/* sprint 10: the studied language — «中 Китайский ▾» when more than one is available */}
          <LanguageHead />
          <Seg
            label={t("al.view")}
            value={view}
            onChange={setView}
            options={[
              { value: "plan", label: t("al.plan") },
              { value: "all", label: t("al.all") },
            ]}
            testId="ls-view"
          />
        </div>

        {view === "all" ? <AllLessons onLevelChanged={() => setPlanVersion((v) => v + 1)} /> : tr.loading && !d ? (
          <div className="pad"><Skeleton lines={3} /></div>
        ) : tr.error && !d ? (
          <div className="pad">
            <div className="card warn stack tight">
              <p className="sub ink">{t("ls.planError")}</p>
              <Btn variant="secondary" onClick={() => void tr.reload()}>{t("c.retry")}</Btn>
            </div>
          </div>
        ) : d ? (
          <>
            {!d.lessons_available ? (
              <div className="pad"><div className="card warn" data-testid="ls-unavailable"><p className="sub ink">{t("ls.unavailable")}</p></div></div>
            ) : null}
            {d.next ? (
              <Margin note={t("home.next.note")} tilt>
                <section className="card lift stack tight" aria-labelledby="ls-next" data-testid="ls-next">
                  <div className="cap" id="ls-next">{t("ls.next.cap", { level: study.level(d.next.level), n: minutes(d.next) })}</div>
                  <h2 className="h2" lang={fallbackLang(lang, d.next.title)}><NoBreakHyphens text={l(d.next.title)} /></h2>
                  <p className="sub"><Lc v={d.next.explanation} /></p>
                  <ReasonPills codes={d.next.reason_codes} />
                  {parts.get(d.next.lesson_id) ? <PartsLine info={parts.get(d.next.lesson_id)!} /> : <Stages card={d.next} />}
                  <Btn disabled={!d.lessons_available} onClick={() => nav.push({ name: "lessonCard", id: d.next!.lesson_id })} data-testid="ls-next-open">
                    <Icon name="lessons" size={18} />
                    {t("ls.next.open")}
                  </Btn>
                </section>
              </Margin>
            ) : (
              <div className="pad"><p className="sub" data-testid="ls-next-none">{t("ls.next.none")}</p></div>
            )}

            {lists!.mandatory.length ? (
              <section className="pad stack tight" aria-labelledby="ls-mand" data-testid="ls-mandatory">
                <h2 className="sec" id="ls-mand">{t("ls.mandatory")}</h2>
                <div className="list">
                  {lists!.mandatory.map((c) => (
                    <NavRow
                      key={c.lesson_id}
                      title={l(c.title)}
                      titleLang={fallbackLang(lang, c.title)}
                      note={`${t("plan.meta", { level: study.level(c.level), n: minutes(c) })}${c.reason_codes.includes("repeat") ? ` · ${t("plan.reason.repeat")}` : ""}`}
                      onClick={() => nav.push({ name: "lessonCard", id: c.lesson_id })}
                      testId={`ls-lesson-${c.lesson_id}`}
                    />
                  ))}
                </div>
              </section>
            ) : null}
            {lists!.optional.length ? (
              <section className="pad stack tight" aria-labelledby="ls-opt" data-testid="ls-optional">
                <h2 className="sec" id="ls-opt">{t("ls.optional")}</h2>
                <div className="list">
                  {lists!.optional.map((c) => (
                    <NavRow key={c.lesson_id} title={l(c.title)} titleLang={fallbackLang(lang, c.title)} note={t("plan.meta", { level: study.level(c.level), n: minutes(c) })} onClick={() => nav.push({ name: "lessonCard", id: c.lesson_id })} testId={`ls-lesson-${c.lesson_id}`} />
                  ))}
                </div>
              </section>
            ) : null}
            {d.completed.length ? (
              <section className="pad stack tight" aria-labelledby="ls-done" data-testid="ls-completed">
                <h2 className="sec" id="ls-done">{t("ls.completed")}</h2>
                <div className="list">
                  {d.completed.map((c) => {
                    const mark = completedMark(c);
                    return (
                      <button type="button" key={c.lesson_id} className="row ls-row" onClick={() => nav.push({ name: "lessonCard", id: c.lesson_id })} data-testid={`ls-done-${c.lesson_id}`}>
                        <span className="t">
                          <b><Lc v={c.title} /></b>
                          <span>{fmt.date(c.completed_at)} · {t("plan.meta", { level: study.level(c.level), n: minutes(c) })}</span>
                        </span>
                        <span className={mark === "passed" ? "v ok" : mark === "again" ? "v again" : "v"}>
                          {mark === "passed" ? <Icon name="check" size={14} stroke={3} /> : mark === "again" ? <span aria-hidden="true">↺</span> : null}
                          {t(mark === "passed" ? "ls.passed" : mark === "again" ? "ls.again" : "ls.later")}
                        </span>
                        <Icon name="chevron" size={18} stroke={2} />
                      </button>
                    );
                  })}
                </div>
              </section>
            ) : null}
          </>
        ) : null}

        {view === "plan" ? <History /> : null}

        <div className="pad">
          <div className="list">
            <NavRow title={t("ls.plan")} icon="route" onClick={() => nav.push({ name: "plan" })} testId="ls-plan" />
            <NavRow title={t("ls.practice")} icon="chat" onClick={() => nav.push({ name: "practice" })} testId="ls-practice" />
          </div>
        </div>
      </div>
    </main>
  );
}

function History() {
  const { bff, nav, session } = useApp();
  const { t, fmt } = useI18n();
  const [items, setItems] = useState<LessonHistoryItem[] | null>(null);
  const [next, setNext] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const seq = useRef(0);
  const load = useCallback(
    async (cursor: string | null) => {
      const my = ++seq.current;
      setBusy(true);
      setError(null);
      try {
        const p = await bff.sessions(null, cursor);
        if (my !== seq.current) return;
        setItems((prev) => (cursor && prev ? [...prev, ...p.items] : p.items));
        setNext(p.next_cursor);
      } catch (e) {
        if (my === seq.current) setError(errorText(e, t, fmt.mmss));
      } finally {
        if (my === seq.current) setBusy(false);
      }
    },
    [bff, t, fmt],
  );
  useEffect(() => {
    void load(null);
  }, [load, session.learner.learner_id]);

  const openItem = (h: LessonHistoryItem) => {
    if (isOpen(h)) nav.push({ name: "player", sessionId: h.session_id });
    else if (h.status === "completed") nav.push({ name: "lessonSummary", sessionId: h.session_id });
  };

  return (
    <section className="pad stack tight" aria-labelledby="ls-hist" data-testid="ls-history">
      <h2 className="sec" id="ls-hist">{t("ls.history")}</h2>
      {items === null && busy ? (
        <Skeleton lines={2} />
      ) : items && items.length ? (
        <div className="list">
          {items.map((h) => {
            const when = h.finished_at ?? h.started_at;
            const tappable = isOpen(h) || h.status === "completed";
            const content = (
              <>
                <span className="t">
                  <b><Lc v={h.title} /></b>
                  <span>
                    {t(`ls.kind.${h.kind}` as MessageKey)}
                    {when ? ` · ${fmt.date(when)}` : ""}
                    {h.minutes ? ` · ${t("c.minutesN", { n: h.minutes })}` : ""}
                  </span>
                  <span className="pills">
                    <Pill tone={h.status === "completed" ? "mute" : h.status === "cancelled" || h.status === "failed" ? "mute" : undefined}>{t(`ls.status.${h.status}` as MessageKey)}</Pill>
                    {h.outcome ? <Pill tone={h.outcome === "fail" ? "warn" : "ok"}>{t(`ls.outcome.${h.outcome}` as MessageKey)}</Pill> : null}
                    {h.passed === true ? <Pill tone="ok">{t("ls.passed")}</Pill> : h.passed === false ? <Pill tone="mute">{t("ls.again")}</Pill> : null}
                  </span>
                </span>
                {tappable ? <Icon name="chevron" size={18} stroke={2} /> : null}
              </>
            );
            return tappable ? (
              <button type="button" className="row" key={h.session_id} onClick={() => openItem(h)} data-testid={`ls-h-${h.session_id}`}>
                {content}
              </button>
            ) : (
              <div className="row" key={h.session_id} data-testid={`ls-h-${h.session_id}`}>
                {content}
              </div>
            );
          })}
        </div>
      ) : items ? (
        <p className="sub" data-testid="ls-history-empty">{t("ls.historyEmpty")}</p>
      ) : null}
      <ErrorLine text={error} />
      {error && !items ? <Btn variant="secondary" onClick={() => void load(null)}>{t("c.retry")}</Btn> : null}
      {next ? <Btn variant="secondary" busy={busy} onClick={() => void load(next)}>{t("c.more")}</Btn> : null}
    </section>
  );
}
