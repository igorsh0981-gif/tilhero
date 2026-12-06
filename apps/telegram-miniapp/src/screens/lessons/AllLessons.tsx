import type { CourseTree, CourseTreeLevel, LessonPartsInfo } from "@tilhero/contracts/bff";
import type { Band } from "@tilhero/contracts/content";
import { useMemo, useState } from "react";
import { ApiError, errorText } from "../../api/errors";
import { cardIds, levelCheckState, levelChoices, partsMinutes, STATUS_TONE } from "../../domain/micro";
import { useI18n, type MessageKey } from "../../i18n";
import { fallbackLang } from "../../ui/lc";
import { useApp } from "../../state/app";
import { useLoad } from "../../state/hooks";
import { haptic } from "../../tg";
import { Icon } from "../../ui/Icon";
import { Btn, ErrorLine, NoBreakHyphens, Pill, RadioOpts, Skeleton } from "../../ui/kit";
import { Sheet, showToast } from "../../ui/overlays";
import { useStartSession } from "./startSession";
import { useParts } from "./useParts";
import { useStudy } from "../../state/study";
import { levelLabel } from "../../domain/zh";

export { useParts } from "./useParts";

/**
 * «Все уроки» (sprint 9, К12, AT-109, AT-110): the levels of the course → modules → lessons with their status (пройден,
 * повторить, следующий, в плане, можно пропустить, новый) and the minutes of the parts; any lesson of the learner's
 * audience opens. «Мой уровень: A1 · Изменить» — the working level with a confirmation (the plan starts there, lower
 * lessons may be skipped); «Проверить уровень» — 10 items without hints, once a day per level. A child sees children's
 * lessons only (the server).
 */
export function AllLessons({ onLevelChanged }: { onLevelChanged: () => void }) {
  const { bff, nav, session } = useApp();
  const { t, l, fmt } = useI18n();
  const study = useStudy();
  const me = session.learner.learner_id;
  const [version, setVersion] = useState(0);
  const tree = useLoad(() => bff.courseTree(), [me, version, study.pairId]);
  const d = tree.data;
  // sprint 10: the labels of the levels of the course (HSK 1 …) — from the tree, else from «Мои языки»
  const lvl = (b: Band) => levelLabel(b, d?.level_labels ?? study.labels, l);
  const ids = useMemo(() => cardIds((d?.levels ?? []).flatMap((x) => x.modules.flatMap((m) => m.lessons))), [d]);
  const parts = useParts(ids);
  const [pick, setPick] = useState(false);
  const [check, setCheck] = useState<Band | null>(null);

  if (tree.loading && !d) return <div className="pad"><Skeleton lines={4} /></div>;
  if (tree.error && !d) {
    return (
      <div className="pad">
        <div className="card warn stack tight" data-testid="al-error">
          <p className="sub ink">{t("al.loadError")}</p>
          <Btn variant="secondary" onClick={() => void tree.reload()}>{t("c.retry")}</Btn>
        </div>
      </div>
    );
  }
  if (!d) return null;
  return (
    <div className="stack loose" data-testid="all-lessons">
      <div className="pad">
        <div className="card stack tight al-level" data-testid="al-level">
          <div className="hrow between">
            <b className="h3" data-testid="al-level-band">{d.working_band ? t("al.level", { band: lvl(d.working_band) }) : t("al.levelNone")}</b>
            <Btn variant="link" onClick={() => setPick(true)} data-testid="al-change">{t("al.change")}</Btn>
          </div>
          <p className="sub small">{t("al.levelNote")}</p>
        </div>
      </div>
      {d.levels.length === 0 ? <div className="pad"><p className="sub" data-testid="al-empty">{t("al.empty")}</p></div> : null}
      {d.levels.map((lv) => (
        <LevelSection key={lv.band} level={lv} parts={parts} onCheck={() => setCheck(lv.band)} onOpen={(id) => nav.push({ name: "lessonCard", id })} fmtDate={fmt.dateTime} t={t} l={l} lvl={lvl} />
      ))}
      {pick ? (
        <LevelPicker
          tree={d}
          onClose={() => setPick(false)}
          onSaved={(band) => {
            setPick(false);
            showToast(t("al.pick.saved", { band: lvl(band) }));
            haptic.notify("success");
            setVersion((v) => v + 1);
            onLevelChanged();
          }}
        />
      ) : null}
      {check ? <LevelCheckSheet band={check} onClose={() => setCheck(null)} onTooSoon={() => setVersion((v) => v + 1)} /> : null}
    </div>
  );
}

function LevelSection(props: {
  level: CourseTreeLevel;
  parts: Map<string, LessonPartsInfo>;
  onCheck: () => void;
  onOpen: (id: string) => void;
  fmtDate: (iso: string) => string;
  t: (k: MessageKey, v?: Record<string, string | number>) => string;
  l: (x: { ru: string; uz: string } | null | undefined) => string;
  lvl: (b: Band) => string;
}) {
  const { level: lv, parts, t, l, lvl } = props;
  const { lang } = useI18n();
  const chk = levelCheckState(lv);
  return (
    <section className="pad stack tight" aria-labelledby={`al-h-${lv.band}`} data-testid={`al-level-${lv.band}`}>
      <div className="hrow between al-lvl-head">
        <h2 className="sec" id={`al-h-${lv.band}`}>{t("al.levelTitle", { band: lvl(lv.band), name: t(`band.${lv.band}` as MessageKey) })}</h2>
        {lv.covered ? <Pill tone="ok"><Icon name="check" size={14} stroke={3} />{t("al.covered")}</Pill> : null}
      </div>
      {chk.kind === "available" ? (
        <Btn variant="secondary" onClick={props.onCheck} data-testid={`al-check-${lv.band}`}>
          <Icon name="target" size={18} />
          {t("lv.checkBand", { band: lvl(lv.band) })}
        </Btn>
      ) : chk.kind === "wait" ? (
        <p className="sub small" data-testid={`al-check-wait-${lv.band}`}>
          <Icon name="clock" size={14} /> {t("lv.wait", { date: props.fmtDate(chk.at) })}
        </p>
      ) : null}
      {lv.modules.map((m) => (
        <div className="stack tight" key={m.module_id} data-testid={`al-module-${m.module_id}`}>
          <h3 className="cap" lang={fallbackLang(lang, m.title)}>{l(m.title)}</h3>
          <div className="list">
            {m.lessons.map((c) => {
              const p = parts.get(c.lesson_id);
              return (
                <button type="button" className="row al-row" key={c.lesson_id} onClick={() => props.onOpen(c.lesson_id)} data-testid={`al-lesson-${c.lesson_id}`} data-status={c.status}>
                  <span className="t">
                    <b lang={fallbackLang(lang, c.title)}><NoBreakHyphens text={l(c.title)} /></b>
                    <span>{t("al.lessonMeta", { n: partsMinutes(p?.parts, c.duration_min) })}</span>
                    <span className="pills">
                      <Pill tone={STATUS_TONE[c.status]}>
                        {c.status === "passed" ? <Icon name="check" size={14} stroke={3} /> : c.status === "next" ? <Icon name="play" size={12} /> : null}
                        {t(`al.status.${c.status}` as MessageKey)}
                      </Pill>
                    </span>
                  </span>
                  <Icon name="chevron" size={18} stroke={2} />
                </button>
              );
            })}
          </div>
        </div>
      ))}
    </section>
  );
}

/** «Изменить» — the working level: pick a band, read what happens, save. */
function LevelPicker({ tree, onClose, onSaved }: { tree: CourseTree; onClose: () => void; onSaved: (b: Band) => void }) {
  const { bff } = useApp();
  const { t, fmt, l } = useI18n();
  const study = useStudy();
  const lvl = (b: Band) => levelLabel(b, tree.level_labels ?? study.labels, l);
  const [band, setBand] = useState<Band | null>(tree.working_band);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const save = async () => {
    if (!band) return;
    setBusy(true);
    setError(null);
    try {
      await bff.setLevel(band);
      onSaved(band);
    } catch (e) {
      setError(errorText(e, t, fmt.mmss));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Sheet title={t("al.pick.title")} onClose={onClose} testId="al-pick">
      <p className="sub ink">{t("al.pick.text")}</p>
      <RadioOpts<Band>
        label={t("al.pick.title")}
        value={band}
        onChange={setBand}
        options={levelChoices(tree).map((b) => ({ value: b, title: `${lvl(b)} — ${t(`band.${b}` as MessageKey)}`, testId: `al-pick-${b}` }))}
      />
      {band && band !== tree.working_band ? <p className="sub ink" role="status" data-testid="al-pick-confirm">{t("al.pick.confirm", { band: lvl(band) })}</p> : null}
      <ErrorLine text={error} />
      <Btn busy={busy} disabled={!band || band === tree.working_band} onClick={() => void save()} data-testid="al-pick-save">{t("al.pick.save")}</Btn>
    </Sheet>
  );
}

/** «Проверить уровень»: what it is, then the session in the player; a second attempt the same day — when it is possible. */
function LevelCheckSheet({ band, onClose, onTooSoon }: { band: Band; onClose: () => void; onTooSoon: () => void }) {
  const { t, fmt } = useI18n();
  const study = useStudy();
  const { start, sheet } = useStartSession();
  const e = start.errorObj;
  const tooSoon = e instanceof ApiError && e.code === "LEVEL_CHECK_TOO_SOON" && typeof e.details.next_attempt_at === "string" ? e.details.next_attempt_at : null;
  return (
    <>
      <Sheet title={t("lv.intro.title", { band: study.level(band) })} onClose={onClose} testId="lv-intro">
        <p className="sub ink">{t("lv.intro.text")}</p>
        {tooSoon ? (
          <p className="sub ink" role="status" data-testid="lv-too-soon">{t("lv.tooSoon", { date: fmt.dateTime(tooSoon) })}</p>
        ) : (
          <ErrorLine text={start.error} />
        )}
        {tooSoon ? (
          <Btn
            variant="secondary"
            onClick={() => {
              onTooSoon();
              onClose();
            }}
            data-testid="lv-close"
          >
            {t("c.close")}
          </Btn>
        ) : (
          <Btn busy={start.busy} onClick={() => void start.run({ kind: "levelCheck", band })} data-testid="lv-go">{t("lv.intro.go")}</Btn>
        )}
      </Sheet>
      {sheet}
    </>
  );
}
