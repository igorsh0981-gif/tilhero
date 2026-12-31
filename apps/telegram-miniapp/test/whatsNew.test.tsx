import { existsSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import type { WhatsNew } from "@tilhero/contracts/bff";
import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import catalogue from "../../../packages/contracts/release-notes.json";
import { artOf, cardsOf, hasWhatsNew, ILLUSTRATION_RE, ILLUSTRATION_SIZE, seenNoteIds } from "../src/domain/whatsNew";
import { I18nProvider } from "../src/i18n";
import { WhatsNewSheet } from "../src/screens/whatsnew/WhatsNewSheet";

const note = (id: string, items: number, link: string | null = null, illustration: string | null = null) => ({
  release_note_id: id,
  slug: id,
  title: `Note ${id}`,
  audience: "existing" as const,
  illustration,
  published_at: "2026-11-17T06:00:00Z",
  items: Array.from({ length: items }, (_, i) => ({ title: `${id} item ${i + 1}`, text: `text ${i + 1}`, link: (i === 0 ? link : null) as never, icon: "bell" as const })),
});

const updates: WhatsNew = { mode: "updates", notes: [note("a", 1, "schedule"), note("b", 2)] };

describe("«Что нового» cards (AT-11)", () => {
  it("one card per item, notes in the server order", () => {
    expect(cardsOf(updates).map((c) => c.key)).toEqual(["a:0", "b:0", "b:1"]);
    expect(cardsOf({ mode: "none", notes: [note("x", 1)] })).toEqual([]);
  });
  it("limits: ≤ 5 notes, ≤ 6 items each, ≤ 12 cards; unknown routes are dropped", () => {
    const many: WhatsNew = { mode: "updates", notes: Array.from({ length: 7 }, (_, i) => note(String(i), 7)) };
    expect(cardsOf(many)).toHaveLength(12);
    const bad = cardsOf({ mode: "updates", notes: [note("z", 1, "javascript:alert(1)")] });
    expect(bad[0]!.item.link).toBeNull();
  });
  it("seen = notes whose cards were on screen", () => {
    const cards = cardsOf(updates);
    expect(seenNoteIds(cards, 0)).toEqual(["a"]);
    expect(seenNoteIds(cards, 1)).toEqual(["a", "b"]);
    expect(seenNoteIds(cards, 2)).toEqual(["a", "b"]);
  });
  it("release 6.1: the illustration goes to the first card of its note only; a key of another shape is dropped", () => {
    const cards = cardsOf({ mode: "updates", notes: [note("s6", 3, "heroes", "s6-heroes"), note("plain", 1), note("odd", 1, null, "../x")] });
    expect(cards.map((c) => c.art?.src ?? null)).toEqual(["/whatsnew/s6-heroes.webp", null, null, null, null]);
    expect(cards[0]!.art).toEqual({ src: "/whatsnew/s6-heroes.webp", width: 1200, height: 675 });
    expect(cards[0]!.item.link).toBe("heroes");
    for (const bad of ["S6", "a/b", "x.webp", "", 5, null, undefined, "a".repeat(33)]) expect(artOf(bad), String(bad)).toBeNull();
  });
  it("release 6.1: every illustration of the catalogue is a 16:9 file of this build, the key shape is the catalogue's", () => {
    const cat = catalogue as { illustrations: Array<{ key: string; width: number; height: number }>; limits: { illustration_pattern: string } };
    expect(ILLUSTRATION_RE.source).toBe(cat.limits.illustration_pattern);
    // sprint 7: s7-social (adults) and s7-family (children: the family together, no podium); sprint 8: s8-plus (14+)
    // and s8-plus-kids (6–13); sprint 9: s9-words (word sets, all lessons) and s9-words-kids (6–13); sprint 10: s10-zh
    // (Chinese, 14+ only — no children's note, К17); sprint 11: s11-uz (Uzbek, 14+ only — К12), s11-check («Проверка
    // урока» in the summary; the picture is shared by s11-check and s11-check-kids); release 11.1: s11-voice (Uzbek
    // sounds — the tts-uz voice, 14+ only); 31.12.2026: y2026 / y2026-kids («Итоги года» — 14+ and 6–13)
    expect(cat.illustrations.map((i) => i.key)).toEqual(["welcome", "s6-heroes", "s7-social", "s7-family", "s8-plus",
      "s8-plus-kids", "s9-words", "s9-words-kids", "s10-zh", "s11-uz", "s11-check", "s11-voice", "y2026", "y2026-kids"]);
    for (const i of cat.illustrations) {
      expect({ width: i.width, height: i.height }).toEqual(ILLUSTRATION_SIZE);
      const file = resolve(__dirname, `../public/whatsnew/${i.key}.webp`);
      expect(existsSync(file), i.key).toBe(true);
      const head = readFileSync(file).subarray(0, 30);
      expect(head.subarray(0, 4).toString("latin1") + head.subarray(8, 12).toString("latin1")).toBe("RIFFWEBP");
      expect([head.readUInt16LE(26) & 0x3fff, head.readUInt16LE(28) & 0x3fff], i.key).toEqual([i.width, i.height]);
    }
  });
  it("sprint 8: the illustrations s8-plus / s8-plus-kids (release-notes.json `illustrations`) are 16:9 WebP files of this build", () => {
    const cat = catalogue as { illustrations: Array<{ key: string; width: number; height: number }>; planned?: unknown };
    const s8 = cat.illustrations.filter((i) => i.key.startsWith("s8-"));
    expect(s8.map((i) => i.key)).toEqual(["s8-plus", "s8-plus-kids"]);
    expect(cat.planned).toBeUndefined();
    for (const i of s8) {
      expect({ width: i.width, height: i.height }).toEqual(ILLUSTRATION_SIZE);
      const file = resolve(__dirname, `../public/whatsnew/${i.key}.webp`);
      expect(existsSync(file), i.key).toBe(true);
      const head = readFileSync(file).subarray(0, 30);
      expect(head.subarray(0, 4).toString("latin1") + head.subarray(8, 12).toString("latin1")).toBe("RIFFWEBP");
      // VP8 (lossy) keeps the size at bytes 26..29, VP8L / VP8X elsewhere — read the chunk kind
      const kind = head.subarray(12, 16).toString("latin1");
      const size = kind === "VP8 " ? [head.readUInt16LE(26) & 0x3fff, head.readUInt16LE(28) & 0x3fff] : kind === "VP8X" ? [head.readUIntLE(24, 3) + 1, head.readUIntLE(27, 3) + 1] : null;
      expect(size, `${i.key}: ${kind}`).toEqual([i.width, i.height]);
      expect(readFileSync(file).length, i.key).toBeLessThan(150_000);
    }
    expect(artOf("s8-plus")).toEqual({ src: "/whatsnew/s8-plus.webp", width: 1200, height: 675 });
  });
  it("hasWhatsNew: welcome / updates with at least one card", () => {
    expect(hasWhatsNew(updates)).toBe(true);
    expect(hasWhatsNew({ mode: "welcome", notes: [] })).toBe(false);
    expect(hasWhatsNew(null)).toBe(false);
  });
});

function renderSheet(data: WhatsNew, lang: "ru" | "uz" = "ru") {
  const onClose = vi.fn();
  render(
    <I18nProvider initial={lang}>
      <WhatsNewSheet data={data} onClose={onClose} />
    </I18nProvider>,
  );
  return onClose;
}

describe("WhatsNewSheet", () => {
  it("updates: pages through the cards, «Понятно» on the last one reports every note once", async () => {
    const onClose = renderSheet(updates);
    expect(screen.getByRole("dialog", { name: "Что изменилось" })).toBeInTheDocument();
    expect(screen.getByText("С вашего прошлого входа")).toBeInTheDocument();
    expect(screen.getByText("1 из 3")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Дальше" }));
    await userEvent.click(screen.getByRole("button", { name: "Дальше" }));
    await userEvent.click(screen.getByRole("button", { name: "Понятно" }));
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(onClose).toHaveBeenCalledWith(["a", "b"], null);
  });
  it("closing early reports only what was shown", async () => {
    const onClose = renderSheet(updates);
    await userEvent.click(screen.getByRole("button", { name: "Закрыть" }));
    expect(onClose).toHaveBeenCalledWith(["a"], null);
  });
  it("«Подробнее» leads to the item's route; no route — no button", async () => {
    const onClose = renderSheet(updates);
    await userEvent.click(screen.getByRole("button", { name: "Подробнее" }));
    expect(onClose).toHaveBeenCalledWith(["a"], "schedule");
    onClose.mockClear();
  });
  it("Escape closes like the cross", async () => {
    const onClose = renderSheet({ mode: "welcome", notes: [note("w", 2)] });
    expect(screen.getByRole("dialog", { name: "Знакомство с TilHero" })).toBeInTheDocument();
    await userEvent.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalledWith(["w"], null);
  });
  it("release 6.1: the illustration on top of the note's first card — full width, 16:9 box reserved, alt = note title", async () => {
    renderSheet({ mode: "updates", notes: [note("s6", 2, "heroes", "s6-heroes"), note("w", 1, null, "welcome")] });
    let img = screen.getByRole("img", { name: "Note s6" });
    expect(img).toHaveAttribute("src", "/whatsnew/s6-heroes.webp");
    expect(img).toHaveAttribute("width", "1200");
    expect(img).toHaveAttribute("height", "675");
    expect(screen.getByTestId("wn-art")).toHaveClass("wn-art");
    // the second card of the same note — no picture
    await userEvent.click(screen.getByRole("button", { name: "Дальше" }));
    expect(screen.queryByTestId("wn-art")).toBeNull();
    // the next note — its own picture
    await userEvent.click(screen.getByRole("button", { name: "Дальше" }));
    img = screen.getByRole("img", { name: "Note w" });
    expect(img).toHaveAttribute("src", "/whatsnew/welcome.webp");
  });
  it("release 6.1: a picture that fails to load is dropped — the card looks as before; no illustration — no picture", async () => {
    renderSheet({ mode: "updates", notes: [note("s6", 1, null, "s6-heroes"), note("plain", 1)] });
    fireEvent.error(screen.getByRole("img", { name: "Note s6" }));
    expect(screen.queryByTestId("wn-art")).toBeNull();
    expect(screen.getByTestId("wn-card")).toHaveTextContent("s6 item 1");
    await userEvent.click(screen.getByRole("button", { name: "Дальше" }));
    expect(screen.queryByRole("img")).toBeNull();
  });
  it("Uzbek texts of the sheet", () => {
    renderSheet({ mode: "welcome", notes: [note("w", 2)] }, "uz");
    expect(screen.getByRole("dialog", { name: "TilHero bilan tanishuv" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Keyingisi" })).toBeInTheDocument();
  });
});
