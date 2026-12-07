/**
 * The duels of one learner in the «Сообщество» tab of the learner card (league.read): every duel the learner
 * challenged or was challenged to, newest first, in any status — the date, who challenged, the opponent (a link to
 * their learner card), the score from the learner's side, the outcome for the learner and the status; a row opens the
 * duel card in «Лиги и дуэли». Only duels the server accepted are here: a challenge refused before it was created (a
 * pair without duels, a limit) leaves no row. Small and in the main chunk with the learner card.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import type { AdminDuelRow } from "@tilhero/contracts/admin";
import { Leagues } from "../../api/endpoints";
import { useI18n, type MessageKey } from "../../i18n";
import { shortId } from "../../lib/ids";
import { useNav } from "../../shell/navctx";
import { LoadError } from "../../ui/LoadError";
import { Btn, Empty, Pill, Spinner } from "../../ui/kit";
import { DUEL_TONE } from "./model";

type Role = "challenger" | "opponent";
type Outcome = "win" | "loss" | "draw" | "none";

/** the learner's side of a duel (null — anonymized by the deletion saga, or not this learner's duel) */
export const roleOf = (d: Pick<AdminDuelRow, "challenger_user_id" | "opponent_user_id">, userId: string): Role | null => {
  const me = userId.toLowerCase();
  if (d.challenger_user_id?.toLowerCase() === me) return "challenger";
  if (d.opponent_user_id?.toLowerCase() === me) return "opponent";
  return null;
};

/** the outcome for the learner: only a finished duel with a result has one */
export const outcomeOf = (d: Pick<AdminDuelRow, "result">, role: Role | null): Outcome | null => {
  if (!d.result || !role) return null;
  if (d.result === "draw" || d.result === "none") return d.result;
  return d.result === role ? "win" : "loss";
};

const OUTCOME_TONE = { win: "good", loss: "bad", draw: "neutral", none: "neutral" } as const;

export function LearnerDuels({ id }: { id: string }) {
  const { t, fmt } = useI18n();
  const { navigate } = useNav();
  const [rows, setRows] = useState<AdminDuelRow[] | null>(null);
  const [cursor, setCursor] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const req = useRef(0);
  const load = useCallback(
    async (more?: string | null) => {
      const n = ++req.current;
      try {
        const page = await Leagues.duels("", more ?? null, id);
        if (n !== req.current) return;
        setRows((xs) => (more && xs ? [...xs, ...page.items] : page.items));
        setCursor(page.next_cursor);
        setError(null);
      } catch (e) {
        if (n === req.current) setError(e);
      }
    },
    [id],
  );
  useEffect(() => {
    void load();
  }, [load]);

  const score = (x: { correct: number; total: number } | null) => (x ? `${x.correct}/${x.total}` : "—");
  return (
    <section className="stack" aria-labelledby="lc-duels-h" data-testid="lc-duels">
      <h3 className="h3" id="lc-duels-h">
        {t("duel.ofLearner")}
      </h3>
      {error && !rows ? (
        <LoadError error={error} onRetry={() => void load()} />
      ) : !rows ? (
        <Spinner label={t("common.loading")} />
      ) : rows.length ? (
        <div className="table-wrap">
          <table className="tbl compact" data-testid="lc-duel-rows">
            <caption className="sr-only">{t("duel.ofLearner")}</caption>
            <thead>
              <tr>
                <th scope="col">{t("col.created")}</th>
                <th scope="col">{t("duel.col.who")}</th>
                <th scope="col">{t("duel.opponent")}</th>
                <th scope="col">{t("duel.col.scoreMine")}</th>
                <th scope="col">{t("duel.col.outcome")}</th>
                <th scope="col">{t("col.status")}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((d) => {
                const role = roleOf(d, id);
                const other = role === "challenger" ? d.opponent_user_id : d.challenger_user_id;
                const out = outcomeOf(d, role);
                const mine = role ? d.scores[role] : null;
                const theirs = role ? d.scores[role === "challenger" ? "opponent" : "challenger"] : null;
                return (
                  <tr key={d.duel_id} data-testid={`lc-duel-${d.duel_id}`} data-status={d.status} data-role={role ?? ""}>
                    <td className="small nowrap">
                      <button type="button" className="tr" onClick={() => navigate("leagues", `duels/${d.duel_id}`)} aria-label={t("duel.duelT", { id: shortId(d.duel_id, 8, 4) })} data-testid={`lc-duel-open-${d.duel_id}`}>
                        {fmt.dateTime(d.created_at)}
                      </button>
                    </td>
                    <td className="small">{role ? t(`duel.role.${role}` as MessageKey) : "—"}</td>
                    <td className="small">
                      {other ? (
                        <button type="button" className="tr mono" title={other} onClick={() => navigate("users", other)} data-testid={`lc-duel-opp-${d.duel_id}`}>
                          {shortId(other, 8, 4)}
                        </button>
                      ) : (
                        <span className="tag plain">{t("soc.anon")}</span>
                      )}
                    </td>
                    <td className="small num nowrap">{d.status === "finished" ? `${score(mine)} : ${score(theirs)}` : "—"}</td>
                    <td className="small">
                      {out ? <Pill tone={OUTCOME_TONE[out]}>{t(`duel.out.${out}` as MessageKey)}</Pill> : <span className="muted">—</span>}
                      {d.technical && out && <span className="xs muted block">{t("duel.technical")}</span>}
                    </td>
                    <td>
                      <Pill tone={DUEL_TONE[d.status]}>{t(`dst.${d.status}` as MessageKey)}</Pill>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : (
        <Empty icon="zap" title={t("duel.ofLearnerNone")} text={t("duel.ofLearnerNoneT")} testId="lc-duels-none" />
      )}
      {cursor && (
        <div className="more-row">
          <Btn size="sm" icon="down" label={t("common.loadMore")} onClick={() => void load(cursor)} testId="lc-duels-more" />
        </div>
      )}
    </section>
  );
}
