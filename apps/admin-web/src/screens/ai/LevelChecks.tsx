/**
 * «Контроль диалогов» → «Проверки уровня» (sprint 9, qa.read; INTERNAL_API §2.4, §6, AT-111/114): «Проверить уровень»
 * per level for a period — attempts started, finished, passed (≥ 8 of 10, the level is counted) and the mean share of
 * correct answers of the finished ones. Aggregates of lessons (`GET /admin/v1/level-checks/stats` via admin-bff): no
 * learners and no sessions — the checks are not part of the session journal. Route #/qa/level-checks.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import type { LevelCheckStats } from "@tilhero/contracts/admin";
import { LessonQuality } from "../../api/endpoints";
import { useI18n } from "../../i18n";
import { Icon } from "../../ui/Icon";
import { LoadError } from "../../ui/LoadError";
import { Empty, Pill, Spinner } from "../../ui/kit";
import { dayEnd, dayStart, lastDays } from "./model";

type Row = LevelCheckStats["levels"][number];

/** Share of passed among the finished attempts, whole percent (no finished — null). */
export const passRate = (r: Pick<Row, "finished" | "passed">): number | null => (r.finished ? Math.round((100 * r.passed) / r.finished) : null);

/** The «Всего» row: sums; the mean score weighted by the finished attempts of each level. */
export function totalOf(rows: readonly Row[]): Omit<Row, "band"> {
  const sum = (k: "attempts" | "finished" | "passed") => rows.reduce((a, r) => a + r[k], 0);
  const scored = rows.filter((r) => r.avg_score_pct != null && r.finished > 0);
  const weight = scored.reduce((a, r) => a + r.finished, 0);
  const avg = weight ? Math.round((10 * scored.reduce((a, r) => a + (r.avg_score_pct ?? 0) * r.finished, 0)) / weight) / 10 : null;
  return { attempts: sum("attempts"), finished: sum("finished"), passed: sum("passed"), avg_score_pct: avg };
}

export function LevelChecks() {
  const { t, fmt } = useI18n();
  const [range, setRange] = useState(() => lastDays(30));
  const [data, setData] = useState<LevelCheckStats | null>(null);
  const [error, setError] = useState<unknown>(null);
  const seq = useRef(0);
  const load = useCallback(async () => {
    const mine = ++seq.current;
    try {
      const d = await LessonQuality.levelChecks(dayStart(range.from), dayEnd(range.to));
      if (mine !== seq.current) return;
      setData(d);
      setError(null);
    } catch (e) {
      if (mine === seq.current) setError(e);
    }
  }, [range]);
  useEffect(() => {
    void load();
  }, [load]);
  const rows = data?.levels ?? [];
  const total = totalOf(rows);
  const score = (v: number | null) => (v == null ? "—" : fmt.pct(v));
  return (
    <section className="panel" aria-labelledby="lvc-h" data-testid="qa-levels">
      <div className="panel-h">
        <h2 className="panel-t grow" id="lvc-h">
          <Icon name="gauge" /> {t("lvc.title")}
        </h2>
        <span className="xs muted">{t("lvc.note")}</span>
      </div>
      <div className="panel-b qa-filters" role="group" aria-label={t("qa.filters")}>
        <div className="field">
          <label htmlFor="lvc-from">{t("qa.f.from")}</label>
          <input id="lvc-from" type="date" className="input" value={range.from} max={range.to || undefined} onChange={(e) => setRange((r) => ({ ...r, from: e.target.value }))} data-testid="lvc-from" />
        </div>
        <div className="field">
          <label htmlFor="lvc-to">{t("qa.f.to")}</label>
          <input id="lvc-to" type="date" className="input" value={range.to} min={range.from || undefined} onChange={(e) => setRange((r) => ({ ...r, to: e.target.value }))} data-testid="lvc-to" />
        </div>
      </div>
      {error && !data ? (
        <div className="panel-b">
          <LoadError error={error} onRetry={() => void load()} testId="lvc-error" />
        </div>
      ) : !data ? (
        <Spinner label={t("common.loading")} />
      ) : !rows.length ? (
        <Empty icon="gauge" title={t("lvc.empty")} text={t("lvc.emptyM")} testId="lvc-empty" />
      ) : (
        <div className="table-wrap">
          <table className="tbl" data-testid="lvc-rows">
            <caption className="sr-only">{t("lvc.title")}</caption>
            <thead>
              <tr>
                <th scope="col">{t("lvc.col.band")}</th>
                <th scope="col" className="r">
                  {t("lvc.col.attempts")}
                </th>
                <th scope="col" className="r">
                  {t("lvc.col.finished")}
                </th>
                <th scope="col" className="r">
                  {t("lvc.col.passed")}
                </th>
                <th scope="col" className="r">
                  {t("lvc.col.rate")}
                </th>
                <th scope="col" className="r">
                  {t("lvc.col.score")}
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => {
                const rate = passRate(r);
                return (
                  <tr key={r.band} data-testid={`lvc-${r.band}`}>
                    <th scope="row">
                      <span className="tag">{r.band}</span>
                    </th>
                    <td className="r num">{fmt.num(r.attempts)}</td>
                    <td className="r num">{fmt.num(r.finished)}</td>
                    <td className="r num">{fmt.num(r.passed)}</td>
                    <td className="r">{rate == null ? "—" : <Pill tone={rate >= 50 ? "good" : "warn"}>{fmt.pct(rate)}</Pill>}</td>
                    <td className="r num">{score(r.avg_score_pct)}</td>
                  </tr>
                );
              })}
            </tbody>
            <tfoot>
              <tr data-testid="lvc-total">
                <th scope="row">{t("lvc.total")}</th>
                <td className="r num">{fmt.num(total.attempts)}</td>
                <td className="r num">{fmt.num(total.finished)}</td>
                <td className="r num">{fmt.num(total.passed)}</td>
                <td className="r num">{passRate(total) == null ? "—" : fmt.pct(passRate(total)!)}</td>
                <td className="r num">{score(total.avg_score_pct)}</td>
              </tr>
            </tfoot>
          </table>
        </div>
      )}
      {data && (
        <p className="xs muted panel-b" data-testid="lvc-period">
          {t("lvc.period", { a: fmt.dateTime(data.from), b: fmt.dateTime(data.to) })}
        </p>
      )}
    </section>
  );
}
