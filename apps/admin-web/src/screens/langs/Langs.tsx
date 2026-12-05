/**
 * «Языки и курсы» (content.read; changes — lang.manage with step-up; ADM-LANG-01/02, AT-31): the reference of languages
 * (Language: names, script, variants, ASR/TTS, limitations, status) and the cards of language pairs (PairCard: status
 * on the path planned → development → review → pilot → published, readiness of the course — skills, lessons,
 * scenarios, rubrics, media, diagnostic test, checked localisations — and learners). A new pair is a record, not code.
 * Publication of a pair that is not ready answers 422 PAIR_NOT_READY {missing}: the missing parts are listed.
 * Sprint 10: the script Hans (simplified hanzi, zh) and the audiences of a pair (`audiences`: ru-zh — teens and adults;
 * none — everyone, as before).
 * Sprint 11 (INTERNAL_API §0, §3.1, §3.6, Уточнение 4): the language uz and the pair ru-uz (teens and adults). The voice
 * of a language is one lever (`Language.tts.provider`): empty — no voice (К7: no «на слух» steps, the button only with a
 * voice of the device), «device» — the voice of the phone, «server» — the tts service (the «на слух» steps of lessons and
 * review, the play button) — new sessions follow it at once, without a deploy; for uz the owner turns «server» on after
 * the model is checked and warmed up. The voice of a pair = the voice of its target language (shown on the card). The
 * content locales of a pair (`ui_locales`, К5 — texts of the course, not the interface: ru-uz — RU only) do not change
 * while the pair has a course (catalog 422 PAIR_INVALID {field: "ui_locales"}).
 */
import { useCallback, useEffect, useState } from "react";
import type { AudienceSegment, Language, LanguagePair, PairStatus } from "@tilhero/contracts/content";
import type { ContentRow, PairCard } from "@tilhero/contracts/admin";
import { Content, Languages } from "../../api/endpoints";
import { ApiError } from "../../api/errors";
import { useI18n, type MessageKey } from "../../i18n";
import { useSession } from "../../state/session";
import { Icon } from "../../ui/Icon";
import { LoadError } from "../../ui/LoadError";
import { Btn, Callout, cx, Empty, FieldErr, Pill, Spinner, type Tone } from "../../ui/kit";
import { Drawer } from "../../ui/overlays";
import { useToast } from "../../ui/toasts";
import { errText } from "../../ui/errors";

export const PAIR_STATUSES: readonly PairStatus[] = ["planned", "development", "review", "pilot", "published", "archived"];
const PATH: readonly PairStatus[] = ["planned", "development", "review", "pilot", "published"];
export const PAIR_TONE: Record<PairStatus, Tone> = { planned: "neutral", development: "info", review: "warn", pilot: "accent", published: "good", archived: "neutral" };
export const MISSING_KEYS = ["course", "lessons", "rubrics", "locales", "diagnostic_test", "scenarios", "skills"] as const;
/** Sprint 11 (Уточнение 4): the values of the voice lever of a language (Language.tts.provider); "" — no voice. */
export const VOICE_PROVIDERS = ["", "device", "server"] as const;
/** The voices a language offers by default when its voice is turned on (the variants of scenario characters). */
const DEFAULT_VOICES: Readonly<Record<string, readonly string[]>> = { en: ["en-GB", "en-US"], zh: ["zh-CN", "zh-CN-m"], uz: ["uz-UZ", "uz-UZ-m"] };
/** The voice of a language as the reference of pairs gives it (catalog `pair_view.voice`): server | device | null. */
export const voiceOf = (l: Pick<Language, "tts"> | undefined): string | null => l?.tts?.provider || null;
const LANG_RE = /^[a-z]{2,3}(-[A-Z]{2})?$/;
const PAIR_RE = /^[a-z]{2,3}-[a-z]{2,3}$/;
const AUDIENCES: readonly AudienceSegment[] = ["kids", "teens", "adults"];
const CONTROL = /[\u0000-\u001f\u007f-\u009f\u061c\u200b-\u200f\u2028-\u202e\u2060-\u2064\u2066-\u2069\ufeff]/;

export function LangsPage() {
  const { t } = useI18n();
  const [langs, setLangs] = useState<Language[] | null>(null);
  const [pairs, setPairs] = useState<PairCard[] | null>(null);
  const [courses, setCourses] = useState<ContentRow[]>([]);
  const [error, setError] = useState<unknown>(null);
  const [pairErr, setPairErr] = useState<unknown>(null);
  const [editLang, setEditLang] = useState<Language | "new" | null>(null);
  const [editPair, setEditPair] = useState<LanguagePair | "new" | null>(null);
  const { can } = useSession();
  const load = useCallback(async () => {
    Languages.list()
      .then((r) => (setLangs(r.items), setError(null)))
      .catch(setError);
    Languages.pairs()
      .then((r) => (setPairs(r.items), setPairErr(null)))
      .catch(setPairErr);
    Content.list("course", { limit: 100 })
      .then((r) => setCourses(r.items))
      .catch(() => setCourses([]));
  }, []);
  useEffect(() => {
    void load();
  }, [load]);
  return (
    <div className="stack" data-testid="langs">
      <section className="panel" aria-labelledby="pairs-h">
        <div className="panel-h">
          <h2 className="panel-t grow" id="pairs-h">
            <Icon name="globe" /> {t("lg.pairs")}
          </h2>
          {can("lang.manage") && <Btn size="sm" kind="primary" icon="plus" label={t("lg.addPair")} onClick={() => setEditPair("new")} testId="lg-add-pair" />}
        </div>
        <div className="panel-b">
          <p className="small muted">{t("lg.pairsHint")}</p>
          {pairErr && !pairs ? (
            <LoadError error={pairErr} onRetry={() => void load()} />
          ) : !pairs ? (
            <Spinner label={t("common.loading")} />
          ) : pairs.length ? (
            <div className="pair-grid">
              {pairs.map((p) => (
                <PairCardView key={p.pair_id} p={p} voice={langs ? voiceOf(langs.find((l) => l.code === p.target)) : undefined} onEdit={can("lang.manage") ? () => setEditPair(p) : undefined} />
              ))}
            </div>
          ) : (
            <Empty icon="globe" title={t("lg.noPairs")} />
          )}
        </div>
      </section>

      <section className="panel" aria-labelledby="langs-h" data-testid="lg-langs">
        <div className="panel-h">
          <h2 className="panel-t grow" id="langs-h">
            <Icon name="book" /> {t("lg.langs")}
          </h2>
          {can("lang.manage") && <Btn size="sm" icon="plus" label={t("lg.addLang")} onClick={() => setEditLang("new")} testId="lg-add-lang" />}
        </div>
        {error && !langs ? (
          <div className="panel-b">
            <LoadError error={error} onRetry={() => void load()} />
          </div>
        ) : !langs ? (
          <Spinner label={t("common.loading")} />
        ) : (
          <div className="table-wrap">
            <table className="tbl">
              <thead>
                <tr>
                  <th scope="col">{t("lg.col.code")}</th>
                  <th scope="col">{t("lg.col.name")}</th>
                  <th scope="col">{t("lg.col.script")}</th>
                  <th scope="col">{t("lg.col.voice")}</th>
                  <th scope="col">{t("lg.col.limits")}</th>
                  <th scope="col">{t("col.status")}</th>
                  <th scope="col">
                    <span className="sr-only">{t("ct.col.actions")}</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {langs.map((l) => (
                  <tr key={l.code} data-testid={`lg-row-${l.code}`}>
                    <td className="mono">{l.code}</td>
                    <td>
                      <b>{l.name.ru}</b>
                      <div className="cell-sub">
                        {l.name.uz} · {l.name.en}
                      </div>
                    </td>
                    <td className="small">
                      {l.script}
                      {l.variants.length > 0 && <div className="cell-sub mono">{l.variants.join(", ")}</div>}
                    </td>
                    <td className="small">
                      <div>ASR: {l.asr ? `${l.asr.provider} · ${l.asr.model}` : t("lg.none")}</div>
                      <div className="cell-sub">TTS: {l.tts ? `${l.tts.provider} · ${l.tts.voices.join(", ")}` : t("lg.none")}</div>
                      <VoicePill voice={voiceOf(l)} testId={`lg-voice-${l.code}`} />
                    </td>
                    <td className="small wrap-any">{l.limitations ?? "—"}</td>
                    <td>
                      <Pill tone={l.status === "active" ? "good" : "neutral"}>{t(`lgs.${l.status}` as MessageKey)}</Pill>
                    </td>
                    <td className="actions-cell">{can("lang.manage") && <Btn size="xs" icon="edit" label={t("lg.edit")} onClick={() => setEditLang(l)} testId={`lg-edit-${l.code}`} />}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      {!can("lang.manage") && (
        <p className="xs muted row" data-testid="lg-readonly">
          <Icon name="lock" /> {t("lg.readonly", { p: "lang.manage" })}
        </p>
      )}
      {editLang && <LangDrawer lang={editLang === "new" ? null : editLang} onClose={() => setEditLang(null)} onSaved={() => (setEditLang(null), void load())} />}
      {editPair && <PairDrawer pair={editPair === "new" ? null : editPair} langs={langs ?? []} courses={courses} onClose={() => setEditPair(null)} onSaved={() => (setEditPair(null), void load())} />}
    </div>
  );
}

/** Sprint 11: the voice of a language or a pair — «сервер» / «устройство» / «нет» (a state with a text, not a colour alone). */
function VoicePill({ voice, testId }: { voice: string | null | undefined; testId?: string }) {
  const { t } = useI18n();
  if (voice === undefined) return null;
  const known = voice == null || voice === "server" || voice === "device";
  return (
    <span className="block">
      <Pill tone={voice === "server" ? "good" : voice === "device" ? "info" : "neutral"} dot={false} testId={testId}>
        {t("lg.voiceIs", { v: known ? t(`lg.voice.${voice ?? "none"}` as MessageKey) : voice })}
      </Pill>
    </span>
  );
}

function PairCardView({ p, voice, onEdit }: { p: PairCard; voice?: string | null; onEdit?: () => void }) {
  const { t, l } = useI18n();
  const idx = PATH.indexOf(p.status);
  const r = p.readiness;
  const Item = ({ k, v, ok }: { k: string; v: string | number; ok: boolean }) => (
    <li className={cx(ok ? "on" : "off")}>
      <Icon name={ok ? "checkCircle" : "alertCircle"} />
      <span className="grow">{k}</span>
      <b className="num">{v}</b>
    </li>
  );
  return (
    <article className={cx("card pair-card", p.status === "published" && "is-live")} aria-labelledby={`pc-${p.pair_id}`} data-testid={`pair-${p.pair_id}`}>
      <div className="row between">
        <div>
          <h3 className="h3" id={`pc-${p.pair_id}`}>
            {p.title.ru || p.pair_id}
          </h3>
          <div className="xs muted">
            <span className="mono">{p.pair_id}</span> · {p.source.toUpperCase()} → {p.target.toUpperCase()} · {t("lg.expl", { l: p.explanation_locales.join(", ").toUpperCase() })}
          </div>
        </div>
        <Pill tone={PAIR_TONE[p.status]} testId={`pair-status-${p.pair_id}`}>
          {t(`ps.${p.status}` as MessageKey)}
        </Pill>
      </div>
      <ol className="stepper sm" aria-label={t("lg.path")}>
        {PATH.map((s, n) => (
          <li key={s} className={cx("sp", n < idx && "done", n === idx && "on")} aria-current={n === idx ? "step" : undefined}>
            {t(`ps.${s}` as MessageKey)}
          </li>
        ))}
      </ol>
      <ul className="ent-list ready-list" aria-label={t("lg.readiness")}>
        <Item k={t("lg.r.skills")} v={r.skills} ok={r.skills > 0} />
        <Item k={t("lg.r.lessons")} v={r.lessons_published} ok={r.lessons_published > 0} />
        <Item k={t("lg.r.scenarios")} v={r.scenarios_published} ok={r.scenarios_published > 0} />
        <Item k={t("lg.r.rubrics")} v={r.rubrics_published} ok={r.rubrics_published > 0} />
        <Item k={t("lg.r.media")} v={r.media_published} ok={r.media_published > 0} />
        <Item k={t("lg.r.test")} v={r.diagnostic_test ?? t("lg.none")} ok={!!r.diagnostic_test} />
        <Item k={t("lg.r.locales")} v={`${Math.round(r.locales_checked_pct)}%`} ok={r.locales_checked_pct >= 100} />
      </ul>
      <div className="row between small">
        <span className="muted">
          {p.audiences?.length ? (
            <span className="block" data-testid={`pair-aud-${p.pair_id}`}>
              {t("lg.forAud", { a: p.audiences.map((a) => t(`ageseg.${a}`)).join(", ") })}
            </span>
          ) : null}
          <span className="block" data-testid={`pair-locales-${p.pair_id}`}>
            {t("lg.contentLocales", { l: p.ui_locales.map((x) => x.toUpperCase()).join(", ") || "—" })}
          </span>
          <VoicePill voice={voice} testId={`pair-voice-${p.pair_id}`} />
          {t("lg.learners")} <b className="num">{p.learners}</b>
          {p.course_id && (
            <>
              {" · "}
              {t("lg.course")} <span className="mono">{p.course_id}</span>
            </>
          )}
          {p.release_at && ` · ${t("lg.release", { d: p.release_at })}`}
        </span>
        {onEdit && <Btn size="xs" icon="edit" label={t("lg.editPair")} onClick={onEdit} testId={`pair-edit-${p.pair_id}`} />}
      </div>
      {p.status !== "published" && <p className="xs muted">{t("lg.soonForLearners", { t: l({ ru: p.title.ru, en: p.pair_id }) })}</p>}
    </article>
  );
}

/* ---------------------------------------------------------------- pair form */

function PairDrawer({ pair, langs, courses, onClose, onSaved }: { pair: LanguagePair | null; langs: Language[]; courses: ContentRow[]; onClose: () => void; onSaved: () => void }) {
  const i18n = useI18n();
  const { t } = i18n;
  const toast = useToast();
  const [d, setD] = useState<LanguagePair>(
    () =>
      pair ?? {
        pair_id: "",
        source: "ru",
        target: "en",
        explanation_locales: ["ru"],
        ui_locales: ["ru", "uz"],
        title: { ru: "", uz: "" },
        status: "planned",
        release_at: null,
        course_id: null,
      },
  );
  const [reason, setReason] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [missing, setMissing] = useState<string[] | null>(null);
  const [busy, setBusy] = useState(false);
  const up = <K extends keyof LanguagePair>(k: K, v: LanguagePair[K]) => (setD((x) => ({ ...x, [k]: v })), setMissing(null), setErr(null));
  const isNew = !pair;
  // sprint 11 (К5): the content locales of a pair with a course change only together with its content (catalog 422)
  const localesLocked = !!pair?.course_id;
  const save = async () => {
    const problems: string[] = [];
    if (!PAIR_RE.test(d.pair_id)) problems.push(t("lg.e.pairId"));
    if (d.source === d.target) problems.push(t("lg.e.same"));
    if (!d.title.ru.trim() || !d.title.uz.trim() || CONTROL.test(d.title.ru + d.title.uz)) problems.push(t("lg.e.title"));
    if (!d.ui_locales.length) problems.push(t("lg.e.ui"));
    if (reason.trim().length < 5) problems.push(t("cmd.errReason", { n: 5 }));
    if (problems.length) {
      setErr(problems.join(" · "));
      return;
    }
    setBusy(true);
    setErr(null);
    try {
      // sprint 10: no audiences — the field is not sent (as before: the pair is for everyone)
      const { audiences, ...rest } = d;
      await Languages.putPair(audiences?.length ? { ...rest, audiences } : rest, reason.trim());
      toast(t("lg.pairSaved", { id: d.pair_id }), "ok", "lang.pair_updated");
      onSaved();
    } catch (e) {
      if (e instanceof ApiError && e.code === "PAIR_NOT_READY") {
        const m = Array.isArray(e.details.missing) ? (e.details.missing as unknown[]).map(String) : [];
        setMissing(m);
        setErr(t("err.PAIR_NOT_READY"));
      } else if (e instanceof ApiError && e.code === "PAIR_INVALID" && e.str("field") === "ui_locales") setErr(t("lg.e.uiLocked"));
      else setErr((e as ApiError)?.cancelled ? t("stepup.cancelled") : errText(i18n, e));
    } finally {
      setBusy(false);
    }
  };
  const langOpts = langs.map((l) => ({ v: l.code, label: `${l.code} · ${l.name.ru}` }));
  return (
    <Drawer
      title={isNew ? t("lg.newPair") : t("lg.editPairT", { id: d.pair_id })}
      onClose={onClose}
      testId="pair-drawer"
      footer={
        <>
          <span className="grow xs muted row">
            <Icon name="smartphoneKey" /> {t("ct.stepUpNote")}
          </span>
          <Btn label={t("common.cancel")} onClick={onClose} />
          <Btn kind="primary" icon="check" label={t("lg.save")} busy={busy} onClick={() => void save()} testId="pair-save" />
        </>
      }
    >
      <div className="stack sm">
        <div className="form-grid">
          <div className="field">
            <label htmlFor="pf-id" className="req">
              {t("lg.pairId")}
            </label>
            <input id="pf-id" className="input mono" value={d.pair_id} disabled={!isNew} maxLength={7} onChange={(e) => up("pair_id", e.target.value.toLowerCase())} data-testid="pf-id" />
          </div>
          <div className="field">
            <label htmlFor="pf-status">{t("col.status")}</label>
            <select id="pf-status" className="select wide" value={d.status} onChange={(e) => up("status", e.target.value as PairStatus)} data-testid="pf-status">
              {PAIR_STATUSES.map((s) => (
                <option key={s} value={s}>
                  {t(`ps.${s}` as MessageKey)}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="pf-src">{t("lg.source")}</label>
            <select id="pf-src" className="select wide" value={d.source} onChange={(e) => up("source", e.target.value)}>
              {langOpts.map((o) => (
                <option key={o.v} value={o.v}>
                  {o.label}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="pf-tgt">{t("lg.target")}</label>
            <select
              id="pf-tgt"
              className="select wide"
              value={d.target}
              onChange={(e) => {
                const target = e.target.value;
                up("target", target);
                // sprint 11 (К5): a new pair learning Uzbek — the texts of its course are RU only
                if (isNew && target === "uz") setD((x) => ({ ...x, target, ui_locales: ["ru"] }));
              }}
              data-testid="pf-target"
            >
              {langOpts.map((o) => (
                <option key={o.v} value={o.v}>
                  {o.label}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="pf-t-ru" className="req">
              {t("lg.titleRu")}
            </label>
            <input id="pf-t-ru" className="input" lang="ru" value={d.title.ru} maxLength={120} onChange={(e) => up("title", { ...d.title, ru: e.target.value })} />
          </div>
          <div className="field">
            <label htmlFor="pf-t-uz" className="req">
              {t("lg.titleUz")}
            </label>
            <input id="pf-t-uz" className={cx("input", !d.title.uz.trim() && !!d.title.ru.trim() && "is-invalid")} lang="uz-Latn" value={d.title.uz} maxLength={120} onChange={(e) => up("title", { ...d.title, uz: e.target.value })} />
          </div>
          <div className="field">
            <label htmlFor="pf-expl">{t("lg.explLocales")}</label>
            <input
              id="pf-expl"
              className="input mono"
              value={d.explanation_locales.join(", ")}
              onChange={(e) =>
                up(
                  "explanation_locales",
                  e.target.value
                    .split(/[,\s]+/)
                    .map((x) => x.trim())
                    .filter((x) => LANG_RE.test(x)),
                )
              }
            />
          </div>
          <fieldset className="field fs" data-testid="pf-locales" aria-describedby="pf-locales-hint">
            <legend className="field-label">{t("lg.uiLocales")}</legend>
            <div className="row">
              {(["ru", "uz"] as const).map((x) => (
                <label key={x} className={cx("check", localesLocked && "is-disabled")}>
                  <input
                    type="checkbox"
                    checked={d.ui_locales.includes(x)}
                    disabled={localesLocked}
                    onChange={(e) => up("ui_locales", (["ru", "uz"] as const).filter((y) => (y === x ? e.target.checked : d.ui_locales.includes(y))))}
                    data-testid={`pf-loc-${x}`}
                  />
                  <span>{x.toUpperCase()}</span>
                </label>
              ))}
            </div>
            <span className="hint" id="pf-locales-hint">
              {t("lg.uiLocalesHint")}
              {localesLocked && (
                <>
                  {" "}
                  <b data-testid="pf-locales-locked">{t("lg.uiLocalesLocked")}</b>
                </>
              )}
            </span>
          </fieldset>
          <div className="field">
            <label htmlFor="pf-course">{t("lg.course")}</label>
            <select id="pf-course" className="select wide" value={d.course_id ?? ""} onChange={(e) => up("course_id", e.target.value || null)} data-testid="pf-course">
              <option value="">{t("lg.noCourse")}</option>
              {d.course_id && !courses.some((c) => c.key === d.course_id) && <option value={d.course_id}>{d.course_id}</option>}
              {courses.map((c) => (
                <option key={c.key} value={c.key}>
                  {c.title.ru} · {c.key}
                </option>
              ))}
            </select>
          </div>
          <fieldset className="field fs" data-testid="pf-aud">
            <legend className="field-label">{t("lg.audiences")}</legend>
            <div className="row">
              {AUDIENCES.map((a) => (
                <label key={a} className="check">
                  <input
                    type="checkbox"
                    checked={!!d.audiences?.includes(a)}
                    onChange={(e) => {
                      const next = e.target.checked ? AUDIENCES.filter((x) => x === a || d.audiences?.includes(x)) : (d.audiences ?? []).filter((x) => x !== a);
                      up("audiences", next.length ? next : null);
                    }}
                    data-testid={`pf-aud-${a}`}
                  />
                  <span>{t(`ageseg.${a}`)}</span>
                </label>
              ))}
            </div>
            <span className="hint">{t("lg.audHint")}</span>
          </fieldset>
          <div className="field">
            <label htmlFor="pf-rel">{t("lg.releaseAt")}</label>
            <input id="pf-rel" className="input" value={d.release_at ?? ""} maxLength={40} placeholder="2027-03" onChange={(e) => up("release_at", e.target.value.trim() ? e.target.value : null)} />
          </div>
        </div>
        <div className="field">
          <label htmlFor="pf-reason" className="req">
            {t("cmd.reason")}
          </label>
          <textarea id="pf-reason" className="textarea" rows={2} maxLength={500} value={reason} placeholder={t("cmd.reasonPh")} onChange={(e) => setReason(e.target.value)} data-testid="pf-reason" />
        </div>
        {d.status === "published" && pair?.status !== "published" && (
          <Callout kind="info" icon="info">
            {t("lg.publishRule")}
          </Callout>
        )}
        <FieldErr msg={err} />
        {missing && (
          <Callout kind="bad" icon="alertCircle" testId="pair-missing">
            <b>{t("lg.missingT")}</b>
            <ul className="plain-list">
              {missing.map((m) => (
                <li key={m} data-testid={`missing-${m}`}>
                  {(MISSING_KEYS as readonly string[]).includes(m) ? t(`lg.m.${m}` as MessageKey) : m}
                </li>
              ))}
            </ul>
          </Callout>
        )}
      </div>
    </Drawer>
  );
}

/* ---------------------------------------------------------------- language form */

function LangDrawer({ lang, onClose, onSaved }: { lang: Language | null; onClose: () => void; onSaved: () => void }) {
  const i18n = useI18n();
  const { t } = i18n;
  const toast = useToast();
  const [d, setD] = useState<Language>(() => lang ?? { code: "", name: { ru: "", uz: "", en: "" }, script: "Latn", variants: [], asr: null, tts: null, limitations: null, status: "planned" });
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const up = <K extends keyof Language>(k: K, v: Language[K]) => (setD((x) => ({ ...x, [k]: v })), setErr(null));
  const save = async () => {
    if (!LANG_RE.test(d.code) || !d.name.ru.trim() || !d.name.uz.trim() || !d.name.en.trim()) {
      setErr(t("lg.e.lang"));
      return;
    }
    setBusy(true);
    try {
      await Languages.put(d);
      toast(t("lg.langSaved", { code: d.code }), "ok", "lang.language_updated");
      onSaved();
    } catch (e) {
      setErr((e as ApiError)?.cancelled ? t("stepup.cancelled") : errText(i18n, e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Drawer
      title={lang ? t("lg.editLangT", { code: d.code }) : t("lg.newLang")}
      onClose={onClose}
      testId="lang-drawer"
      footer={
        <>
          <span className="grow xs muted row">
            <Icon name="smartphoneKey" /> {t("ct.stepUpNote")}
          </span>
          <Btn label={t("common.cancel")} onClick={onClose} />
          <Btn kind="primary" icon="check" label={t("lg.save")} busy={busy} onClick={() => void save()} testId="lang-save" />
        </>
      }
    >
      <div className="form-grid">
        <div className="field">
          <label htmlFor="lf-code" className="req">
            {t("lg.col.code")}
          </label>
          <input id="lf-code" className="input mono" value={d.code} disabled={!!lang} maxLength={6} onChange={(e) => up("code", e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor="lf-status">{t("col.status")}</label>
          <select id="lf-status" className="select wide" value={d.status} onChange={(e) => up("status", e.target.value as Language["status"])}>
            {(["active", "planned"] as const).map((s) => (
              <option key={s} value={s}>
                {t(`lgs.${s}` as MessageKey)}
              </option>
            ))}
          </select>
        </div>
        {(["ru", "uz", "en"] as const).map((k) => (
          <div className="field" key={k}>
            <label htmlFor={`lf-n-${k}`} className="req">
              {t("lg.nameIn", { l: k.toUpperCase() })}
            </label>
            <input id={`lf-n-${k}`} className="input" lang={k === "uz" ? "uz-Latn" : k} value={d.name[k]} maxLength={80} onChange={(e) => up("name", { ...d.name, [k]: e.target.value })} />
          </div>
        ))}
        <div className="field">
          <label htmlFor="lf-script">{t("lg.col.script")}</label>
          <select id="lf-script" className="select wide" value={d.script} onChange={(e) => up("script", e.target.value as Language["script"])}>
            <option value="Latn">Latn</option>
            <option value="Cyrl">Cyrl</option>
            <option value="Hans">{t("lg.scriptHans")}</option>
          </select>
        </div>
        <div className="field span-2">
          <label htmlFor="lf-var">{t("lg.variants")}</label>
          <input
            id="lf-var"
            className="input mono"
            value={d.variants.join(", ")}
            onChange={(e) =>
              up(
                "variants",
                e.target.value
                  .split(/[,\s]+/)
                  .map((x) => x.trim())
                  .filter((x) => LANG_RE.test(x)),
              )
            }
          />
        </div>
        <fieldset className="field fs span-2">
          <legend className="field-label">ASR</legend>
          <label className="check">
            <input type="checkbox" checked={!!d.asr} onChange={(e) => up("asr", e.target.checked ? { provider: "", model: "" } : null)} />
            <span>{t("lg.hasAsr")}</span>
          </label>
          {d.asr && (
            <div className="form-grid">
              <input className="input" aria-label={t("lg.provider")} placeholder={t("lg.provider")} value={d.asr.provider} onChange={(e) => up("asr", { ...d.asr!, provider: e.target.value })} />
              <input className="input" aria-label={t("lg.model")} placeholder={t("lg.model")} value={d.asr.model} onChange={(e) => up("asr", { ...d.asr!, model: e.target.value })} />
            </div>
          )}
        </fieldset>
        <fieldset className="field fs span-2" data-testid="lf-voice" aria-describedby="lf-voice-hint">
          <legend className="field-label">{t("lg.voiceLever")}</legend>
          <div className="row" role="radiogroup" aria-label={t("lg.voiceLever")}>
            {[...VOICE_PROVIDERS, ...(d.tts && !(VOICE_PROVIDERS as readonly string[]).includes(d.tts.provider) ? [d.tts.provider] : [])].map((v) => (
              <label key={v || "none"} className="check">
                <input
                  type="radio"
                  name="lf-voice"
                  checked={v === "" ? !d.tts?.provider : d.tts?.provider === v}
                  onChange={() => up("tts", v === "" ? null : { provider: v, voices: d.tts?.voices.length ? d.tts.voices : [...(DEFAULT_VOICES[d.code] ?? d.variants)] })}
                  data-testid={`lf-voice-${v || "none"}`}
                />
                <span>{(VOICE_PROVIDERS as readonly string[]).includes(v) ? t(`lg.voice.${v || "none"}` as MessageKey) : v}</span>
              </label>
            ))}
          </div>
          {d.tts && (
            <div className="form-grid">
              <input className="input" aria-label={t("lg.provider")} placeholder={t("lg.provider")} value={d.tts.provider} onChange={(e) => up("tts", { ...d.tts!, provider: e.target.value })} data-testid="lf-tts-provider" />
              <input
                className="input mono"
                aria-label={t("lg.voices")}
                placeholder={t("lg.voices")}
                value={d.tts.voices.join(", ")}
                onChange={(e) =>
                  up("tts", {
                    ...d.tts!,
                    voices: e.target.value
                      .split(",")
                      .map((x) => x.trim())
                      .filter(Boolean),
                  })
                }
                data-testid="lf-tts-voices"
              />
            </div>
          )}
          <span className="hint" id="lf-voice-hint">
            {t("lg.voiceHint")}
          </span>
          {d.tts?.provider === "server" && voiceOf(lang ?? undefined) !== "server" && (
            <Callout kind="warn" icon="alert" testId="lf-voice-warn">
              {d.code === "uz" ? t("lg.voiceOnUz") : t("lg.voiceOn")}
            </Callout>
          )}
          {lang && voiceOf(lang) === "server" && d.tts?.provider !== "server" && (
            <Callout kind="info" icon="info" testId="lf-voice-off">
              {t("lg.voiceOff")}
            </Callout>
          )}
        </fieldset>
        <div className="field span-2">
          <label htmlFor="lf-lim">{t("lg.col.limits")}</label>
          <textarea id="lf-lim" className="textarea" rows={2} maxLength={1000} value={d.limitations ?? ""} onChange={(e) => up("limitations", e.target.value.trim() ? e.target.value : null)} />
        </div>
      </div>
      <FieldErr msg={err} />
    </Drawer>
  );
}
