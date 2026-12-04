/**
 * «Сложность» of a lesson card (sprint 9, INTERNAL_API §2.3, AT-107/108/114): how learners found the lesson for a
 * period — presses of «Слишком сложно» in the lesson menu with the reasons they gave (words, grammar, speed, other,
 * none) and the answers of «Как вам урок?» in the summary (easy / ok / hard). Aggregates only (lessons
 * `GET /admin/v1/lessons/{id}/difficulty` via admin-bff, content.read | qa.read): no learners, no sessions. A failure of
 * lessons leaves the editor as it is — the block shows its own error with «Повторить».
 */
import { useCallback, useEffect, useRef, useState } from "react";
import type { LessonDifficultyStats } from "@tilhero/contracts/admin";
import { LessonQuality } from "../../api/endpoints";
import { useI18n } from "../../i18n";
import { Icon } from "../../ui/Icon";
import { LoadError } from "../../ui/LoadError";
import { Seg, Spinner } from "../../ui/kit";

export const DIFFICULTY_PERIODS = [7, 30, 90] as const;
export type DifficultyPeriod = (typeof DIFFICULTY_PERIODS)[number];
export const TOO_HARD_REASONS = ["words", "grammar", "speed", "other", "none"] as const;
const RATINGS = ["easy", "ok", "hard"] as const;

/** The period of the counters: the last N days up to now (ISO with zone — admin-bff requires it). */
export function periodOf(days: number, now = Date.now()): { from: string; to: string } {
  return { from: new Date(now - days * 86_400_000).toISOString(), to: new Date(now).toISOString() };
}

/** Shares of the answers «Как вам урок?» in whole percent (0 answers — nulls). */
export function ratingShares(s: Pick<LessonDifficultyStats, "easy" | "ok" | "hard">): Record<"easy" | "ok" | "hard", number | null> {
  const total = s.easy + s.ok + s.hard;
  const pct = (n: number) => (total ? Math.round((100 * n) / total) : null);
  return { easy: pct(s.easy), ok: pct(s.ok), hard: pct(s.hard) };
}

export function LessonDifficulty({ entityKey }: { entityKey: string }) {
  const { t, tp, fmt } = useI18n();
  const [days, setDays] = useState<DifficultyPeriod>(30);
  const [data, setData] = useState<LessonDifficultyStats | null>(null);
  const [error, setError] = useState<unknown>(null);
  const seq = useRef(0);
  const load = useCallback(async () => {
    const mine = ++seq.current;
    const p = periodOf(days);
    try {
      const d = await LessonQuality.difficulty(entityKey, p.from, p.to);
      if (mine !== seq.current) return;
      setData(d);
      setError(null);
    } catch (e) {
      if (mine === seq.current) setError(e);
    }
  }, [entityKey, days]);
  useEffect(() => {
    void load();
  }, [load]);
  const answers = data ? data.easy + data.ok + data.hard : 0;
  const shares = data ? ratingShares(data) : null;
  return (
    <section className="dif-block" aria-labelledby="dif-h" data-testid="dif-block">
      <div className="dif-h">
        <h3 className="h3 grow" id="dif-h">
          <Icon name="gauge" /> {t("dif.title")}
        </h3>
        <Seg<`${DifficultyPeriod}`> label={t("dif.period")} value={`${days}`} onChange={(v) => setDays(Number(v) as DifficultyPeriod)} testId="dif-period" items={DIFFICULTY_PERIODS.map((d) => ({ v: `${d}` as const, label: tp("dif.days", d) }))} />
      </div>
      {error && !data ? (
        <LoadError error={error} onRetry={() => void load()} testId="dif-error" />
      ) : !data ? (
        <Spinner label={t("common.loading")} />
      ) : !data.too_hard && !answers ? (
        <p className="small muted" data-testid="dif-empty">
          {t("dif.empty")}
        </p>
      ) : (
        <div className="dif-grid">
          <div className="dif-col" data-testid="dif-too-hard">
            <span className="dif-l">{t("dif.tooHard")}</span>
            <b className="dif-n" data-testid="dif-too-hard-n">
              {fmt.num(data.too_hard)}
            </b>
            <ul className="dif-reasons" aria-label={t("dif.reasons")}>
              {TOO_HARD_REASONS.map((r) => (
                <li key={r} className={data.by_reason[r] ? undefined : "muted"} data-testid={`dif-r-${r}`}>
                  {t(`dif.r.${r}`)} <b>{fmt.num(data.by_reason[r])}</b>
                </li>
              ))}
            </ul>
          </div>
          <div className="dif-col" data-testid="dif-rating">
            <span className="dif-l">
              {t("dif.rating")} · {tp("dif.answers", answers)}
            </span>
            <div className="dif-bar" role="img" aria-label={RATINGS.map((r) => `${t(`dif.${r}`)} ${data[r]}`).join(", ")}>
              {RATINGS.map((r) => (shares?.[r] ? <i key={r} className={`dif-seg ${r}`} style={{ flexGrow: data[r] }} /> : null))}
            </div>
            <ul className="dif-ratings">
              {RATINGS.map((r) => (
                <li key={r} data-testid={`dif-${r}`}>
                  <i className={`dif-dot ${r}`} aria-hidden="true" /> {t(`dif.${r}`)} <b>{fmt.num(data[r])}</b>
                  {shares?.[r] != null && <span className="xs muted"> · {shares[r]}%</span>}
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}
      <p className="xs muted">{t("dif.hint")}</p>
    </section>
  );
}
