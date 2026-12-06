import type { CourseTree, DifficultyRating, LessonCard, TooHardReason, TooHardResult } from "@tilhero/contracts/bff";
import { useState } from "react";
import { ApiError, errorText } from "../../api/errors";
import { partsMinutes, ratings } from "../../domain/micro";
import { useI18n, type MessageKey } from "../../i18n";
import { useApp } from "../../state/app";
import { haptic } from "../../tg";
import { Icon } from "../../ui/Icon";
import { Btn, Chip, ErrorLine, NoBreakHyphens } from "../../ui/kit";
import { fallbackLang } from "../../ui/lc";
import { Sheet } from "../../ui/overlays";
import { useParts } from "./useParts";
import { useStudy } from "../../state/study";

/**
 * «Слишком сложно» (sprint 9, К7, AT-107): the menu of the lesson → an optional reason → the lesson goes on in the easy
 * mode, the working level is one step lower (the server decides), a simpler lesson is offered; on A0 — only the easy
 * mode. «Как вам урок?» (AT-108) in the summary: «Легко / Нормально / Сложно» once; «Сложно» offers to lower the level —
 * the same server call (telegram-bff saves «Сложно» and lowers the level of a finished lesson).
 */

const REASONS: readonly TooHardReason[] = ["words", "grammar", "speed", "other"];

/** The working level is the first level of the course (of the learner's audience): there is nothing to lower. */
export const isFirstLevel = (tree: Pick<CourseTree, "working_band" | "levels">): boolean => !!tree.working_band && !!tree.levels[0] && tree.working_band === tree.levels[0].band;

/** The result in words. In the lesson («Слишком сложно») the lesson goes on in the easy mode; in the summary («Как вам
 *  урок?» → «Снизить уровень») the lesson is over — its own texts (F9-4). */
function ResultText({ r, summary, kid }: { r: TooHardResult; summary?: boolean; kid?: boolean }) {
  const { t } = useI18n();
  const study = useStudy();
  const first = r.lesson_level === "A0" || r.band === "A0";
  const text =
    r.changed && r.band
      ? t("th.done.changed", { band: r.band ? study.level(r.band) : "" })
      : summary
        ? first
          ? t(kid ? "rt.firstKid" : "rt.first")
          : t("rt.sameLevel", { band: study.level(r.band ?? r.lesson_level) })
        : first
          ? t("th.done.same")
          : t("th.done.sameLevel", { band: study.level(r.band ?? r.lesson_level) });
  return <p className="sub ink" data-testid="th-result-text">{text}</p>;
}

/** «Наборы слов» — what to do on the first level instead of lowering it. */
function ToWordSets() {
  const { nav } = useApp();
  const { t } = useI18n();
  return (
    <Btn variant="secondary" onClick={() => nav.route("word_sets")} data-testid="rate-to-sets">
      <Icon name="book" size={18} />
      {t("ws.title")}
    </Btn>
  );
}

function Suggested({ card, onOpen }: { card: LessonCard; onOpen: () => void }) {
  const { t, l, lang } = useI18n();
  const study = useStudy();
  // the minutes by the parts — as in «Мой план» and «Все уроки» (F9-6)
  const parts = useParts([card.lesson_id]);
  return (
    <div className="card lift stack tight" data-testid="th-suggested">
      <span className="cap" data-testid="th-suggested-meta">{t("th.suggested")} · {t("plan.meta", { level: study.level(card.level), n: partsMinutes(parts.get(card.lesson_id)?.parts, card.duration_min) })}</span>
      <b className="h3" lang={fallbackLang(lang, card.title)}><NoBreakHyphens text={l(card.title)} /></b>
      <Btn variant="secondary" onClick={onOpen} data-testid="th-open">
        <Icon name="lessons" size={18} />
        {t("th.openSuggested")}
      </Btn>
    </div>
  );
}

/** The sheet of the lesson menu. `onApplied` — the session changed (easy mode): re-read it; `onOpen` — the simpler lesson. */
export function TooHardSheet(props: { sessionId: string; kid: boolean; onClose: () => void; onApplied: () => void; onOpen: (lessonId: string) => void }) {
  const { bff } = useApp();
  const { t, fmt } = useI18n();
  const [reason, setReason] = useState<TooHardReason | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [res, setRes] = useState<TooHardResult | null>(null);
  const go = async () => {
    setBusy(true);
    setError(null);
    try {
      const r = await bff.tooHard(props.sessionId, reason);
      setRes(r);
      haptic.notify("success");
      props.onApplied();
    } catch (e) {
      setError(errorText(e, t, fmt.mmss));
    } finally {
      setBusy(false);
    }
  };
  if (res) {
    return (
      <Sheet title={t("th.done.title")} onClose={props.onClose} testId="th-sheet-done">
        <ResultText r={res} />
        {res.suggested ? <Suggested card={res.suggested} onOpen={() => props.onOpen(res.suggested!.lesson_id)} /> : null}
        <Btn onClick={props.onClose} data-testid="th-stay">{res.suggested ? t("th.stay") : t("th.continue")}</Btn>
      </Sheet>
    );
  }
  return (
    <Sheet title={t("th.title")} onClose={props.onClose} testId="th-sheet">
      <p className="sub ink">{t(props.kid ? "th.textKid" : "th.text")}</p>
      <p className="lb" id="th-why">{t("th.why")}</p>
      <div className="chips" role="group" aria-labelledby="th-why" data-testid="th-reasons">
        {REASONS.map((r) => (
          <Chip key={r} on={reason === r} label={t(`th.reason.${r}` as MessageKey)} onClick={() => setReason(reason === r ? null : r)} />
        ))}
      </div>
      <ErrorLine text={error} />
      <div className="stack tight">
        <Btn busy={busy} onClick={() => void go()} data-testid="th-go">{t("th.go")}</Btn>
        <Btn variant="secondary" disabled={busy} onClick={props.onClose} data-testid="th-cancel">{t("th.cancel")}</Btn>
      </div>
    </Sheet>
  );
}

/**
 * «Как вам урок?» under the summary of a finished lesson. «Сложно» offers to lower the level — unless the working level is
 * already the first of the course (nothing to lower: a repeat of the lesson or «Наборы слов» instead). A rating already
 * saved (409 DIFFICULTY_ALREADY_SET, e.g. the app was reopened) — «Спасибо», not an error.
 */
export function RateLesson({ sessionId, kid, onOpen }: { sessionId: string; kid: boolean; onOpen: (lessonId: string) => void }) {
  const { bff } = useApp();
  const { t, fmt } = useI18n();
  const [rated, setRated] = useState<DifficultyRating | null>(() => ratings.get(sessionId) as DifficultyRating | null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [offer, setOffer] = useState<"lower" | "first" | null>(null);
  const [declined, setDeclined] = useState(false);
  const [res, setRes] = useState<TooHardResult | null>(null);
  const rate = async (r: DifficultyRating) => {
    setBusy(r);
    setError(null);
    try {
      // «Сложно»: is there a level to lower to? (the course tree — a decoration: a failure offers to lower as before)
      const [, tree] = await Promise.all([bff.rateLesson(sessionId, r), r === "hard" ? bff.courseTree().catch(() => null) : Promise.resolve(null)]);
      ratings.set(sessionId, r);
      setRated(r);
      setOffer(r === "hard" ? (tree && isFirstLevel(tree) ? "first" : "lower") : null);
      haptic.selection();
    } catch (e) {
      if (e instanceof ApiError && e.code === "DIFFICULTY_ALREADY_SET") {
        const saved = (typeof e.details.rating === "string" ? e.details.rating : r) as DifficultyRating;
        ratings.set(sessionId, saved);
        setRated(saved);
      } else setError(errorText(e, t, fmt.mmss));
    } finally {
      setBusy(null);
    }
  };
  const lower = async () => {
    setBusy("lower");
    setError(null);
    try {
      setRes(await bff.tooHard(sessionId, null));
      setOffer(null);
    } catch (e) {
      setError(errorText(e, t, fmt.mmss));
    } finally {
      setBusy(null);
    }
  };
  return (
    <section className="card stack tight" aria-labelledby="rt-h" data-testid="rate-lesson">
      <h2 className="h3" id="rt-h">{t(kid ? "rt.titleKid" : "rt.title")}</h2>
      {rated ? (
        <p className="sub ink" role="status" data-testid="rate-thanks">{t("rt.thanks")}</p>
      ) : (
        <div className="rate-row" role="group" aria-labelledby="rt-h">
          {(["easy", "ok", "hard"] as const).map((r) => (
            <Btn key={r} variant="secondary" busy={busy === r} disabled={!!busy} onClick={() => void rate(r)} data-testid={`rate-${r}`}>
              {t(`rt.${r}` as MessageKey)}
            </Btn>
          ))}
        </div>
      )}
      {offer === "first" ? (
        <div className="stack tight" data-testid="rate-first">
          <p className="sub ink" data-testid="th-result-text">{t(kid ? "rt.firstKid" : "rt.first")}</p>
          <ToWordSets />
        </div>
      ) : null}
      {offer === "lower" && !declined && !res ? (
        <div className="stack tight" data-testid="rate-offer">
          <p className="sub ink">{t("rt.offer")}</p>
          <div className="duo">
            <Btn variant="secondary" disabled={!!busy} onClick={() => setDeclined(true)} data-testid="rate-no">{t("rt.noThanks")}</Btn>
            <Btn busy={busy === "lower"} onClick={() => void lower()} data-testid="rate-lower">{t("rt.lower")}</Btn>
          </div>
        </div>
      ) : null}
      {res ? (
        <div className="stack tight" data-testid="rate-lowered">
          <ResultText r={res} summary kid={kid} />
          {res.suggested ? <Suggested card={res.suggested} onOpen={() => onOpen(res.suggested!.lesson_id)} /> : !res.changed && (res.lesson_level === "A0" || res.band === "A0") ? <ToWordSets /> : null}
        </div>
      ) : null}
      <ErrorLine text={error} />
    </section>
  );
}
