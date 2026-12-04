/**
 * «Контент» → «Наборы слов» (sprint 9, content.read; AT-113/114): the list of word sets with the filters of the catalog
 * (search, status, level) and the category («Части речи» / «Темы»), each row with its category, part of speech or topic
 * and the number of words; the set opens in the shared Workspace (versions and the life cycle as lessons: draft → check
 * → submit → review by another methodist → publication (step-up) → archive / rollback). Route #/content/wordsets[/<key>].
 *
 * The meta of a row (category, part of speech or topic, number of words — of the latest version, a draft too): from the row
 * itself when admin-bff gives it (`word_set`, optional), otherwise from its latest version (one request per set, at most
 * 4 at a time). The cache is keyed by key, version and `updated_at`: a draft is saved in place (the same version number),
 * so a saved draft must not keep its old meta (F9-11) — the Workspace of the set also drops it on every change.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import type { ContentRow } from "@tilhero/contracts/admin";
import type { Band, VersionStatus, WordSetCategory, WordSetPayload } from "@tilhero/contracts/content";
import { Content } from "../../api/endpoints";
import { useI18n, type MessageKey } from "../../i18n";
import { useNav } from "../../shell/navctx";
import { Icon } from "../../ui/Icon";
import { LoadError } from "../../ui/LoadError";
import { Btn, Empty, Pill, Select, Spinner } from "../../ui/kit";
import { BANDS, STATUSES } from "./model";
import { SPECS } from "./specs";
import { useTopicLabel } from "./WordSetEditor";
import { metaOf, type WordSetMeta } from "./wordSets";
import { STATUS_TONE, Workspace } from "./Workspace";

const KIND = "word_set" as const;
/** A row of the list; `word_set` (admin.ts WordSetRowInfo) — the meta of the latest version from admin-bff, optional
 *  (absent with a catalog before the review fix F9-11). */
export type WordSetRow = ContentRow;
/** meta of «key@latest_version@updated_at» (null — the version could not be read: the row stays, without its category) */
const META = new Map<string, WordSetMeta | null>();
const PARALLEL = 4;
const metaId = (r: ContentRow) => `${r.key}@${r.latest_version}@${r.updated_at}`;
/** The meta the row carries itself (admin-bff), or null — read the version. */
export function rowMeta(r: WordSetRow): WordSetMeta | null {
  const w = r.word_set;
  if (!w || (w.category !== "pos" && w.category !== "topic")) return null;
  return { category: w.category, part_of_speech: w.part_of_speech ?? null, topic: w.topic ?? null, icon: "verb", words: Math.max(0, w.words_count | 0) };
}
/** Forget the cached meta of a set (its draft was saved, submitted, published, archived or rolled back). */
export function forgetWordSetMeta(key: string): void {
  for (const id of [...META.keys()]) if (id.startsWith(`${key}@`)) META.delete(id);
}

/** Loads the meta of the rows not cached yet (≤ 4 requests at a time); re-renders as they arrive. */
export function useWordSetMeta(rows: readonly WordSetRow[] | null): { meta: (r: ContentRow) => WordSetMeta | null | undefined; pending: number } {
  const [, bump] = useState(0);
  const inflight = useRef(new Set<string>());
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  useEffect(() => {
    if (!rows) return;
    // a newer list stops this queue; the requests already sent still fill the cache and re-render
    let live = true;
    const queue = rows.filter((r) => !rowMeta(r));
    const next = async (): Promise<void> => {
      let r = queue.shift();
      while (r && (META.has(metaId(r)) || inflight.current.has(metaId(r)))) r = queue.shift();
      if (!r || !live) return;
      const id = metaId(r);
      inflight.current.add(id);
      try {
        const v = await Content.version<WordSetPayload>(KIND, r.key, r.latest_version);
        META.set(id, metaOf(v.payload));
      } catch {
        META.set(id, null);
      } finally {
        inflight.current.delete(id);
      }
      if (mounted.current) bump((n) => n + 1);
      return next();
    };
    for (let k = 0; k < PARALLEL; k++) void next();
    return () => {
      live = false;
    };
  }, [rows]);
  const id = metaId;
  return { meta: (r) => rowMeta(r) ?? META.get(id(r)), pending: rows ? rows.filter((r) => !rowMeta(r) && !META.has(id(r))).length : 0 };
}

export function WordSetsTab({ routeKey }: { routeKey: string | null }) {
  const { navigate } = useNav();
  const { t } = useI18n();
  const [mode, setMode] = useState<"open" | "new">("open");
  const [tick, setTick] = useState(0);
  useEffect(() => setMode("open"), [routeKey]);
  const open = (k: string) => {
    setMode("open");
    navigate("content", `wordsets/${k}`);
  };
  return (
    <div className="ct-split" data-testid="wordsets">
      <WordSetList selected={mode === "new" ? null : routeKey} onSelect={open} onNew={() => setMode("new")} tick={tick} />
      <div className="ct-main">
        {mode === "new" ? (
          <Workspace key="new-word_set" spec={SPECS.word_set} entityKey={null} onOpen={(k) => (setTick((n) => n + 1), open(k))} onChanged={() => setTick((n) => n + 1)} onCancelNew={() => setMode("open")} />
        ) : routeKey ? (
          <Workspace
            key={`word_set/${routeKey}`}
            spec={SPECS.word_set}
            entityKey={routeKey}
            onOpen={open}
            onChanged={() => {
              // the category and the words of a saved draft: re-read in the list (F9-11)
              forgetWordSetMeta(routeKey);
              setTick((n) => n + 1);
            }}
          />
        ) : (
          <section className="panel">
            <Empty icon="template" title={t("ct.pick.word_set")} text={t("ws.pickM")} testId="ct-pick" />
          </section>
        )}
      </div>
    </div>
  );
}

function WordSetList({ selected, onSelect, onNew, tick }: { selected: string | null; onSelect: (key: string) => void; onNew: () => void; tick: number }) {
  const { t, tp, fmt } = useI18n();
  const topicLabel = useTopicLabel();
  const [q, setQ] = useState("");
  const [status, setStatus] = useState<VersionStatus | "">("");
  const [level, setLevel] = useState<Band | "">("");
  const [category, setCategory] = useState<WordSetCategory | "">("");
  const [rows, setRows] = useState<ContentRow[] | null>(null);
  const [cursor, setCursor] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const req = useRef(0);
  const load = useCallback(
    async (more?: string | null) => {
      const id = ++req.current;
      try {
        const r = await Content.list(KIND, { q: q.trim() || undefined, status, level, cursor: more ?? null, limit: 100 });
        if (id !== req.current) return;
        setRows((xs) => (more && xs ? [...xs, ...r.items] : r.items));
        setCursor(r.next_cursor);
        setError(null);
      } catch (e) {
        if (id === req.current) setError(e);
      }
    },
    [q, status, level],
  );
  useEffect(() => {
    const tm = setTimeout(() => void load(), q ? 250 : 0);
    return () => clearTimeout(tm);
  }, [load, q, tick]);
  const { meta, pending } = useWordSetMeta(rows);
  const shown = (rows ?? []).filter((r) => !category || meta(r)?.category === category);
  const kindOf = (m: WordSetMeta) => (m.category === "pos" ? (m.part_of_speech ? t(`pos.${m.part_of_speech}` as MessageKey) : "—") : m.topic ? topicLabel(m.topic) : "—");
  return (
    <section className="panel ct-list" aria-labelledby="ctl-word_set" data-testid="list-word_set">
      <div className="panel-h">
        <h2 className="panel-t grow" id="ctl-word_set">
          {t("kinds.word_set")}
        </h2>
        <Btn size="sm" kind="primary" icon="plus" label={t("ct.new")} perm="content.edit" onClick={onNew} testId="new-word_set" />
      </div>
      <div className="ct-filters">
        <div className="input-wrap">
          <Icon name="search" />
          <input className="input" type="search" value={q} placeholder={t("ct.searchPh")} aria-label={t("ct.search")} onChange={(e) => setQ(e.target.value)} data-testid="q-word_set" />
        </div>
        <div className="row ws-filters">
          <Select<WordSetCategory | ""> id="cat-word_set" label={t("ws.category")} value={category} onChange={setCategory} options={[{ v: "", label: t("ws.allCats") }, ...(["pos", "topic"] as const).map((c) => ({ v: c, label: t(`wcat.${c}`) }))]} testId="cat-word_set" />
          <Select<VersionStatus | ""> id="st-word_set" label={t("col.status")} value={status} onChange={setStatus} options={[{ v: "", label: t("ct.allStatuses") }, ...STATUSES.map((s) => ({ v: s, label: t(`vst.${s}` as MessageKey) }))]} testId="st-word_set" />
          <Select<Band | ""> id="lv-word_set" label={t("le.level")} value={level} onChange={setLevel} options={[{ v: "", label: t("ct.allLevels") }, ...BANDS.map((b) => ({ v: b, label: b }))]} testId="lv-word_set" />
        </div>
      </div>
      {category && pending > 0 && (
        <p className="xs muted ws-meta-wait" data-testid="wse-meta-wait">
          {t("ws.metaWait", { n: pending })}
        </p>
      )}
      {error && !rows ? (
        <div className="panel-b">
          <LoadError error={error} onRetry={() => void load()} />
        </div>
      ) : !rows ? (
        <Spinner label={t("common.loading")} />
      ) : shown.length ? (
        <ul className="ct-rows">
          {shown.map((r) => {
            const m = meta(r);
            return (
              <li key={r.key}>
                <button type="button" className="ct-row" aria-current={selected === r.key ? "true" : undefined} onClick={() => onSelect(r.key)} data-testid={`row-${r.key}`}>
                  <span className="ct-row-t">{r.title.ru || r.key}</span>
                  <span className="ct-row-m">
                    <span className="mono">{r.key}</span>
                    {r.level && <span className="tag">{r.level}</span>}
                    {m ? (
                      <>
                        <span className="tag plain" data-testid={`wse-cat-${r.key}`}>
                          {t(`wcat.${m.category}`)} · {kindOf(m)}
                        </span>
                        <span className="xs muted">{tp("ws.wordsN", m.words)}</span>
                      </>
                    ) : m === undefined ? (
                      <span className="xs muted" aria-hidden="true">
                        …
                      </span>
                    ) : null}
                  </span>
                  <span className="ct-row-s">
                    <Pill tone={STATUS_TONE[r.latest_status]}>
                      v{r.latest_version} · {t(`vst.${r.latest_status}` as MessageKey)}
                    </Pill>
                    {r.published_version != null && r.published_version !== r.latest_version && (
                      <Pill tone="good" dot={false}>
                        {t("ct.pubV", { v: r.published_version })}
                      </Pill>
                    )}
                  </span>
                  <span className="ct-row-u">
                    {fmt.dateTime(r.updated_at)}
                    {r.updated_by_name ? ` · ${r.updated_by_name}` : ""}
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      ) : category && pending > 0 ? (
        <Spinner label={t("common.loading")} />
      ) : (
        <Empty icon="inbox" title={t("ct.emptyList")} text={q || status || level || category ? t("ct.emptyFiltered") : t("ws.emptyM")} testId="wse-empty" />
      )}
      {cursor && (
        <div className="more-row">
          <Btn size="sm" icon="down" label={t("common.loadMore")} onClick={() => void load(cursor)} />
        </div>
      )}
    </section>
  );
}
