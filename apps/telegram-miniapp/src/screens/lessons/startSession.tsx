import type { LessonSession } from "@tilhero/contracts/bff";
import type { Band, Localized } from "@tilhero/contracts/content";
import { useRef, useState } from "react";
import { newIdempotencyKey } from "../../api/client";
import { ApiError } from "../../api/errors";
import { playerMarker } from "../../domain/lessons";
import { useI18n } from "../../i18n";
import { useApp } from "../../state/app";
import { useAction } from "../../state/hooks";
import { haptic } from "../../tg";
import { Btn, ErrorLine } from "../../ui/kit";
import { Sheet } from "../../ui/overlays";

export type StartWhat =
  | { kind: "lesson"; id: string }
  | { kind: "scenario"; id: string }
  | { kind: "media"; id: string }
  | { kind: "review"; sessionId: string }
  // sprint 11 · stream R: «Исправить ошибки» from the summary (session kind "review", the check mode "fix")
  | { kind: "fix"; sessionId: string }
  // sprint 5: questions to a reading text (session kind "reading")
  | { kind: "reading"; id: string }
  // sprint 9: «Проверить уровень» (session kind "level_check")
  | { kind: "levelCheck"; band: Band };

const whatKey = (w: StartWhat) => (w.kind === "review" || w.kind === "fix" ? `${w.kind}:${w.sessionId}` : w.kind === "levelCheck" ? `levelCheck:${w.band}` : `${w.kind}:${w.id}`);

/**
 * Start a session (lesson, scenario «Разыграть», media «Упражнения», review of mistakes, questions to a text) → the player. One
 * Idempotency-Key per tap, reused when the answer was lost (the same session, not a second one). 409 SESSION_ACTIVE —
 * a sheet «Продолжить / Отменить и начать новое». Sprint 9 (F9-3): `replacing` — the session the learner already chose
 * to leave («Слишком сложно» → a simpler lesson): when it is the one in the way, it is cancelled and the new one starts,
 * without the sheet; another unfinished session still asks.
 */
export function useStartSession() {
  const { bff, nav } = useApp();
  const key = useRef<{ what: string; key: string } | null>(null);
  const [conflict, setConflict] = useState<{ sessionId: string; title: Localized | null; what: StartWhat } | null>(null);

  const call = (w: StartWhat, k: string): Promise<LessonSession> => {
    switch (w.kind) {
      case "lesson":
        return bff.startLesson(w.id, k);
      case "scenario":
        return bff.startScenario(w.id, k);
      case "media":
        return bff.startMedia(w.id, k);
      case "review":
        return bff.startReview(w.sessionId, k);
      case "fix":
        return bff.startFix(w.sessionId, k);
      case "reading":
        return bff.startReading(w.id, k);
      case "levelCheck":
        return bff.startLevelCheck(w.band, k);
    }
  };

  const open = (sessionId: string, replace = false) => {
    playerMarker.set(sessionId);
    haptic.impact("medium");
    if (replace) nav.replace({ name: "player", sessionId });
    else nav.push({ name: "player", sessionId });
  };

  /** Cancel the session in the way; already finished or cancelled elsewhere — fine, the new one starts anyway. */
  const cancel = async (sessionId: string) => {
    try {
      await bff.cancelSession(sessionId);
    } catch (e) {
      if (!(e instanceof ApiError && (e.code === "SESSION_STATE" || e.code === "SESSION_NOT_FOUND"))) throw e;
    }
  };

  const start = useAction(async (w: StartWhat, opts: { replace?: boolean; replacing?: string } = {}) => {
    const id = whatKey(w);
    for (let attempt = 0; ; attempt++) {
      if (key.current?.what !== id) key.current = { what: id, key: newIdempotencyKey() };
      try {
        const s = await call(w, key.current.key);
        key.current = null;
        open(s.session_id, opts.replace);
        return;
      } catch (e) {
        if (e instanceof ApiError && e.code === "SESSION_ACTIVE" && typeof e.details.session_id === "string") {
          key.current = null;
          const busyWith = e.details.session_id;
          // the session the learner chose to leave: close it and start this one (once — another one asks)
          if (attempt === 0 && opts.replacing && busyWith.toLowerCase() === opts.replacing.toLowerCase()) {
            await cancel(busyWith);
            continue;
          }
          const title = e.details.title && typeof e.details.title === "object" ? (e.details.title as Localized) : null;
          setConflict({ sessionId: busyWith, title, what: w });
          return;
        }
        throw e;
      }
    }
  });

  const resolve = useAction(async (choice: "continue" | "cancel") => {
    const c = conflict;
    if (!c) return;
    if (choice === "continue") {
      setConflict(null);
      open(c.sessionId);
      return;
    }
    await cancel(c.sessionId);
    setConflict(null);
    await start.run(c.what);
  });

  const sheet = conflict ? <ActiveSessionSheet title={conflict.title} busy={resolve.busy || start.busy} error={resolve.error} onChoose={(c) => void resolve.run(c)} onClose={() => setConflict(null)} /> : null;
  return { start, sheet, open };
}

function ActiveSessionSheet(props: { title: Localized | null; busy: boolean; error: string | null; onChoose: (c: "continue" | "cancel") => void; onClose: () => void }) {
  const { t, l } = useI18n();
  return (
    <Sheet title={t("as.title")} onClose={props.onClose} testId="active-session-sheet">
      <p className="sub ink">{t("as.text", { title: props.title ? l(props.title) : "—" })}</p>
      <ErrorLine text={props.error} />
      <div className="stack tight">
        <Btn busy={props.busy} onClick={() => props.onChoose("continue")} data-testid="as-continue">
          {t("as.continue")}
        </Btn>
        <Btn variant="dangerOutline" disabled={props.busy} onClick={() => props.onChoose("cancel")} data-testid="as-cancel-new">
          {t("as.cancelNew")}
        </Btn>
      </div>
    </Sheet>
  );
}
