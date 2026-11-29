import type { TgInvoiceStatus } from "./types";
import { onAppVisibility } from "./visibility";
import { getWebApp, isInsideTelegram, supports } from "./webapp";

/**
 * Sprint 8 — payment for Telegram Stars inside the Mini App (APP-BILL-02, INTERNAL_API §1.5): the ONLY way the app opens a
 * payment is `Telegram.WebApp.openInvoice(invoice_link)` with the link the server got from Bot API createInvoiceLink.
 * There is no other way to pay in the Mini App and no link anywhere else (anti-steering, owner decision В1).
 *
 * The status of openInvoice is only a hint (paid / cancelled / failed / pending — not confirmed by the docs, §14 S5):
 * the order of the billing is the source of truth, the screen polls it after the invoice closes (domain/billing).
 *
 *  - only https://t.me/… links are opened (anything else — "invalid", nothing is opened);
 *  - outside Telegram or before Bot API 6.1 — "unsupported" (the screen says to update Telegram);
 *  - one invoice at a time: a second call while one is awaited resolves "busy" at once (a double tap never opens two);
 *    Telegram's own «already open» (WebAppInvoiceOpened: its SDK still holds this invoice) — "busy" too;
 *  - the wait never hangs (review F8-2): it ends with the callback or the `invoiceClosed` event of this invoice, and
 *    without them — "unknown" after `invoiceTiming.waitMs`, a moment (`graceMs`) after the app came back from the
 *    background (document visibility, Telegram `activated`) or when the screen stops waiting (`signal`). Then the screen
 *    asks the billing. A close Telegram reports after that goes to `onInvoiceClosed` listeners (the screen checks again);
 *  - "stuck" (review F8-14): Telegram's SDK frees an invoice only on its `invoiceClosed`; when that is lost, the same
 *    link answers «already open» for good although no window is there. «Already open» for a link whose wait already
 *    ended without a reported close (or «already open» twice in a row) is "stuck": the screen offers to cancel the order
 *    (a new order brings a new link) or to restart TilHero instead of «close the window».
 */
export type InvoiceOutcome = TgInvoiceStatus | "unsupported" | "invalid" | "busy" | "stuck" | "unknown";

/** Timing of the wait (mutable for tests only). */
export const invoiceTiming = {
  /** no word from Telegram this long — stop waiting, ask the billing */
  waitMs: 120_000,
  /** back from the background without the close reported — a moment for a late callback first */
  graceMs: 1_500,
  /** the screen offers «Проверить оплату» while it still waits this long */
  hintMs: 3_000,
  /** «Проверить оплату» polls the order this long (a payment that went through shows up within seconds) */
  checkMs: 15_000,
};

const INVOICE_LINK = /^https:\/\/t\.me\/[A-Za-z0-9_$+\-/=]{1,512}$/;

export function isInvoiceLink(url: unknown): url is string {
  return typeof url === "string" && INVOICE_LINK.test(url);
}

/** openInvoice is there: inside Telegram with Bot API 6.1+. */
export function canOpenInvoice(): boolean {
  const wa = getWebApp();
  return !!wa && isInsideTelegram() && supports("6.1") && typeof wa.openInvoice === "function";
}

const STATUSES: ReadonlySet<string> = new Set(["paid", "cancelled", "failed", "pending"]);
const statusOf = (s: unknown): TgInvoiceStatus => (typeof s === "string" && STATUSES.has(s) ? (s as TgInvoiceStatus) : "pending");

/** The invoice the app is waiting for (one at a time); null — none. */
let waiting: { url: string } | null = null;
/** Links Telegram may still hold without having said so (review F8-14): the wait ended without a reported close
 *  ("unknown") or Telegram said «already open»; any close reported for the link frees it. */
const held = new Set<string>();
/** Closes Telegram reported after the app stopped waiting (a late callback). */
const lateClosed = new Set<(status: TgInvoiceStatus) => void>();

export interface InvoiceWait {
  /** the screen stops waiting (left, «Проверить оплату») — "unknown" at once, the next invoice may open */
  signal?: AbortSignal;
}

export function openInvoice(url: string, o: InvoiceWait = {}): Promise<InvoiceOutcome> {
  if (!isInvoiceLink(url)) return Promise.resolve("invalid");
  if (!canOpenInvoice()) return Promise.resolve("unsupported");
  if (waiting) return Promise.resolve("busy");
  if (o.signal?.aborted) return Promise.resolve("unknown");
  const wa = getWebApp()!;
  return new Promise((resolve) => {
    const me = { url };
    waiting = me;
    let settled = false;
    let grace: ReturnType<typeof setTimeout> | null = null;
    const cleanups: Array<() => void> = [];
    const finish = (outcome: InvoiceOutcome) => {
      if (settled) return;
      settled = true;
      if (waiting === me) waiting = null;
      if (outcome === "unknown" || outcome === "busy" || outcome === "stuck") held.add(url);
      else held.delete(url);
      if (grace) clearTimeout(grace);
      for (const c of cleanups.splice(0)) c();
      resolve(outcome);
    };
    // Telegram's callback; after the wait ended — a late close for the listeners
    const done = (status: unknown) => {
      if (!settled) return finish(statusOf(status));
      held.delete(url);
      for (const l of [...lateClosed]) l(statusOf(status));
    };

    // the invoiceClosed event of this invoice (the SDK sends it with the callback; a client may send only the event)
    const onClosed = (p?: unknown) => {
      const ev = (p ?? {}) as { url?: unknown; status?: unknown };
      if (ev.url === url) finish(statusOf(ev.status));
    };
    try {
      wa.onEvent("invoiceClosed", onClosed);
      cleanups.push(() => wa.offEvent("invoiceClosed", onClosed));
    } catch {
      /* an old client without the event: the callback, the timeout and the visibility still end the wait */
    }
    // back from the background without a word from Telegram: a moment for a late callback, then ask the billing
    cleanups.push(
      onAppVisibility((visible) => {
        if (grace) clearTimeout(grace);
        grace = visible ? setTimeout(() => finish("unknown"), invoiceTiming.graceMs) : null;
      }),
    );
    const timer = setTimeout(() => finish("unknown"), invoiceTiming.waitMs);
    cleanups.push(() => clearTimeout(timer));
    if (o.signal) {
      const onAbort = () => finish("unknown");
      o.signal.addEventListener("abort", onAbort, { once: true });
      cleanups.push(() => o.signal!.removeEventListener("abort", onAbort));
    }

    try {
      wa.openInvoice!(url, done);
    } catch (e) {
      // Telegram still holds this invoice (WebAppInvoiceOpened) — «busy», or «stuck» when its close was already lost
      // (the wait ended without it, or «busy» before); anything else — failed; never drawn twice
      const opened = e instanceof Error && /Opened/i.test(e.message);
      finish(!opened ? "failed" : held.has(url) ? "stuck" : "busy");
    }
  });
}

/**
 * Telegram reported an invoice closed after the screen stopped waiting for it (late callback or the `invoiceClosed`
 * event): the screen checks the order again. Returns the unsubscribe.
 */
export function onInvoiceClosed(cb: (status: TgInvoiceStatus) => void): () => void {
  const wa = getWebApp();
  // one close comes twice (the SDK calls the callback and sends the event) — report it once
  let lastAt = Number.NEGATIVE_INFINITY;
  const once = (status: TgInvoiceStatus) => {
    const now = Date.now();
    if (now - lastAt < 1000) return;
    lastAt = now;
    cb(status);
  };
  const onEvent = (p?: unknown) => {
    // the close of an invoice the app is still waiting for is that wait's answer, not a late close
    const ev = (p ?? {}) as { url?: unknown; status?: unknown };
    if (waiting && ev.url === waiting.url) return;
    if (typeof ev.url === "string") held.delete(ev.url);
    once(statusOf(ev.status));
  };
  lateClosed.add(once);
  try {
    wa?.onEvent("invoiceClosed", onEvent);
  } catch {
    /* an old client: late callbacks only */
  }
  return () => {
    lateClosed.delete(once);
    try {
      wa?.offEvent("invoiceClosed", onEvent);
    } catch {
      /* ignore */
    }
  };
}

/** Tests only: forget an invoice that never closed. */
export function resetInvoiceForTests(): void {
  waiting = null;
  lateClosed.clear();
  held.clear();
}
