import { useEffect, useState } from "react";
import { useI18n } from "../../i18n";
import { useApp } from "../../state/app";
import { useStudy } from "../../state/study";
import { Btn, ErrorLine, Pill, Skeleton } from "../../ui/kit";
import { showToast } from "../../ui/overlays";
import { Bar } from "../../ui/shell";
import { PinyinSwitch } from "../../ui/zh";
import { BusySheet, PairCard, useLanguageSwitch } from "./languageSwitch";

/**
 * Profile → «Мои языки» (APP-LANG-01/02, AT-31; sprint 10 — AT-117): the pairs of the learner's audience (children do
 * not see Chinese), the active one — «Учу сейчас», the others — «Учить» (the plan of that pair; an unfinished session of
 * the current pair — «Продолжить занятие» / «Отменить и сменить язык»); unpublished pairs — «скоро». The switch
 * «Показывать пиньинь» — when Chinese is available. Sprint 11: a third language (Uzbek; children do not see it either —
 * the BFF shows a pair only to its audiences).
 */
export function MyLanguages() {
  const { nav, langs, reloadLangs } = useApp();
  const { t } = useI18n();
  const study = useStudy();
  const sw = useLanguageSwitch();
  const data = langs;
  const available = data ? data.pairs.filter((p) => p.available) : [];
  const soon = data ? data.pairs.filter((p) => !p.available) : [];
  const zh = available.some((p) => p.target === "zh");
  // sprint 11: a language beyond English and Chinese (Uzbek) — the text names no languages
  const many = available.some((p) => p.target !== "en" && p.target !== "zh");
  return (
    <>
      <Bar title={t("langs.title")} onBack={nav.back} />
      <main className="scroll" data-testid="my-languages">
        <div className="pad stack">
          <p className="sub">{available.length > 1 ? t(many ? "uz.langs.text" : "zh.langs.text") : t("langs.text")}</p>
          {!data ? (
            <LoadOrRetry reload={reloadLangs} />
          ) : available.length < 2 ? (
            // one language (English): the list as before sprint 10 — the active pair and the pairs «скоро»
            <div className="list">
              {data.pairs.map((p) => (p.available ? <ActiveRow key={p.pair_id} p={p} /> : <SoonRow key={p.pair_id} p={p} />))}
            </div>
          ) : (
            <>
              <div className="lang-list" data-testid="langs-available">
                {available.map((p) => (
                  <PairCard key={p.pair_id} p={p} active={p.pair_id === study.pairId} switching={sw.switching === p.pair_id} onLearn={() => void sw.choose(p.pair_id)} />
                ))}
              </div>
              <ErrorLine text={sw.error} />
              {soon.length ? (
                <div className="list">
                  {soon.map((p) => (
                    <SoonRow key={p.pair_id} p={p} />
                  ))}
                </div>
              ) : null}
              {zh ? (
                <section className="stack tight" aria-labelledby="langs-zh">
                  <h2 className="sec" id="langs-zh">{t("lang.zh")}</h2>
                  <div className="list">
                    <PinyinSwitch />
                  </div>
                </section>
              ) : null}
            </>
          )}
        </div>
      </main>
      <BusySheet sw={sw} />
    </>
  );
}

type Row = NonNullable<ReturnType<typeof useApp>["langs"]>["pairs"][number];
const pairCode = (p: Row) => `${p.source.toUpperCase()} → ${p.target.toUpperCase()}`;

/** The only available pair (as before sprint 10): its name, RU → EN, «активен». */
function ActiveRow({ p }: { p: Row }) {
  const { t, l } = useI18n();
  return (
    <div className="row" data-testid={`pair-${p.pair_id}`}>
      <span className="t">
        <b>{l(p.title)}</b>
        <span>{pairCode(p)}</span>
      </span>
      <Pill tone="ok">{t("langs.active")}</Pill>
    </div>
  );
}

/** A pair that is not published yet: «скоро», a tap — the toast. */
function SoonRow({ p }: { p: Row }) {
  const { t, l } = useI18n();
  return (
    <button type="button" className="row" onClick={() => showToast(t("langs.soonToast"))} data-testid={`pair-${p.pair_id}`}>
      <span className="t">
        <b>{l(p.title)}</b>
        <span>{pairCode(p)}</span>
      </span>
      <Pill tone="mute">{t("langs.soon")}</Pill>
    </button>
  );
}

/** The shell loads «Мои языки» after the plan; not yet there (or it failed) — load it here, «Повторить» on failure. */
function LoadOrRetry({ reload }: { reload: () => Promise<unknown> }) {
  const { t } = useI18n();
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let alive = true;
    setFailed(false);
    void reload().then((m) => {
      if (alive && !m) setFailed(true);
    });
    return () => {
      alive = false;
    };
  }, [reload, attempt]);
  if (!failed) return <Skeleton lines={3} />;
  return (
    <div className="stack tight">
      <ErrorLine text={t("zh.langs.loadError")} />
      <Btn variant="secondary" onClick={() => setAttempt((x) => x + 1)}>{t("c.retry")}</Btn>
    </div>
  );
}
