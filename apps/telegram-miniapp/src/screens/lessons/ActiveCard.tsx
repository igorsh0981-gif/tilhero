import type { LessonSession } from "@tilhero/contracts/bff";
import { isOpen } from "../../domain/lessons";
import { useI18n, type MessageKey } from "../../i18n";
import { useApp } from "../../state/app";
import { Icon } from "../../ui/Icon";
import { Btn, Margin, NoBreakHyphens } from "../../ui/kit";

// sprint 9: its own module — Home (start chunk) shows the card, the «Уроки» tab is a lazy chunk
/** «Продолжить урок»: an unfinished session of the learner (ready / in progress / paused up to 72 h). */
export function ActiveCard({ session, compact }: { session: LessonSession | null; compact?: boolean }) {
  const { nav } = useApp();
  const { t, l, fmt } = useI18n();
  if (!session || !isOpen(session)) return null;
  const stage = session.stage ? t(`st.${session.stage}` as MessageKey) : null;
  return (
    <Margin>
      <section className="card lift ls-active" aria-labelledby="ls-active-cap" data-testid="active-card">
        <div className="cap" id="ls-active-cap">{t("ls.active.cap")} · {t(`ls.kind.${session.kind}` as MessageKey)}</div>
        <h2 className={compact ? "h3" : "h2"}><NoBreakHyphens text={l(session.title)} /></h2>
        <p className="sub">
          {session.status === "paused" && session.expires_at ? t("ls.active.paused", { date: fmt.dateTime(session.expires_at).replace(" ", "\u00A0") }) : stage ? t("ls.active.going", { stage }) : ""}
        </p>
        <Btn onClick={() => nav.push({ name: "player", sessionId: session.session_id })} data-testid="active-continue">
          <Icon name="play" size={18} />
          {t("ls.continue")}
        </Btn>
      </section>
    </Margin>
  );
}
