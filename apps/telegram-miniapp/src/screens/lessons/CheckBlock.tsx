import type { LessonCheck, LessonCheckItem } from "@tilhero/contracts/bff";
import { checkErrorType, checkTextLang, checkTone } from "../../domain/check";
import type { Target } from "../../domain/zh";
import { useI18n, type MessageKey } from "../../i18n";
import { Icon } from "../../ui/Icon";
import { Btn, cx, ErrorLine } from "../../ui/kit";
import { Lc } from "../../ui/lc";

/**
 * Sprint 11 · stream R: «Проверка» of the summary (LessonSummary.check) — every check item of the lesson with ✓ / ✗ and
 * the score «4 из 5», at once after the lesson (no waiting for the evaluation). A wrong item: your answer → the right
 * one, the type of the mistake in plain words (not for children: no terms); «Правило урока» (the rule of the lesson,
 * folded) — once under the list when something is wrong. «Исправить ошибки» starts the wrong items once more in the
 * player (mode fix, no evaluation); its summary is the same block, «Исправлено N из M» — in the head of the summary.
 */
export function CheckBlock({ check, kid, onFix, fixing, fixError }: { check: LessonCheck; kid: boolean; onFix: () => void; fixing: boolean; fixError: string | null }) {
  const { t } = useI18n();
  const fix = check.mode === "fix";
  const tone = checkTone(check);
  const base: Target = check.lang ?? "en";
  return (
    <section className="pad stack tight" aria-labelledby="sm-ck" data-testid="sm-check" data-mode={check.mode}>
      <div className="check-head">
        <h2 className="sec" id="sm-ck">{t(fix ? "sm.check.fixTitle" : kid ? "sm.check.titleKid" : "sm.check.title")}</h2>
        {/* the fix mode says «Исправлено N из M» in the head of the summary — here only the score (review F11-7) */}
        <span className={cx("pill", tone === "all" ? "ok" : "mute")} aria-label={t("sm.check.scoreAria", { n: check.correct, m: check.total })} data-testid="sm-check-score">
          {t("sm.check.score", { n: check.correct, m: check.total })}
        </span>
      </div>
      {tone === "all" ? (
        <p className="sub ink" data-testid="sm-check-all">{t(fix ? "sm.check.fixedAll" : kid ? "sm.check.allRightKid" : "sm.check.allRight")}</p>
      ) : null}
      <ol className="check-list" data-testid="sm-check-items">
        {check.items.map((i) => (
          <CheckRow key={i.item_id} item={i} kid={kid} base={base} />
        ))}
      </ol>
      {/* review F11-7: one «Правило урока» under the list (the rule is of the lesson, not of an item) */}
      {check.rule && check.items.some((i) => !i.correct) ? (
        <details className="check-rule" data-testid="sm-check-rule">
          <summary>{t("sm.check.rule")}</summary>
          <p className="sub ink"><Lc v={check.rule} /></p>
        </details>
      ) : null}
      {!kid && !fix ? <p className="sub small">{t("sm.check.note")}</p> : null}
      {check.can_fix ? (
        <div className="stack tight">
          <ErrorLine text={fixError} />
          <Btn busy={fixing} onClick={onFix} data-testid="sm-fix">
            <Icon name="review" size={18} />
            {t("sm.check.fix")}
          </Btn>
          <p className="sub small">{t(kid ? "sm.check.fixNoteKid" : "sm.check.fixNote")}</p>
        </div>
      ) : null}
    </section>
  );
}

function CheckRow({ item: i, kid, base }: { item: LessonCheckItem; kid: boolean; base: Target }) {
  const { t } = useI18n();
  const type = checkErrorType(i, kid);
  const mark = i.correct ? t("sm.check.right") : t(kid ? "sm.check.wrongKid" : "sm.check.wrong");
  return (
    <li className={cx("check-row", i.correct ? "ok" : "no")} data-testid={`sm-check-${i.item_id}`} data-correct={i.correct}>
      <span className="check-mark" role="img" aria-label={mark} data-testid="sm-check-mark">
        <Icon name={i.correct ? "check" : "close"} size={16} stroke={3} />
      </span>
      <div className="check-body">
        <span className="sub small"><Lc v={i.instruction} /></span>
        {i.prompt_en ? <b className="check-q" lang={checkTextLang(i.prompt_en, base)}>{i.prompt_en}</b> : null}
        {i.correct ? (
          i.hinted ? <span className="sub small" data-testid="sm-check-hinted">{t("sm.hinted")}</span> : null
        ) : (
          <>
            <dl className="ans">
              <dt>{t(kid ? "sm.check.yoursKid" : "sm.yourAnswer")}</dt>
              <dd>
                {/* the answer in its language; «· с подсказкой» — the interface, outside of it (review F11-7) */}
                <span className="was" lang={i.your_answer ? checkTextLang(i.your_answer, base) : undefined} data-testid="sm-check-yours">
                  {i.your_answer ?? t("sm.noAnswer")}
                </span>
                {i.hinted ? <span className="hinted" data-testid="sm-check-yours-hinted"> · {t("sm.hinted")}</span> : null}
              </dd>
              {i.correct_answer ? (
                <>
                  {/* «Верный ответ», not «Верно» under the mark «неверно» (review F11-7) */}
                  <dt>{t(kid ? "sm.check.rightKid" : "sm.check.rightAnswer")}</dt>
                  <dd className="now" lang={checkTextLang(i.correct_answer, base)} data-testid="sm-check-right">{i.correct_answer}</dd>
                </>
              ) : null}
              {type ? (
                <>
                  <dt>{t("sm.errType")}</dt>
                  <dd data-testid="sm-check-type">{t(`ec.${type}` as MessageKey)}</dd>
                </>
              ) : null}
            </dl>
          </>
        )}
      </div>
    </li>
  );
}
