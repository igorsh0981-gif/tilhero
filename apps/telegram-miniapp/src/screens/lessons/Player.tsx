import type { SessionStage } from "@tilhero/contracts/bff";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { errorText } from "../../api/errors";
import { isOpen, playerMarker, sendFailure, showsDegraded, stageStrip, type PlayerError } from "../../domain/lessons";
import { useI18n, type MessageKey } from "../../i18n";
import { useApp } from "../../state/app";
import { haptic, useBackButton } from "../../tg";
import { Icon } from "../../ui/Icon";
import { Btn, cx, ErrorLine, HERO, Hero, Skeleton } from "../../ui/kit";
import { fallbackLang } from "../../ui/lc";
import { Sheet, showToast } from "../../ui/overlays";
import { canSayTooHard, isLevelResult, partHeader } from "../../domain/micro";
import { ChatList, RoleplayView, type Cast } from "./Roleplay";
import { targetOf } from "../../domain/zh";
import { useStudy } from "../../state/study";
import { DoneView, ExplanationView, ItemView, ListenView, NoticeView, OpenAnswerView, RoleplayEndView, StepFrame } from "./steps";
import { PartDoneView, partName, TipView, WordIntroView } from "./microSteps";
import { TooHardSheet } from "./TooHard";
import { usePlayer } from "./usePlayer";
import { ReadingStepView } from "../reading/ReadingStep";
import { AiPlanPlaque } from "../billing/parts";

/**
 * The lesson player (APP-LESS-02…06, AT-40…43): a header with the stages (strip and the current stage in words), the
 * pause menu («Пауза / Выйти»), the step on screen; re-entry continues from the same step (GET current), a lost answer
 * is re-sent unchanged, the simplified mode is a neutral plaque. The same player runs scenario and media sessions and
 * the review of mistakes. Sprint 9: a short lesson (format micro) — the header shows the part («Слова», «Фразы», «Диалог и
 * проверка») and a strip of three parts, the steps of the parts, the pause between them («Позже» — the lesson waits on the
 * next part), the plaque of the easy mode, «Слишком сложно» in the menu; «Проверить уровень» (kind level_check) ends on
 * its result screen. A classic session (started before the release) plays as before.
 */
export function LessonPlayer({ sessionId, duelId }: { sessionId: string; duelId?: string }) {
  const { bff, nav, session: app } = useApp();
  const { t, l, fmt, lang } = useI18n();
  const study = useStudy();
  const kid = app.learner.kind === "child";
  const api = usePlayer(bff, sessionId, lang);
  const { st } = api;
  const [menu, setMenu] = useState(false);
  const [tooHard, setTooHard] = useState(false);
  const cast = useRef<Cast>(new Map());

  useEffect(() => {
    playerMarker.set(sessionId);
    void api.load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionId]);
  useBackButton(() => setMenu(true));

  // graded answers: «Ответ принят», no correctness until the summary
  const accepted = useRef(st.accepted);
  useEffect(() => {
    if (st.accepted > accepted.current) {
      showToast(t("pl.item.accepted"));
      haptic.impact("light");
    }
    accepted.current = st.accepted;
  }, [st.accepted, t]);

  const step = st.step;
  if (step?.type === "roleplay") cast.current.set(step.character.id, { name: step.character.name, role: step.character.role, voice: step.character.voice });
  const strip = st.session ? stageStrip(st.session, step) : null;
  // sprint 9: a short lesson shows its parts instead of the stages
  const parts = partHeader(st.session, step);
  const stageName = (s: SessionStage | null) => (s ? t(`st.${s}` as MessageKey) : "");
  const isLesson = !st.session || st.session.kind === "lesson";
  const levelCheck = st.session?.kind === "level_check";
  // sprint 7: the tasks of a duel — no hints, no AI, the time does not count; the end leads back to the duel
  const duel = !!duelId || st.session?.kind === "duel";

  const exit = async () => {
    setMenu(false);
    if (st.session && isOpen(st.session) && st.phase !== "paused" && st.phase !== "closed") await api.pause();
    playerMarker.clear();
    nav.back();
    if (duel) showToast(t("du.exited"));
    else if (parts && st.phase !== "closed") showToast(t("pl.exited", { stage: partName(t, parts.part) }));
    else if (strip?.current && st.phase !== "closed") showToast(t(isLesson ? "pl.exited" : "pl.exitedOther", { stage: stageName(strip.current) }));
  };
  /** «Позже» at the end of a part: the session pauses, the next part starts when the learner comes back (AT-104). */
  const later = async () => {
    const next = parts ? parts.index + 1 : 2;
    if (!(await api.pause())) return;
    playerMarker.clear();
    nav.back();
    showToast(t("mc.later.toast", { n: next }));
  };
  /** «Слишком сложно» → a simpler lesson: this one waits (pause) while the card of the other replaces the player;
   *  «Начать урок» on that card closes this session and starts the simpler lesson at once (F9-3). */
  const openSimpler = async (lessonId: string) => {
    setTooHard(false);
    if (st.session && isOpen(st.session) && st.phase !== "paused") await api.pause();
    playerMarker.clear();
    nav.replace({ name: "lessonCard", id: lessonId, replaces: sessionId });
  };
  const pause = async () => {
    setMenu(false);
    await api.pause();
  };
  const finish = async () => {
    const summary = await api.finish();
    if (!summary) return;
    playerMarker.clear();
    haptic.notify("success");
    // the tasks of a duel: back to its card underneath (it re-reads the duel: waiting or the result)
    if (duelId) nav.back();
    // sprint 9: «Проверить уровень» — its own result (counted or not, the mistakes, the next attempt)
    else if (isLevelResult(summary)) nav.replace({ name: "levelResult", result: summary });
    else nav.replace({ name: "lessonSummary", sessionId, summary, fresh: true });
  };

  const easyOn = !!st.session?.easy_mode;
  const easyPlaque: MessageKey | null =
    step?.type === "roleplay" && easyOn
      ? step.choices_first
        ? "mc.easyRp"
        : "mc.easyNext"
      : step?.type === "item" && easyOn && !step.item.easy && !step.graded_later
        ? "mc.easyNext"
        : null;
  const top = (
    <>
      {duel ? (
        <div className="card notice" role="note" data-testid="pl-duel">
          <Icon name="target" size={20} />
          <p className="sub ink">{t(kid ? "du.playerNoteKid" : "du.playerNote")}</p>
        </div>
      ) : null}
      {/* sprint 8 (paywall): ready replies because of the plan — the reason and «О подписке»; with AI — the minutes left
          after the hold, on the first stage (the number of the start) */}
      {st.session && step && step.type !== "done" && !duel && (st.session.ai_locked || (st.session.ai_minutes_left != null && st.session.stages[0]?.type === st.session.stage)) ? (
        <AiPlanPlaque locked={st.session.ai_locked?.reason ?? null} minutesLeft={st.session.ai_minutes_left} kid={kid} />
      ) : null}
      {/* AI off at the start (emergency stop, budget) — from the first step; gone in the roleplay — after the re-read */}
      {showsDegraded(st.session, step) ? (
        <div className="card notice" role="note" data-testid="pl-degraded">
          <Icon name="info" size={20} />
          <p className="sub ink">{t("pl.degraded")}</p>
        </div>
      ) : null}
      {/* sprint 9: the easy mode (two mistakes in a row or «Слишком сложно»). An easy item says it itself in one block with
          its hint (ItemView); here — the dialogue (the replies to choose) and an item on screen that was built before the
          easy mode was switched on («Слишком сложно» re-reads the session, the step stays): easier from the next one */}
      {easyPlaque ? (
        <div className="card pen notice" role="note" data-testid="pl-easy">
          <Icon name="spark" size={20} />
          <p className="sub ink">{t(easyPlaque)}</p>
        </div>
      ) : null}
    </>
  );
  const error = st.busy ? (
    // 409 AI_BUSY: the same answer goes again in 2 s
    <p className="sub small" role="status" aria-live="polite" data-testid="pl-busy">
      {t("pl.busy")}
    </p>
  ) : st.error ? (
    <PlayerErrorLine error={st.error} onResend={() => void api.resend()} onReload={() => void api.load()} sending={st.phase === "sending"} />
  ) : null;

  let body: ReactNode;
  if (st.phase === "closed") {
    body = (
      <main className="scroll lp-main">
        <div className="pad stack">
          <div className="card warn" data-testid="pl-closed">
            <p className="sub ink">{t("pl.closed")}</p>
          </div>
          <Btn
            onClick={() => {
              playerMarker.clear();
              if (duelId) nav.back();
              else nav.goTab("lessons");
            }}
            data-testid="pl-to-lessons"
          >
            {duelId ? t("du.title") : t("pl.toLessons")}
          </Btn>
        </div>
      </main>
    );
  } else if (st.phase === "paused" && st.session) {
    body = (
      <StepFrame top={null} error={error} foot={<Btn onClick={() => void api.resume()} data-testid="pl-resume">{t("pl.resume")}</Btn>} testId="pl-paused">
        <div className="stack lp-paused">
          <Hero src={kid ? HERO.myatik : HERO.nilu} alt="" />
          <h2 className="h2">{t(isLesson ? "pl.paused.title" : "pl.paused.titleOther")}</h2>
          <p className="sub">{t("pl.paused.text", { date: st.session.expires_at ? fmt.dateTime(st.session.expires_at).replace(" ", "\u00A0") : "—" })}</p>
        </div>
      </StepFrame>
    );
  } else if (!step) {
    body = (
      <main className="scroll lp-main" aria-busy={st.phase === "loading"}>
        <div className="pad stack">
          {st.error ? (
            <>
              <ErrorLine text={errorText(st.error.error, t, fmt.mmss)} />
              <Btn variant="secondary" onClick={() => void api.load()} data-testid="pl-reload">{t("c.retry")}</Btn>
            </>
          ) : (
            <>
              <p className="sub" role="status">{t("pl.loading")}</p>
              <Skeleton lines={3} />
            </>
          )}
        </div>
      </main>
    );
  } else {
    const p = { api, kid, top, error };
    switch (step.type) {
      case "notice":
        body = <NoticeView key={step.step_id} {...p} step={step} />;
        break;
      case "explanation":
        body = <ExplanationView key={step.step_id} {...p} step={step} />;
        break;
      case "item":
        body = <ItemView key={step.step_id} {...p} step={step} />;
        break;
      case "roleplay":
        body = <RoleplayView key={step.step_id} {...p} step={step} cast={cast.current} />;
        break;
      case "roleplay_end": {
        const last = st.chat.length || st.reply ? [...st.chat, ...(st.reply ? [{ id: "reply-end", who: "character" as const, text: st.reply.text_en, gloss: st.reply.gloss, characterId: st.reply.character_id, clarification: false }] : [])] : [];
        body = <RoleplayEndView key={step.step_id} {...p} step={step} chat={last.length ? <ChatList bubbles={last} cast={cast.current} target={targetOf(st.session?.lang)} /> : null} />;
        break;
      }
      case "listen":
        body = <ListenView key={step.step_id} {...p} step={step} />;
        break;
      case "open_answer":
        body = <OpenAnswerView key={step.step_id} {...p} step={step} />;
        break;
      case "reading":
        body = <ReadingStepView key={step.step_id} {...p} step={step} />;
        break;
      case "word_intro":
        body = <WordIntroView key={step.step_id} {...p} step={step} />;
        break;
      case "tip":
        body = <TipView key={step.step_id} {...p} step={step} />;
        break;
      case "part_done":
        body = <PartDoneView key={step.step_id} {...p} step={step} onLater={() => void later()} />;
        break;
      case "done":
        body = <DoneView key={step.step_id} {...p} step={step} onFinish={() => void finish()} duel={duel} />;
        break;
    }
  }

  return (
    <>
      <header className="bar lp-bar" data-testid="pl-header">
        <button type="button" className="ib" aria-label={t("pl.menu")} onClick={() => setMenu(true)} data-testid="pl-menu">
          <Icon name="close" size={24} stroke={2} />
        </button>
        <div className="lp-head">
          <h1 className="sr" lang={st.session ? fallbackLang(lang, st.session.title) : undefined}>{st.session ? l(st.session.title) : t("pl.menuTitle")}</h1>
          {parts ? (
            <>
              <p className="h3" data-testid="pl-stage">{partName(t, parts.part)}</p>
              <p className="sub" data-testid="pl-stage-of">
                {t("mc.partOf", { n: parts.index, m: parts.total })}
                {step && step.stage_total > 1 && step.type !== "done" && step.type !== "part_done" ? ` · ${t("pl.stepOf", { n: step.position, m: step.stage_total })}` : ""}
              </p>
            </>
          ) : (
            <>
              <p className="h3" data-testid="pl-stage">{strip ? (levelCheck && st.session?.level_band ? t("lv.checkBand", { band: study.level(st.session.level_band) }) : stageName(strip.current)) : t("pl.loading")}</p>
              {strip ? (
                <p className="sub" data-testid="pl-stage-of">
                  {levelCheck ? "" : t("pl.stageOf", { n: strip.index, m: strip.total })}
                  {step && step.stage_total > 1 && step.type !== "done" ? `${levelCheck ? "" : " · "}${t("pl.stepOf", { n: step.position, m: step.stage_total })}` : ""}
                </p>
              ) : null}
            </>
          )}
        </div>
      </header>
      {parts ? (
        <div
          className="lp-strip"
          role="progressbar"
          aria-label={t("mc.partsAria", { done: parts.strip.filter((x) => x === "done").length, m: parts.total, part: partName(t, parts.part) })}
          aria-valuemin={0}
          aria-valuemax={parts.total}
          aria-valuenow={parts.strip.filter((x) => x === "done").length}
          data-testid="pl-parts"
        >
          {parts.strip.map((s, i) => (
            <span key={i} className={cx("lp-seg", s)} data-status={s} />
          ))}
        </div>
      ) : strip ? (
        <div
          className="lp-strip"
          role="progressbar"
          aria-label={t("pl.stagesAria", { done: strip.done, m: strip.total, stage: stageName(strip.current) })}
          aria-valuemin={0}
          aria-valuemax={strip.total}
          aria-valuenow={strip.done}
          data-testid="pl-strip"
        >
          {strip.stages.map((s, i) => (
            <span key={i} className={cx("lp-seg", s.status)} data-status={s.status} />
          ))}
        </div>
      ) : null}
      {body}
      {menu ? (
        <Sheet title={t("pl.menuTitle")} cap={st.session ? l(st.session.title) : undefined} onClose={() => setMenu(false)} testId="pl-menu-sheet">
          <p className="sub">{t("pl.menuText")}</p>
          <div className="stack tight">
            {st.phase !== "paused" && st.phase !== "closed" && st.session && isOpen(st.session) ? (
              <Btn variant="secondary" onClick={() => void pause()} data-testid="pl-pause">
                <Icon name="clock" size={18} />
                {t("pl.pause")}
              </Btn>
            ) : null}
            {/* sprint 9: «Слишком сложно» — a lesson only (not a check of the level, a duel, a scenario) */}
            {!duel && st.phase !== "closed" && canSayTooHard(st.session) ? (
              <Btn
                variant="secondary"
                onClick={() => {
                  setMenu(false);
                  setTooHard(true);
                }}
                data-testid="pl-too-hard"
              >
                <Icon name="spark" size={18} />
                {t("th.menu")}
              </Btn>
            ) : null}
            <Btn variant="secondary" onClick={() => void exit()} data-testid="pl-exit">
              <Icon name="back" size={18} />
              {t("pl.exit")}
            </Btn>
            <Btn onClick={() => setMenu(false)} data-testid="pl-stay">
              {t("pl.stay")}
            </Btn>
          </div>
        </Sheet>
      ) : null}
      {tooHard && st.session ? (
        <TooHardSheet sessionId={sessionId} kid={kid} onClose={() => setTooHard(false)} onApplied={() => void api.refresh()} onOpen={(id) => void openSimpler(id)} />
      ) : null}
    </>
  );
}

/**
 * The error under the step: a lost answer → «Отправить ещё раз» (the same answer), with the reason — no network, or the
 * service answers slowly / is down for a while (the answer may already be saved: a repeat is safe), or too many
 * requests; a step not loaded → «Повторить».
 */
function PlayerErrorLine({ error, onResend, onReload, sending }: { error: PlayerError | null; onResend: () => void; onReload: () => void; sending: boolean }) {
  const { t, fmt } = useI18n();
  if (!error) return null;
  if (error.kind === "note") return <p className="sub small" role="status" data-testid="pl-note">{t("pl.refreshed")}</p>;
  if (error.kind === "send") {
    const why = sendFailure(error.error);
    const text = why === "network" ? t("pl.sendFailed") : why === "service" ? t("pl.sendSlow") : why === "busy" ? t("pl.sendBusy") : errorText(error.error, t, fmt.mmss);
    return (
      <div className="stack tight" data-testid="pl-send-failed" data-reason={why}>
        <ErrorLine text={text} />
        <Btn variant="secondary" busy={sending} onClick={onResend} data-testid="pl-resend">
          {t("pl.resend")}
        </Btn>
      </div>
    );
  }
  return (
    <div className="stack tight" data-testid="pl-error">
      <ErrorLine text={errorText(error.error, t, fmt.mmss)} />
      {error.kind === "load" ? (
        <Btn variant="secondary" onClick={onReload}>
          {t("c.retry")}
        </Btn>
      ) : null}
    </div>
  );
}
