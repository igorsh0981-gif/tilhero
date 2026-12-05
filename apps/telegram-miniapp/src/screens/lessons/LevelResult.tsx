import type { LevelCheckResult } from "@tilhero/contracts/bff";
import { useEffect } from "react";
import { levelCheckPct } from "../../domain/micro";
import { useI18n } from "../../i18n";
import { useApp } from "../../state/app";
import { haptic } from "../../tg";
import { Icon } from "../../ui/Icon";
import { Btn, cx, HERO, Hero } from "../../ui/kit";
import { Bar } from "../../ui/shell";
import { Tl } from "../../ui/zh";
import { targetOfText } from "../../domain/zh";
import { useStudy } from "../../state/study";

/**
 * The result of «Проверить уровень» (sprint 9, К9, AT-111): counted or not (8 of 10), the score, the mistakes with your
 * and the right answer (only after the check — never during it), when the next attempt is possible. Not a CEFR
 * certificate. «К урокам» — «Все уроки», where the counted level shows «можно пропустить».
 */
export function LevelResultScreen({ result: r }: { result: LevelCheckResult }) {
  const { nav, session } = useApp();
  const { t, fmt } = useI18n();
  const study = useStudy();
  const kid = session.learner.kind === "child";
  const pct = levelCheckPct(r);
  useEffect(() => {
    haptic.notify(r.passed ? "success" : "warning");
  }, [r.passed]);
  return (
    <>
      <Bar title={t("lv.res.cap", { band: study.level(r.band) })} onBack={nav.back} plainTitle />
      <main className="scroll" data-testid="level-result">
        <div className="pad stack loose">
          <div className="stack center lp-done">
            <Hero src={kid ? HERO.myatik : r.passed ? HERO.voltUp : HERO.nilu} alt="" />
            <h1 className="h1" data-testid="lv-res-title">{r.passed ? t("lv.res.passed", { band: study.level(r.band) }) : t("lv.res.failed")}</h1>
            <p className="h3" data-testid="lv-res-score">{t("lv.res.score", { c: r.correct, t: r.total })}</p>
            <div className={cx("prog lv-prog", r.passed && "ok")} role="img" aria-label={t("lv.res.score", { c: r.correct, t: r.total })}>
              <div style={{ width: `${pct}%` }} />
            </div>
            <p className="sub ink" data-testid="lv-res-note">
              {r.passed ? t("lv.res.passedNote") : t("lv.res.failedNote", { date: fmt.dateTime(r.next_attempt_at) })}
            </p>
          </div>
          {r.mistakes.length ? (
            <section className="stack tight" aria-labelledby="lv-mis" data-testid="lv-res-mistakes">
              <h2 className="sec" id="lv-mis">{t("lv.res.mistakes")}</h2>
              {r.mistakes.map((m) => (
                <div className="card stack tight" key={m.item_id} data-testid={`lv-mistake-${m.item_id}`}>
                  <b><Tl text={m.prompt_en} target={targetOfText(m.prompt_en, study.target)} pinyin={m.prompt_pinyin} /></b>
                  <dl className="ans">
                    <dt>{t("lv.res.yours")}</dt>
                    <dd>{m.your_answer ?? t("lv.res.noAnswer")}</dd>
                    <dt>{t("lv.res.right")}</dt>
                    <dd>{m.correct_answer}</dd>
                  </dl>
                </div>
              ))}
            </section>
          ) : null}
          <div className="card warn cert" role="note">
            <Icon name="shield" size={20} />
            <p className="sub ink">{t("lv.res.notCert")}</p>
          </div>
        </div>
      </main>
      <div className="foot">
        <Btn onClick={() => nav.route("all_lessons")} data-testid="lv-res-done">{t("lv.res.toLessons")}</Btn>
      </div>
    </>
  );
}
