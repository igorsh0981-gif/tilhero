import type { WordSetDetail, WordSetProgress, WordSetWordStatus } from "@tilhero/contracts/bff";
import type { Band, WordSetCategory } from "@tilhero/contracts/content";
import { useEffect, useRef, useState } from "react";
import { newIdempotencyKey } from "../../api/client";
import { ApiError, errorText } from "../../api/errors";
import { canMarkKnown, filterSets, SET_ICON, setLevels, setProgress } from "../../domain/micro";
import { useI18n, type MessageKey } from "../../i18n";
import { useApp } from "../../state/app";
import { useLoad } from "../../state/hooks";
import { haptic } from "../../tg";
import { Icon } from "../../ui/Icon";
import { Btn, Chip, cx, ErrorLine, Pill, Seg, Skeleton } from "../../ui/kit";
import { fallbackLang } from "../../ui/lc";
import { showToast } from "../../ui/overlays";
import { Bar } from "../../ui/shell";
import { SpeakButton } from "./parts";
import { StrokesButton } from "../lessons/StrokesButton";
import { Tl } from "../../ui/zh";
import { hanChars, hasHan, targetOfText, voiceOf } from "../../domain/zh";
import { useStudy } from "../../state/study";

/** Filters survive opening a set and coming back — per learner. */
const memory: { learner: string | null; cat: WordSetCategory; level: Band | null } = { learner: null, cat: "pos", level: null };

const STATUS_TONE: Record<WordSetWordStatus, "ok" | "warn" | "mute" | undefined> = { new: "mute", learning: undefined, due: "warn", known: "ok" };

/**
 * «Наборы слов» on top of «Словарь» (sprint 9, К10, AT-112): «Части речи» / «Темы», the level, the cards of the sets with
 * their icon and progress («знаю 4 из 18»). A child gets the children's sets (the server). `focus` — opened by the route
 * «Наборы слов» («Что нового»): the section scrolls into view.
 */
export function WordSetsSection({ focus }: { focus: boolean }) {
  const { bff, nav, session } = useApp();
  const { t, l, lang } = useI18n();
  const study = useStudy();
  const me = session.learner.learner_id;
  if (memory.learner !== me) Object.assign(memory, { learner: me, cat: "pos", level: null });
  const [cat, setCatState] = useState<WordSetCategory>(memory.cat);
  const [level, setLevelState] = useState<Band | null>(memory.level);
  const setCat = (c: WordSetCategory) => {
    setCatState((memory.cat = c));
    setLevelState((memory.level = null));
  };
  const setLevel = (b: Band | null) => setLevelState((memory.level = b));
  const sets = useLoad(() => bff.wordSets(), [me]);
  const ref = useRef<HTMLElement>(null);
  useEffect(() => {
    if (focus) ref.current?.scrollIntoView?.({ block: "start" });
  }, [focus]);
  const items = sets.data?.items ?? [];
  const shown = filterSets(items, cat, level);
  const levels = setLevels(items, cat);
  return (
    <section className="stack tight" aria-labelledby="ws-h" data-testid="word-sets" ref={ref}>
      <div className="pad stack tight">
        <h2 className="sec" id="ws-h">{t("ws.title")}</h2>
        <p className="sub small">{t("ws.note")}</p>
        <Seg
          label={t("ws.cat")}
          value={cat}
          onChange={setCat}
          options={[
            { value: "pos", label: t("ws.cat.pos") },
            { value: "topic", label: t("ws.cat.topic") },
          ]}
          testId="ws-cat"
        />
        {levels.length > 1 ? (
          <div className="chips x" role="group" aria-label={t("ws.level")} data-testid="ws-levels">
            <Chip on={level === null} label={t("ws.levelAll")} onClick={() => setLevel(null)} />
            {levels.map((b) => (
              <Chip key={b} on={level === b} label={study.level(b)} onClick={() => setLevel(level === b ? null : b)} />
            ))}
          </div>
        ) : null}
      </div>
      {sets.loading && !sets.data ? (
        <div className="pad"><Skeleton lines={2} /></div>
      ) : sets.error && !sets.data ? (
        <div className="pad stack tight" data-testid="ws-error">
          <ErrorLine text={t("ws.loadError")} />
          <Btn variant="secondary" onClick={() => void sets.reload()}>{t("c.retry")}</Btn>
        </div>
      ) : shown.length === 0 ? (
        <div className="pad"><p className="sub" data-testid="ws-empty">{t("ws.empty")}</p></div>
      ) : (
        <div className="pad ws-grid" data-testid="ws-list">
          {shown.map((s) => (
            <SetCard key={s.set_id} s={s} title={l(s.title)} titleLang={fallbackLang(lang, s.title)} onOpen={() => nav.push({ name: "wordSet", id: s.set_id })} />
          ))}
        </div>
      )}
    </section>
  );
}

function SetCard({ s, title, titleLang, onOpen }: { s: WordSetProgress; title: string; titleLang?: string; onOpen: () => void }) {
  const { t, tp } = useI18n();
  const study = useStudy();
  const p = setProgress(s);
  return (
    <button type="button" className="card ws-card" onClick={onOpen} data-testid={`ws-${s.set_id}`}>
      <span className="ws-ic" aria-hidden="true">{SET_ICON[s.icon] ?? "📘"}</span>
      <b className="ws-title" lang={titleLang}>{title}</b>
      <span className="sub small">{study.level(s.level)} · {t("ws.wordsN", { n: s.total, w: tp("ws.wordsWord", s.total) })}</span>
      <span className="prog ok ws-prog" role="img" aria-label={t("ws.progressAria", { k: s.known, n: s.total })}>
        <span style={{ width: `${p.pct}%` }} />
      </span>
      <span className="sub small" data-testid={`ws-progress-${s.set_id}`}>{t("ws.progress", { k: s.known, n: s.total })}</span>
    </button>
  );
}

/**
 * A word set: its words with «Послушать», the translation, an example and the status (новое, учу, повторить, знаю);
 * «Знаю это» for a word; «Учить 5» / «Учить 10» — a session of «Повторения» in the learn mode (the introduction of each
 * word, the choice of the meaning, «послушай и выбери», the recall), then the words come in «Повторение дня». Everything
 * learned (409 NOTHING_NEW) — an offer to review; an unfinished review (409 REVIEW_ACTIVE) — continue it first.
 */
export function WordSetScreen({ id }: { id: string }) {
  const { bff, nav, session } = useApp();
  const { t, l, fmt, lang } = useI18n();
  const study = useStudy();
  const kid = session.learner.kind === "child";
  const set = useLoad(() => bff.wordSet(id), [id, session.learner.learner_id]);
  const s = set.data;
  const keys = useRef<Record<number, string>>({});
  const [busy, setBusy] = useState<5 | 10 | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [nothing, setNothing] = useState<number | null>(null);
  const [reviewActive, setReviewActive] = useState(false);
  const [knowing, setKnowing] = useState<string | null>(null);
  const gone = set.errorObj instanceof ApiError && set.errorObj.code === "WORD_SET_NOT_FOUND";

  const learn = async (batch: 5 | 10) => {
    setBusy(batch);
    setError(null);
    keys.current[batch] ??= newIdempotencyKey();
    try {
      const rs = await bff.learnWordSet(id, batch, keys.current[batch]!);
      delete keys.current[batch];
      haptic.impact("medium");
      nav.push({ name: "review", autostart: true, sessionId: rs.session_id });
    } catch (e) {
      if (e instanceof ApiError && e.code === "NOTHING_NEW") {
        delete keys.current[batch];
        setNothing(typeof e.details.due === "number" ? e.details.due : 0);
      } else if (e instanceof ApiError && e.code === "REVIEW_ACTIVE") {
        delete keys.current[batch];
        setReviewActive(true);
      } else setError(errorText(e, t, fmt.mmss));
    } finally {
      setBusy(null);
    }
  };
  const known = async (w: WordSetDetail["words"][number]) => {
    setKnowing(w.word_id);
    setError(null);
    try {
      const card = await bff.wordKnown(id, w.word_id);
      set.setData((prev) => {
        if (!prev) return prev;
        const was = prev.words.find((x) => x.word_id === w.word_id)?.status ?? "new";
        return {
          ...prev,
          words: prev.words.map((x) => (x.word_id === w.word_id ? { ...x, status: "known" as const, card_id: card.card_id } : x)),
          [was]: Math.max(0, prev[was] - 1),
          known: prev.known + (was === "known" ? 0 : 1),
        };
      });
      showToast(t("ws.knownDone", { w: w.en }));
    } catch (e) {
      setError(errorText(e, t, fmt.mmss));
    } finally {
      setKnowing(null);
    }
  };
  const allIn = !!s && (s.new === 0 || nothing !== null);

  return (
    <>
      <Bar title={s ? l(s.title) : t("ws.title")} onBack={nav.back} plainTitle />
      <main className="scroll" data-testid="word-set">
        {set.loading && !s ? (
          <div className="pad"><Skeleton lines={5} /></div>
        ) : gone ? (
          <div className="pad"><div className="card warn" data-testid="ws-gone"><p className="sub ink">{t("ws.gone")}</p></div></div>
        ) : set.error && !s ? (
          <div className="pad stack tight">
            <div className="card err"><p className="sub ink">{set.error}</p></div>
            <Btn variant="secondary" onClick={() => void set.reload()}>{t("c.retry")}</Btn>
          </div>
        ) : s ? (
          <div className="stack loose">
            <div className="pad stack tight ws-head">
              <span className="ws-ic big" aria-hidden="true">{SET_ICON[s.icon] ?? "📘"}</span>
              <p className="sub" lang={fallbackLang(lang, s.description)}>{l(s.description)}</p>
              <div className="pills" data-testid="ws-counts">
                <Pill tone="mute">{study.level(s.level)}</Pill>
                {/* ✓ only when something is known (F9-10: no tick on «знаю 0 из 8») */}
                <Pill tone={s.known > 0 ? "ok" : "mute"}>{s.known > 0 ? <Icon name="check" size={14} stroke={3} /> : null}{t("ws.progress", { k: s.known, n: s.total })}</Pill>
                {s.new ? <Pill tone="mute">{t("ws.newN", { n: s.new })}</Pill> : null}
                {s.due ? <Pill tone="warn">{t("ws.dueN", { n: s.due })}</Pill> : null}
              </div>
            </div>
            <div className="pad">
              <ul className="list ws-words" data-testid="ws-words">
                {s.words.map((w) => (
                  <li className="row ws-word" key={w.word_id} data-testid={`ws-word-${w.word_id}`} data-status={w.status}>
                    <span className="t">
                      {/* sprint 10: Chinese — characters with pinyin (by the switch), «Как пишется» */}
                      <b className={hasHan(w.en) ? "ws-hz" : undefined}>
                        <Tl text={w.en} target={targetOfText(w.en, study.target)} pinyin={w.pinyin} />
                      </b>
                      {w.forms.length ? <small lang="en">{t("ws.forms", { f: w.forms.join(", ") })}</small> : null}
                      <span lang={fallbackLang(lang, w.gloss)}>{l(w.gloss)}</span>
                      <small className="ws-ex">
                        <Tl text={w.example_en} target={targetOfText(w.example_en, study.target)} pinyin={w.example_pinyin} />
                      </small>
                      <span className="pills">
                        <Pill tone={STATUS_TONE[w.status]}>{t(`ws.status.${w.status}` as MessageKey)}</Pill>
                        {canMarkKnown(w.status) ? (
                          <Btn variant="link" className="ws-known" busy={knowing === w.word_id} disabled={!!knowing} onClick={() => void known(w)} aria-label={t("ws.knownWord", { w: w.en })} data-testid={`ws-known-${w.word_id}`}>
                            {t("ws.known")}
                          </Btn>
                        ) : null}
                      </span>
                    </span>
                    <span className="stack tight ws-acts">
                      <SpeakButton text={w.en} voice={voiceOf(targetOfText(w.en, study.target))} kid={kid} label={t("mc.listen")} ariaLabel={t("mc.listenWord", { w: w.en })} testId={`ws-speak-${w.word_id}`} className={cx("ws-speak")} />
                      {hasHan(w.en) ? <StrokesButton word={w.en} pinyin={w.pinyin ?? null} chars={hanChars(w.en)} testId={`ws-strokes-${w.word_id}`} /> : null}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          </div>
        ) : null}
      </main>
      {s && !gone ? (
        <div className="foot">
          <ErrorLine text={error} />
          {reviewActive ? (
            <div className="stack tight" data-testid="ws-review-active">
              <p className="sub ink">{t("ws.reviewActive")}</p>
              <Btn onClick={() => nav.push({ name: "review", autostart: true })} data-testid="ws-review-continue">{t("ws.reviewContinue")}</Btn>
            </div>
          ) : allIn ? (
            <div className="stack tight" data-testid="ws-all-in">
              <p className="sub ink">{nothing ? t("ws.allInDue", { n: nothing }) : t("ws.allIn")}</p>
              <Btn variant="secondary" onClick={() => nav.push({ name: "review" })} data-testid="ws-review">
                <Icon name="review" size={18} />
                {t("ws.review")}
              </Btn>
            </div>
          ) : (
            <div className={s.new > 5 && !kid ? "duo" : undefined}>
              <Btn busy={busy === 5} disabled={!!busy} onClick={() => void learn(5)} data-testid="ws-learn-5">{t("ws.learn5")}</Btn>
              {s.new > 5 && !kid ? (
                <Btn variant="secondary" busy={busy === 10} disabled={!!busy} onClick={() => void learn(10)} data-testid="ws-learn-10">{t("ws.learn10")}</Btn>
              ) : null}
            </div>
          )}
        </div>
      ) : null}
    </>
  );
}
