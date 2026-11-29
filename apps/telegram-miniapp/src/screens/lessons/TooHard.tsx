import type { DifficultyRating, LessonCard, TooHardReason, TooHardResult } from "@tilhero/contracts/bff";
import { useState } from "react";
import { errorText } from "../../api/errors";
import { ratings } from "../../domain/micro";
import { useI18n, type MessageKey } from "../../i18n";
import { useApp } from "../../state/app";
import { haptic } from "../../tg";
import { Icon } from "../../ui/Icon";
import { Btn, Chip, ErrorLine, NoBreakHyphens } from "../../ui/kit";
import { Sheet } from "../../ui/overlays";

/**
 * «Слишком сложно» (sprint 9, К7, AT-107): the menu of the lesson → an optional reason → the lesson goes on in the easy
 * mode, the working level is one step lower (the server decides), a simpler lesson is offered; on A0 — only the easy
 * mode. «Как вам урок?» (AT-108) in the summary: «Легко / Нормально / Сложно» once; «Сложно» offers to lower the level —
 * the same server call (telegram-bff saves «Сложно» and lowers the level of a finished lesson).
 */

const REASONS: readonly TooHardReason[] = ["words", "grammar", "speed", "other"];

function ResultText({ r }: { r: TooHardResult }) {
  const { t } = useI18n();
  const text = r.changed && r.band ? t("th.done.changed", { band: r.band }) : r.lesson_level === "A0" || r.band === "A0" ? t("th.done.same") : t("th.done.sameLevel", { band: r.band ?? r.lesson_level });
  return <p className="sub ink" data-testid="th-result-text">{text}</p>;
}

function Suggested({ card, onOpen }: { card: LessonCard; onOpen: () => void }) {
  const { t, l } = useI18n();
  return (
    <div className="card lift stack tight" data-testid="th-suggested">
      <span className="cap">{t("th.suggested")} · {t("plan.meta", { level: card.level, n: card.duration_min })}</span>
      <b className="h3"><NoBreakHyphens text={l(card.title)} /></b>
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

/** «Как вам урок?» under the summary of a finished lesson. */
export function RateLesson({ sessionId, kid, onOpen }: { sessionId: string; kid: boolean; onOpen: (lessonId: string) => void }) {
  const { bff } = useApp();
  const { t, fmt } = useI18n();
  const [rated, setRated] = useState<DifficultyRating | null>(() => ratings.get(sessionId) as DifficultyRating | null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [offer, setOffer] = useState(false);
  const [declined, setDeclined] = useState(false);
  const [res, setRes] = useState<TooHardResult | null>(null);
  const rate = async (r: DifficultyRating) => {
    setBusy(r);
    setError(null);
    try {
      await bff.rateLesson(sessionId, r);
      ratings.set(sessionId, r);
      setRated(r);
      setOffer(r === "hard");
      haptic.selection();
    } catch (e) {
      setError(errorText(e, t, fmt.mmss));
    } finally {
      setBusy(null);
    }
  };
  const lower = async () => {
    setBusy("lower");
    setError(null);
    try {
      setRes(await bff.tooHard(sessionId, null));
      setOffer(false);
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
      {offer && !declined && !res ? (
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
          <ResultText r={res} />
          {res.suggested ? <Suggested card={res.suggested} onOpen={() => onOpen(res.suggested!.lesson_id)} /> : null}
        </div>
      ) : null}
      <ErrorLine text={error} />
    </section>
  );
}
