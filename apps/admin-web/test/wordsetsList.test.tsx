/**
 * Sprint 9, F9-11: the list of word sets shows the category and the number of words of the latest version — a draft is
 * saved in place (the same version number), so the meta is cached by key, version and `updated_at`, dropped by the
 * Workspace of the set on every change, and taken from the row itself when admin-bff gives it (`word_set`).
 */
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ContentRow } from "@tilhero/contracts/admin";
import { api } from "../src/api/client";
import { forgetWordSetMeta, rowMeta, useWordSetMeta, type WordSetRow } from "../src/screens/content/WordSetsTab";

let payload: { category: "pos" | "topic"; part_of_speech: string | null; topic: string | null; words: number } = { category: "pos", part_of_speech: "verb", topic: null, words: 8 };
const versionCalls: string[] = [];

beforeEach(() => {
  versionCalls.length = 0;
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input: RequestInfo | URL) => {
    const url = new URL(String(input), "http://x");
    versionCalls.push(url.pathname);
    const body = {
      key: "ws-verbs-a0",
      version: 2,
      status: "draft",
      payload: { category: payload.category, part_of_speech: payload.part_of_speech, topic: payload.topic, icon: "verb", words: Array.from({ length: payload.words }, (_, i) => ({ word_id: `w${i}` })) },
    };
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  api.setCsrf("csrf-test");
  api.hooks = {};
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const row = (p: Partial<WordSetRow> = {}): WordSetRow => ({
  kind: "word_set",
  key: "ws-verbs-a0",
  title: { ru: "Глаголы A0", uz: "A0 feʼllari" },
  published_version: 1,
  latest_version: 2,
  latest_status: "draft",
  level: "A0",
  updated_at: "2026-11-30T08:00:00Z",
  updated_by_name: null,
  rights_warning: null,
  ...p,
});

function Probe({ rows }: { rows: WordSetRow[] }) {
  const { meta } = useWordSetMeta(rows);
  const m = meta(rows[0]!);
  return <p data-testid="meta">{m ? `${m.category}:${m.part_of_speech ?? m.topic}:${m.words}` : m === null ? "none" : "…"}</p>;
}

describe("word sets list: the meta of a draft saved in place (F9-11)", () => {
  it("a saved draft (new updated_at, the same version) is read again", async () => {
    const key = "ws-cache-a";
    payload = { category: "pos", part_of_speech: "verb", topic: null, words: 8 };
    const { rerender } = render(<Probe rows={[row({ key })]} />);
    await waitFor(() => expect(screen.getByTestId("meta")).toHaveTextContent("pos:verb:8"));
    expect(versionCalls).toEqual([`/admin/v1/content/word_set/${key}/versions/2`]);
    // the methodist moved the set to «Темы» and added a word: the same version 2, a new updated_at
    payload = { category: "topic", part_of_speech: null, topic: "food", words: 9 };
    rerender(<Probe rows={[row({ key, updated_at: "2026-11-30T08:05:00Z" })]} />);
    await waitFor(() => expect(screen.getByTestId("meta")).toHaveTextContent("topic:food:9"));
    expect(versionCalls).toHaveLength(2);
  });

  it("the Workspace drops the meta of its set: read again even with the same updated_at", async () => {
    const key = "ws-cache-b";
    payload = { category: "pos", part_of_speech: "verb", topic: null, words: 8 };
    const r = row({ key });
    const first = render(<Probe rows={[r]} />);
    await waitFor(() => expect(screen.getByTestId("meta")).toHaveTextContent("pos:verb:8"));
    first.unmount();
    // the list after «Сохранить» (onChanged): the cache of this set is dropped, the row is the same
    payload = { category: "pos", part_of_speech: "verb", topic: null, words: 10 };
    forgetWordSetMeta(key);
    render(<Probe rows={[{ ...r }]} />);
    await waitFor(() => expect(screen.getByTestId("meta")).toHaveTextContent("pos:verb:10"));
    expect(versionCalls).toHaveLength(2);
  });

  it("the meta from the row of admin-bff: no request for the version", async () => {
    const r = row({ key: "ws-cache-c", word_set: { category: "topic", part_of_speech: null, topic: "food", words_count: 12 } });
    expect(rowMeta(r)).toEqual({ category: "topic", part_of_speech: null, topic: "food", icon: "verb", words: 12 });
    expect(rowMeta(row() as ContentRow)).toBeNull();
    render(<Probe rows={[r]} />);
    expect(screen.getByTestId("meta")).toHaveTextContent("topic:food:12");
    await new Promise((res) => setTimeout(res, 20));
    expect(versionCalls).toEqual([]);
  });
});
