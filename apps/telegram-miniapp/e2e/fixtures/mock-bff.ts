import type { Page, Route } from "@playwright/test";
import type {
  AgeBand,
  ConsentState,
  ExperienceConfig,
  Family,
  GuardianConsent,
  GuardianConsentGrant,
  InboxItem,
  Invite,
  InvitePreview,
  LearnerSummary,
  LearningPlan,
  NotificationSettings,
  PlanPatch,
  Profile,
  SecurityState,
  SessionResponse,
  SettingsPatch,
  Ticket,
  TodayPlan,
  UiLang,
  UserSummary,
  WhatsNew,
} from "@tilhero/contracts/bff";
import { MockBilling, type BillingCtx, type BillingScenario } from "./billing";
import { MockContent, type ContentScenario, type UzPairScenario } from "./content";
import { MockGame, type GameScenario } from "./game";
import { MockLessons, type LessonsScenario } from "./lessons";
import { MockMemory, type MemoryScenario } from "./memory";
import { kidFamily, MockSocial, type Ctx as SocialCtx, type SocialScenario } from "./social";
import * as F from "./data";

/**
 * Stateful mock of telegram-bff for Playwright (page.route on /__bff/**). Shapes follow packages/contracts/src/bff.ts,
 * rules follow docs/sprint1/INTERNAL_API.md (whats-new modes, invite reasons, plan If-Match). The state survives
 * page.reload(): a reload checks «after the next login the same plan is there» (AT-01, AT-06).
 */
export interface Scenario {
  onboarded?: boolean;
  age?: AgeBand | null;
  guardian?: GuardianConsent;
  locale?: UiLang;
  /** published release notes visible to the learner (default: welcome + both updates) */
  notes?: F.NoteSeed[];
  /** notes already seen by the account's learner */
  seen?: string[];
  inbox?: InboxItem[];
  /** invitations that can be opened by token (inv_<token>) */
  incoming?: Record<string, { invite: Omit<InvitePreview, "can_accept" | "reason">; self?: boolean; inviterName?: string }>;
  family?: Family | null;
  pin?: string | null;
  pinRequired?: boolean;
  /** a reset through the bot is pending (review T-8): the new code and when it takes effect */
  pendingReset?: { pin: string; at: string };
  /** guardian consent links (gc_<token>) */
  guardianLinks?: Record<string, { teen: string; status: "pending" | "granted" | "declined" | "expired" }>;
  /** answer this status (and code) once for "METHOD /path" */
  failOnce?: Record<string, number | [number, string]>;
  /** the BFF reports the plan changed elsewhere on the next PATCH with If-Match */
  conflictOnce?: boolean;
  /** start_param the BFF returns from initData */
  startParam?: string | null;
  tickets?: Ticket[];
  /** purposes of the accepted consent of an onboarded account (default: required + product_news, without social) */
  purposes?: string[];
  /** teens 14–17 this account decided for (GET /v1/family/guardian-consents) */
  grants?: GuardianConsentGrant[];
  /** Remote Experience Config answered instead of the seed (e.g. theme notebook_dark) */
  config?: ExperienceConfig;
  /** sprint 3: placement test, skill map, plan, practice, requests */
  content?: ContentScenario;
  /** start in a child profile 6–9 of the (adult) account, onboarded */
  child?: boolean;
  /** sprint 4: lessons, practice sessions, summary, appeals */
  lessons?: LessonsScenario;
  /** "METHOD /path": the mock handles the call, then the response is lost on the way (network drop) — once */
  dropResponseOnce?: string[];
  /** "METHOD /path" → [status, code]: the mock handles the call (the domain saved it), then answers this error — the BFF
   *  did not wait for the domain (503 UPSTREAM_UNAVAILABLE, 504 of the edge) — once */
  lateResponseOnce?: Record<string, [number, string]>;
  /** release 4.1, POST /v1/speech: ok (default) — a small MP3; down — 503 SPEECH_UNAVAILABLE; delayMs — answer later;
   *  sprint 11: notPrepared — uz-* answer 503 VOICE_NOT_PREPARED (TTS_UZ_LIVE=false, the phrase is not prepared);
   *  voiceOff — uz-* answer 503 VOICE_UNAVAILABLE (TTS_UZ_ENABLED=false while the pair says server);
   *  notPreparedTexts — only these uz texts answer 503 VOICE_NOT_PREPARED (review F11-1: one phrase, not the voice) */
  speech?: { mode?: "ok" | "down" | "notPrepared" | "voiceOff"; delayMs?: number; notPreparedTexts?: string[] };
  /** sprint 5: dictionary, «Повторение дня», reading, pronunciation */
  memory?: MemoryScenario;
  /** sprint 10: Chinese (ru-zh) is published for teens and adults; zhActive — the plan studies it already */
  zh?: boolean;
  zhActive?: boolean;
  /** sprint 11: Uzbek (ru-uz) is published for teens and adults — `true` or the voice of the pair ({voice: "server"});
   *  uzActive — the plan studies it already. Without the server voice tts answers uz-* 503 VOICE_UNAVAILABLE (К7). */
  uz?: boolean | UzPairScenario;
  uzActive?: boolean;
  /** with `child` / `withChild`: the parent has switched on the voice recording of the child profile */
  childVoice?: boolean;
  /** the account (18+) has a child profile but stays in its own (the parent's view of «Семья») */
  withChild?: boolean;
  /** sprint 6: the game. Absent — the BFF answers 503 GAME_UNAVAILABLE on /v1/game/* (the app works without the game,
   *  as before sprint 6); `{}` — the game with its defaults (fixtures/game.ts) */
  game?: GameScenario;
  /** «today» of the plan (YYYY-MM-DD) instead of the clock: a stable week for the frozen days and the screenshots */
  fixedToday?: string;
  /** past days of the schedule closed by a streak freeze (TodayPlan.week[].frozen; missed stays true) */
  frozenDays?: string[];
  /** past days with a session (done) */
  doneDays?: string[];
  /** sprint 7: friends, sanctions, referrals, leagues, duels, pair rooms (fixtures/social.ts); absent — the defaults */
  social?: SocialScenario;
  /** sprint 8: the subscription and purchases for Telegram Stars (fixtures/billing.ts); absent — the defaults */
  billing?: BillingScenario;
}

/** ~0.1 s of silent MP3 (4 frames of MPEG-1 Layer III, 32 kbit/s, 48 kHz, mono) — the body of the mock speech. */
export const SPEECH_MP3 = (() => {
  const frame = Buffer.alloc(96);
  frame.set([0xff, 0xfb, 0x14, 0xc0]);
  return Buffer.concat([frame, frame, frame, frame]);
})();

export interface Recorded {
  method: string;
  path: string;
  query: URLSearchParams;
  headers: Record<string, string>;
  body: unknown;
}

/** Support categories as support serves them (services/support domain/constants.py; sprint 8: SUBSCRIPTION_PAYMENT is
 *  available — «Вопрос по оплате» / «Вопрос по заказу»). A ticket with a category not offered here — 422. */
const SUPPORT_CATEGORIES: Array<{ code: string; label: { ru: string; uz: string }; available: boolean }> = [
  { code: "LESSON", label: { ru: "Урок", uz: "Dars" }, available: true },
  { code: "ASSESSMENT", label: { ru: "Оценка урока", uz: "Dars bahosi" }, available: true },
  { code: "SCHEDULE_REMINDERS", label: { ru: "График и напоминания", uz: "Jadval va eslatmalar" }, available: true },
  { code: "CHILD_PROFILE", label: { ru: "Детский профиль", uz: "Bola profili" }, available: true },
  { code: "ACCOUNT", label: { ru: "Аккаунт и вход", uz: "Akkaunt va kirish" }, available: true },
  { code: "SUBSCRIPTION_PAYMENT", label: { ru: "Подписка и оплата", uz: "Obuna va toʻlov" }, available: true },
  { code: "PERSONAL_DATA", label: { ru: "Персональные данные", uz: "Shaxsiy maʼlumotlar" }, available: true },
  { code: "BUG", label: { ru: "Ошибка в приложении", uz: "Ilovadagi xatolik" }, available: true },
  { code: "OTHER", label: { ru: "Другое", uz: "Boshqa" }, available: true },
];

const PUBLIC = [/^\/__e2e\//, /^\/v1\/session\/(telegram|refresh)$/, /^\/v1\/legal\/policy/, /^\/v1\/experience\/config/, /^GET \/v1\/guardian-consents\//, /^GET \/v1\/game\/assets\//];

function localYmd(tz: string, d = new Date()): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: tz, year: "numeric", month: "2-digit", day: "2-digit" }).format(d);
}
function addDays(ymd: string, n: number): string {
  const [y, m, d] = ymd.split("-").map(Number) as [number, number, number];
  const dt = new Date(Date.UTC(y, m - 1, d + n));
  return dt.toISOString().slice(0, 10);
}
function isoWd(ymd: string): number {
  const [y, m, d] = ymd.split("-").map(Number) as [number, number, number];
  const w = new Date(Date.UTC(y, m - 1, d)).getUTCDay();
  return w === 0 ? 7 : w;
}

export class MockBff {
  readonly requests: Recorded[] = [];
  readonly sc: Scenario;
  account: UserSummary;
  learners: LearnerSummary[];
  active: string;
  security: SecurityState;
  consent: ConsentState;
  settings: Record<string, NotificationSettings> = {};
  plans: Record<string, LearningPlan> = {};
  activities: Record<string, Record<string, number>> = {};
  idem = new Map<string, unknown>();
  seen: Record<string, Set<string>> = {};
  notes: F.NoteSeed[];
  inboxItems: InboxItem[];
  invites: Invite[] = [];
  family: Family | null;
  tickets: Ticket[];
  grants: GuardianConsentGrant[];
  /** the parent code of the account (PUT/DELETE /v1/profile/security/pin, reset) */
  pin: string | null;
  /** the new code of a pending reset (review T-8): it does not work until security.pin_reset_effective_at */
  pendingPin: string | null;
  readonly content: MockContent;
  readonly lessons: MockLessons;
  readonly memory: MockMemory;
  readonly game: MockGame;
  readonly social: MockSocial;
  readonly billing: MockBilling;
  private dropOnce: Set<string>;
  private lateOnce: Record<string, [number, string]>;
  private access = 0;
  private failOnce: Record<string, number | [number, string]>;
  private conflictOnce: boolean;
  private seq = 1;

  constructor(sc: Scenario = {}) {
    this.sc = sc;
    const onboarded = !!sc.onboarded;
    const age = sc.age === undefined ? (onboarded ? "18+" : null) : sc.age;
    this.account = F.account({ locale: sc.locale ?? "ru", is_new: !onboarded, age_band: age, guardian_consent: sc.guardian ?? (age === "14-17" ? "pending" : "not_required") });
    this.learners = [F.selfLearner({ age_band: age, onboarding_completed: onboarded })];
    this.active = F.ACCOUNT_ID;
    this.security = F.security(sc.pin ? { pin_enabled: true, pin_length: sc.pin.length as 4 | 6, pin_required: !!sc.pinRequired } : {});
    this.consent = F.consent(onboarded, sc.purposes ?? ["terms", "privacy", "learning", "product_news"]);
    this.pin = sc.pin ?? null;
    this.pendingPin = sc.pendingReset?.pin ?? null;
    if (sc.pendingReset) this.security.pin_reset_effective_at = sc.pendingReset.at;
    this.grants = sc.grants ? sc.grants.map((g) => ({ ...g })) : [];
    this.settings[F.ACCOUNT_ID] = F.settings(onboarded ? { categories: { reminders: true, missed: true, social: true, support: true, product: true, game: true } } : {});
    this.plans[F.ACCOUNT_ID] = onboarded ? F.onboardedPlan(F.ACCOUNT_ID) : F.plan(F.ACCOUNT_ID, { ui_lang: sc.locale ?? "ru" });
    // sprint 10: the plan already studies Chinese
    this.zh = !!sc.zh || !!sc.zhActive;
    if (sc.zhActive) this.plans[F.ACCOUNT_ID] = { ...this.plans[F.ACCOUNT_ID]!, course_pair: "ru-zh" };
    // sprint 11: Uzbek
    this.uz = sc.uz || sc.uzActive ? (typeof sc.uz === "object" ? { ...sc.uz } : {}) : null;
    if (sc.uzActive) this.plans[F.ACCOUNT_ID] = { ...this.plans[F.ACCOUNT_ID]!, course_pair: "ru-uz" };
    this.notes = sc.notes ?? [F.WELCOME, F.UPDATE_1, F.UPDATE_2];
    this.seen[F.ACCOUNT_ID] = new Set(sc.seen ?? (onboarded ? [F.WELCOME.id] : []));
    this.inboxItems = sc.inbox ?? (onboarded ? F.inbox() : []);
    this.family = sc.family ?? null;
    this.tickets = sc.tickets ?? [];
    this.failOnce = { ...(sc.failOnce ?? {}) };
    this.conflictOnce = !!sc.conflictOnce;
    this.content = new MockContent(sc.content ?? {});
    this.dropOnce = new Set(sc.dropResponseOnce ?? []);
    this.lateOnce = { ...(sc.lateResponseOnce ?? {}) };
    if (sc.child || sc.withChild) {
      const id = "7a1c2b3a-2222-4a2b-9c3d-000000000777";
      this.learners.push({ learner_id: id, kind: "child", display_name: "Мадина", age_band: "6-9", is_active: true, onboarding_completed: true, voice_consent: !!sc.childVoice });
      this.plans[id] = F.onboardedPlan(id);
      this.settings[id] = F.settings();
      this.seen[id] = new Set([F.WELCOME.id, F.UPDATE_1.id, F.UPDATE_2.id]);
      if (sc.child) this.active = id;
      else this.learners[1]!.is_active = false;
    }
    this.lessons = new MockLessons(sc.lessons ?? {}, { self: this.active });
    this.memory = new MockMemory(sc.memory ?? {}, this.lessons, { self: F.ACCOUNT_ID, kid: this.learners.find((l) => l.kind === "child")?.learner_id });
    // sprint 11 (К7): «на слух» of Uzbek only with the server voice of the pair
    this.lessons.uzVoice = this.memory.uzVoice = this.uz?.voice ?? null;
    this.game = new MockGame(sc.game ?? { mode: "down" }, (owner) => this.learners.some((l) => l.learner_id === owner && l.kind === "child"));
    this.social = new MockSocial(sc.social ?? {}, this.lessons, { owner: this.active, kid: !!sc.child });
    // sprint 8: tils bought for Stars land in the game wallet of the recipient (gamification consumer of billing)
    this.billing = new MockBilling(sc.billing ?? {}, (owner, til) => {
      if (!this.game.down) this.game.state(owner).til += til;
    });
    // sprint 7: a child profile has a family (the parent and a sibling, by member_id) unless the scenario says otherwise
    if (sc.child && sc.family === undefined) this.family = kidFamily(this.active, F.ACCOUNT_ID);
    this.syncVoice();
  }

  /** LearnerSummary.voice_consent of the account: its own consent with voice_recording (a teen — after the parent). */
  private syncVoice(): void {
    const self = this.learners.find((l) => l.kind === "self");
    if (!self) return;
    const teenOk = this.account.age_band !== "14-17" || this.account.guardian_consent === "granted";
    self.voice_consent = teenOk && this.consent.purposes.includes("voice_recording");
  }

  async install(page: Page): Promise<void> {
    await page.route("**/__bff/**", (route) => this.handle(route));
    await page.route("https://telegram.org/**", (route) => route.fulfill({ status: 200, contentType: "application/javascript", body: "" }));
    await page.route("https://fonts.googleapis.com/**", (route) => route.fulfill({ status: 200, contentType: "text/css", body: "" }));
    await page.route("https://fonts.gstatic.com/**", (route) => route.fulfill({ status: 404, body: "" }));
    // «Поделиться» outside Telegram opens t.me/share/url in a new window
    await page.context().route("https://t.me/**", (route) => route.fulfill({ status: 200, contentType: "text/html", body: "<title>t.me</title>" }));
  }

  /* ---------- helpers ---------- */
  learner(): LearnerSummary {
    return this.learners.find((l) => l.learner_id === this.active)!;
  }
  plan(): LearningPlan {
    return this.plans[this.active]!;
  }
  /** sprint 10: Chinese is published (Scenario.zh); PUT /v1/languages/active calls */
  zh = false;
  /** sprint 10 (F10-3): GET /v1/languages answers 503 while true (a test switches it) */
  languagesDown = false;
  languageSwitches = 0;
  /** sprint 11: Uzbek is published (Scenario.uz) — with the voice of the pair; null — not published */
  uz: UzPairScenario | null = null;
  /** A pair the active learner can study: ru-en always; ru-zh, ru-uz — published, not for a child (audiences teens, adults). */
  pairOpen(pair: string): boolean {
    if (pair === "ru-en") return true;
    const open = pair === "ru-zh" ? this.zh : pair === "ru-uz" ? !!this.uz : false;
    return open && this.learner().kind !== "child" && (this.account.age_band === "14-17" || this.account.age_band === "18+");
  }
  calls(method: string, path: string | RegExp): Recorded[] {
    return this.requests.filter((r) => r.method === method && (typeof path === "string" ? r.path === path : path.test(r.path)));
  }
  last(method: string, path: string | RegExp): Recorded | undefined {
    const c = this.calls(method, path);
    return c[c.length - 1];
  }
  private cancelPendingReset(): void {
    this.pendingPin = null;
    this.security = { ...this.security, pin_reset_effective_at: null };
  }

  private session(): SessionResponse {
    this.access += 1;
    const l = this.learner();
    const p = this.plan();
    return {
      access_token: `acc-${this.access}`,
      expires_in: 900,
      refresh_token: `ref-${this.access}`,
      account: { ...this.account },
      learner: { ...l, onboarding_completed: !!p.onboarding_completed_at },
      learners: this.learners.map((x) => ({ ...x, is_active: x.learner_id === this.active, onboarding_completed: !!this.plans[x.learner_id]?.onboarding_completed_at })),
      security: { ...this.security },
      consent: { ...this.consent },
      onboarding_completed: !!p.onboarding_completed_at,
      start_param: this.sc.startParam ?? null,
    };
  }
  private profile(): Profile {
    const s = this.session();
    return { account: s.account, learner: s.learner, learners: s.learners, security: s.security, consent: s.consent, notifications: this.settings[this.active] ?? F.settings() };
  }
  private today(): TodayPlan {
    const p = this.plan();
    const s = p.schedule;
    const today = this.sc.fixedToday ?? localYmd(s.timezone);
    const acts = this.activities[this.active] ?? {};
    const doneDays = new Set(this.sc.doneDays ?? []);
    const frozenDays = new Set(this.sc.frozenDays ?? []);
    const wd = isoWd(today);
    const monday = addDays(today, 1 - wd);
    const week = Array.from({ length: 7 }, (_, i) => {
      const d = addDays(monday, i);
      const scheduled = s.days.includes(i + 1);
      const done = (acts[d] ?? 0) > 0 || doneDays.has(d);
      const missed = scheduled && !done && d < today;
      return { local_date: d, scheduled, done, missed, frozen: missed && frozenDays.has(d) };
    });
    let next: { local_date: string; time: string } | null = null;
    for (let i = (acts[today] ?? 0) > 0 ? 1 : 0; i < 8; i++) {
      const d = addDays(today, i);
      if (s.days.includes(isoWd(d))) {
        next = { local_date: d, time: s.preferred_time };
        break;
      }
    }
    return {
      local_date: today,
      is_scheduled_today: s.days.includes(wd),
      slot_time: s.days.includes(wd) ? s.preferred_time : null,
      duration_min: s.duration_min,
      minutes_today: acts[today] ?? 0,
      done_today: (acts[today] ?? 0) > 0,
      next_slot: next,
      streak_days: 3 + ((acts[today] ?? 0) > 0 ? 1 : 0),
      week,
    };
  }
  /** the age segment of the active learner (as telegram-bff): a child profile — kids, 14–17 — teens, the rest — adults */
  private ageSegment(): "kids" | "teens" | "adults" {
    const l = this.learner();
    return l.kind === "child" ? "kids" : l.age_band === "14-17" ? "teens" : "adults";
  }
  /** the language of the notes — the locale of the account, as telegram-bff (review T-6), not ui_lang of the plan */
  private noteLang(): UiLang {
    return this.account.locale === "uz" ? "uz" : "ru";
  }
  private visibleNotes(): F.NoteSeed[] {
    const seg = this.ageSegment();
    return this.notes.filter((n) => !n.age || n.age.includes(seg));
  }
  private whatsNew(): WhatsNew {
    const p = this.plan();
    if (!p.onboarding_completed_at) return { mode: "none", notes: [] };
    const lang = this.noteLang();
    const seen = (this.seen[this.active] ??= new Set());
    const published = [...this.visibleNotes()].sort((a, b) => (a.published_at < b.published_at ? 1 : -1));
    const news = published.filter((n) => n.audience === "new");
    const sawNew = news.some((n) => seen.has(n.id));
    if (!sawNew && news.length) {
      const lastAll = published.find((n) => n.audience === "all");
      const notes = [...news, ...(lastAll ? [lastAll] : [])].filter((n) => !seen.has(n.id)).slice(0, 5);
      return { mode: "welcome", notes: notes.map((n) => F.toNote(n, lang)) };
    }
    const notes = published.filter((n) => n.audience !== "new" && !seen.has(n.id) && n.published_at > (p.onboarding_completed_at ?? "")).slice(0, 5);
    return notes.length ? { mode: "updates", notes: notes.map((n) => F.toNote(n, lang)) } : { mode: "none", notes: [] };
  }
  private err(route: Route, status: number, code: string, details: Record<string, unknown> = {}) {
    return route.fulfill({ status, contentType: "application/json", body: JSON.stringify({ code, message: code, trace_id: "e2e", details }) });
  }
  private ok(route: Route, body: unknown, status = 200) {
    if (status === 204 || body === undefined) return route.fulfill({ status: 204, body: "" });
    return route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
  }

  /* ---------- router ---------- */
  async handle(route: Route): Promise<void> {
    const req = route.request();
    const url = new URL(req.url());
    const path = url.pathname.replace(/^\/__bff/, "");
    const method = req.method();
    let body: unknown = null;
    try {
      body = req.postDataJSON();
    } catch {
      body = req.postData();
    }
    const headers = req.headers();
    this.requests.push({ method, path, query: url.searchParams, headers, body });
    const key = `${method} ${path}`;
    if (this.failOnce[key]) {
      const f = this.failOnce[key]!;
      delete this.failOnce[key];
      const [status, code] = Array.isArray(f) ? f : [f, f >= 500 ? "UPSTREAM_UNAVAILABLE" : "VALIDATION_ERROR"];
      return this.err(route, status, code);
    }
    const open = PUBLIC.some((r) => r.test(path) || r.test(key));
    if (!open && !(headers.authorization ?? "").startsWith("Bearer acc-")) return this.err(route, 401, "UNAUTHORIZED");
    const b = (body ?? {}) as Record<string, unknown>;

    // ---- the fake Telegram paid / closed an invoice (fixtures/telegram.ts openInvoice) ----
    if (key === "POST /__e2e/invoice") {
      this.billing.invoice(String(b.link ?? ""), String(b.status ?? ""));
      return route.fulfill({ status: 204, body: "" });
    }

    // ---- session ----
    if (key === "POST /v1/session/telegram" || key === "POST /v1/session/refresh") return this.ok(route, this.session());
    if (key === "POST /v1/session/pin/verify") {
      if (b.pin !== this.pin) return this.err(route, 401, "PIN_INVALID", { remaining: 4 });
      this.security.pin_required = false;
      this.cancelPendingReset(); // the old code cancels a pending reset
      return this.ok(route, this.session());
    }
    if (key === "POST /v1/session/learner") {
      const target = this.learners.find((l) => l.learner_id === b.learner_id);
      if (!target) return this.err(route, 404, "LEARNER_NOT_FOUND");
      if (this.learner().kind === "child" && this.security.pin_enabled) {
        if (b.pin !== this.pin) return this.err(route, 401, "PIN_INVALID", { remaining: 4 });
        this.cancelPendingReset();
      }
      this.active = target.learner_id;
      return this.ok(route, this.session());
    }
    if (key === "GET /v1/experience/config") return this.ok(route, this.sc.config ?? F.CONFIG);

    // ---- profile, age, children ----
    if (key === "GET /v1/profile") return this.ok(route, this.profile());
    if (key === "PATCH /v1/profile/settings") {
      const patch = b as SettingsPatch;
      if (patch.locale) this.account.locale = patch.locale;
      if (patch.notifications) {
        const cur = this.settings[this.active] ?? F.settings();
        const n = patch.notifications;
        if (n.quiet_hours && n.quiet_hours.start === n.quiet_hours.end) return this.err(route, 422, "QUIET_HOURS_INVALID");
        this.settings[this.active] = {
          ...cur,
          ...(n.enabled !== undefined ? { enabled: n.enabled } : {}),
          ...(n.quiet_hours !== undefined ? { quiet_hours: n.quiet_hours } : {}),
          ...(n.timezone ? { timezone: n.timezone } : {}),
          categories: { ...cur.categories, ...(n.categories ?? {}), support: true },
        };
      }
      return this.ok(route, this.profile());
    }
    if (key === "PUT /v1/profile/age") {
      if (this.account.age_band) return this.err(route, 409, "AGE_ALREADY_SET");
      this.account.age_band = b.age_band as AgeBand;
      this.account.guardian_consent = b.age_band === "14-17" ? "pending" : "not_required";
      this.learners[0]!.age_band = b.age_band as AgeBand;
      return this.ok(route, this.profile());
    }
    if (key === "POST /v1/learners") {
      if (this.account.age_band !== "18+") return this.err(route, 403, "ADULT_REQUIRED");
      const k = `learners:${headers["idempotency-key"]}`;
      if (this.idem.has(k)) return this.ok(route, this.idem.get(k), 201);
      const id = `7a1c2b3a-2222-4a2b-9c3d-${String(this.seq++).padStart(12, "0")}`;
      const l: LearnerSummary = { learner_id: id, kind: "child", display_name: String(b.display_name), age_band: b.age_band as AgeBand, is_active: false, onboarding_completed: false, voice_consent: false };
      this.learners.push(l);
      this.plans[id] = F.plan(id);
      this.settings[id] = F.settings();
      this.seen[id] = new Set();
      this.idem.set(k, l);
      return this.ok(route, l, 201);
    }
    if (key === "GET /v1/learners") return this.ok(route, { items: this.session().learners });
    if (key === "POST /v1/profile/guardian-consent") {
      if (this.account.age_band !== "14-17" || this.account.guardian_consent === "granted") return this.err(route, 409, "GUARDIAN_CONSENT_NOT_REQUIRED");
      return this.ok(route, { link: "https://t.me/TilHeroBot/app?startapp=gc_TeenToken0123456789abcdefghijklmnopqrstu", expires_at: "2026-11-25T08:00:00Z" });
    }
    let m = /^\/v1\/guardian-consents\/([A-Za-z0-9_-]+)(?:\/(accept|decline))?$/.exec(path);
    if (m) {
      const link = this.sc.guardianLinks?.[m[1]!];
      if (!link) return this.err(route, 404, "GUARDIAN_CONSENT_NOT_FOUND");
      if (m[2]) {
        if (this.account.age_band !== "18+") return this.err(route, 403, "ADULT_REQUIRED");
        // §11: the decision is the teen's consent on the guardian basis — the parent's own consent first
        if (!this.consent.accepted) return this.err(route, 403, "CONSENT_REQUIRED", { purpose: "terms" });
        link.status = m[2] === "accept" ? "granted" : "declined";
      }
      return this.ok(route, { teen_display_name: link.teen, status: link.status, expires_at: "2026-11-25T08:00:00Z" });
    }

    // ---- teens the parent decided for (§11) ----
    if (key === "GET /v1/family/guardian-consents") {
      if (this.learner().kind === "child") return this.err(route, 403, "ADULT_REQUIRED");
      return this.ok(route, { items: this.grants });
    }
    m = /^\/v1\/family\/guardian-consents\/([0-9a-f-]{36})\/revoke$/.exec(path);
    if (m && method === "POST") {
      const g = this.grants.find((x) => x.teen_user_id === m![1] && x.status === "granted");
      if (!g) return this.err(route, 404, "GUARDIAN_CONSENT_NOT_FOUND");
      g.status = "declined";
      g.decided_at = new Date().toISOString();
      return this.ok(route, g);
    }

    // ---- parent code ----
    if (path.startsWith("/v1/profile/security/pin") && this.learner().kind === "child") return this.err(route, 403, "ADULT_REQUIRED");
    if (key === "PUT /v1/profile/security/pin") {
      if (this.pin && b.current_pin !== this.pin) return this.err(route, 401, "PIN_INVALID", { remaining: 4 });
      this.pin = String(b.pin);
      this.security = { ...this.security, pin_enabled: true, pin_length: this.pin.length as 4 | 6, pin_required: false };
      return this.ok(route, this.security);
    }
    if (key === "DELETE /v1/profile/security/pin") {
      if (b.current_pin !== this.pin) return this.err(route, 401, "PIN_INVALID", { remaining: 4 });
      this.pin = null;
      this.security = { ...this.security, pin_enabled: false, pin_length: null, biometric_enabled: false };
      return this.ok(route, this.security);
    }
    if (key === "POST /v1/profile/security/pin/reset-request") return this.ok(route, { expires_in: 600 });
    if (key === "POST /v1/profile/security/pin/reset-confirm") {
      if (b.code !== "246810") return this.err(route, 401, "RESET_CODE_INVALID", { remaining: 4 });
      // review T-8: the new code waits 24 h; the session and the old code do not change
      this.pendingPin = String(b.new_pin);
      this.security = { ...this.security, pin_reset_effective_at: new Date(Date.now() + 24 * 3600_000).toISOString() };
      return this.ok(route, this.security);
    }
    if (key === "POST /v1/profile/security/pin/reset-cancel") {
      if (this.pendingPin) {
        if (b.current_pin !== this.pin) return this.err(route, 401, "PIN_INVALID", { remaining: 4 });
        this.cancelPendingReset();
      }
      return this.ok(route, { ...this.security });
    }

    // ---- consents ----
    if (key === "GET /v1/legal/policy") return this.ok(route, F.policy((url.searchParams.get("lang") as UiLang) ?? "ru"));
    if (key === "POST /v1/profile/consent") {
      const purposes = (b.purposes as string[]) ?? [];
      const missing = ["terms", "privacy", "learning"].filter((p) => !purposes.includes(p));
      if (missing.length) return this.err(route, 422, "CONSENT_REQUIRED_PURPOSES", { missing });
      if (this.account.age_band === "14-17" && this.account.guardian_consent !== "granted" && purposes.some((p) => !["terms", "privacy", "learning"].includes(p)))
        return this.err(route, 403, "GUARDIAN_CONSENT_REQUIRED");
      this.consent = { ...F.consent(true, purposes), accepted_at: new Date().toISOString() };
      this.syncVoice();
      return this.ok(route, this.consent);
    }

    // ---- plan ----
    if (key === "GET /v1/plan") return this.ok(route, this.plan());
    // ---- sprint 10: the switch of the studied language ----
    if (key === "PUT /v1/languages/active") {
      this.languageSwitches += 1;
      const pair = String(b.pair_id ?? "");
      if (!/^[a-z]{2,3}-[a-z]{2,3}$/.test(pair)) return this.err(route, 422, "VALIDATION_ERROR", { in: "body", field: "pair_id" });
      if (!this.pairOpen(pair)) return this.err(route, 409, "PAIR_NOT_AVAILABLE", { pair_id: pair });
      const p = this.plan();
      if (pair !== p.course_pair) {
        const open = this.lessons.openRun(this.active);
        const target = (x: string) => x.split("-")[1];
        if (open && (open.lang ?? "en") !== target(pair)) {
          return this.err(route, 409, "SESSION_ACTIVE", { session_id: open.session_id, source: "lesson", kind: open.kind, title: open.title, pair_id: p.course_pair });
        }
        this.plans[this.active] = { ...p, course_pair: pair, version: p.version + 1, updated_at: new Date().toISOString() };
      }
      return this.ok(route, { active_pair_id: pair, plan: this.plan() });
    }
    if (key === "PATCH /v1/plan") {
      const p = this.plan();
      const ifMatch = headers["if-match"];
      if (ifMatch && this.conflictOnce) {
        this.conflictOnce = false;
        this.plans[this.active] = { ...p, schedule: { ...p.schedule, preferred_time: "07:30" }, version: p.version + 1 };
        return this.err(route, 409, "PLAN_VERSION_CONFLICT", { current_version: p.version + 1 });
      }
      if (ifMatch && Number(ifMatch) !== p.version) return this.err(route, 409, "PLAN_VERSION_CONFLICT", { current_version: p.version });
      const patch = b as PlanPatch;
      if (patch.schedule?.days && (!patch.schedule.days.length || patch.schedule.days.some((d) => d < 1 || d > 7))) return this.err(route, 422, "PLAN_INVALID", { field: "days", reason: "invalid" });
      if (patch.schedule?.duration_min && ![10, 15, 20, 30].includes(patch.schedule.duration_min)) return this.err(route, 422, "PLAN_INVALID", { field: "duration_min", reason: "invalid" });
      // sprint 10: the active pair (onboarding «Какой язык учим?»): open for the audience — else 409 PAIR_NOT_AVAILABLE
      if (patch.course_pair !== undefined && !this.pairOpen(patch.course_pair)) return this.err(route, 409, "PAIR_NOT_AVAILABLE", { pair_id: patch.course_pair });
      if (patch.topics && patch.topics.length > 5) return this.err(route, 422, "PLAN_INVALID", { field: "topics", reason: "too_many" });
      if (patch.topics && patch.topics.some((t) => !F.TOPICS.some((x) => x.code === t))) return this.err(route, 422, "PLAN_INVALID", { field: "topics", reason: "unknown_topic" });
      this.plans[this.active] = {
        ...p,
        ...(patch.goal ? { goal: patch.goal } : {}),
        ...(patch.level_self ? { level_self: patch.level_self } : {}),
        ...(patch.topics ? { topics: [...patch.topics] } : {}),
        ...(patch.ui_lang ? { ui_lang: patch.ui_lang } : {}),
        ...(patch.explain_lang ? { explain_lang: patch.explain_lang } : {}),
        ...(patch.course_pair ? { course_pair: patch.course_pair } : {}),
        schedule: { ...p.schedule, ...(patch.schedule ?? {}) },
        version: p.version + 1,
        updated_at: new Date().toISOString(),
      };
      return this.ok(route, this.plan());
    }
    if (key === "POST /v1/plan/onboarding/complete") {
      const p = this.plan();
      const missing = [...(p.goal ? [] : ["goal"]), ...(p.level_self ? [] : ["level_self"])];
      if (missing.length) return this.err(route, 409, "PLAN_INCOMPLETE", { missing });
      if (!p.onboarding_completed_at) this.plans[this.active] = { ...p, onboarding_completed_at: new Date().toISOString(), version: p.version + 1 };
      this.learner().onboarding_completed = true;
      return this.ok(route, this.plan());
    }
    if (key === "GET /v1/plan/today") return this.ok(route, this.today());
    if (key === "POST /v1/plan/activity") {
      const k = `act:${headers["idempotency-key"]}`;
      if (!headers["idempotency-key"]) return this.err(route, 422, "IDEMPOTENCY_KEY_REQUIRED");
      if (!this.idem.has(k)) {
        const day = localYmd(this.plan().schedule.timezone);
        const acts = (this.activities[this.active] ??= {});
        acts[day] = (acts[day] ?? 0) + Number(b.minutes);
        this.idem.set(k, true);
      }
      return this.ok(route, this.today());
    }
    if (key === "GET /v1/directory/goals") return this.ok(route, { items: F.GOALS });
    if (key === "GET /v1/directory/topics") return this.ok(route, { items: F.TOPICS });

    // ---- notification center ----
    if (key === "GET /v1/notifications") return this.ok(route, { items: this.inboxItems, next_cursor: null });
    if (key === "GET /v1/notifications/unread-count") return this.ok(route, { unread: this.inboxItems.filter((i) => !i.read_at).length });
    if (key === "POST /v1/notifications/read") {
      const now = new Date().toISOString();
      const ids = (b.ids as string[] | undefined) ?? [];
      this.inboxItems = this.inboxItems.map((i) => (b.all || ids.includes(i.notification_id) ? { ...i, read_at: i.read_at ?? now } : i));
      return this.ok(route, { unread: this.inboxItems.filter((i) => !i.read_at).length });
    }

    // ---- invites & family ----
    if (key === "POST /v1/invites") {
      const k = `inv:${headers["idempotency-key"]}`;
      if (this.idem.has(k)) return this.ok(route, this.idem.get(k), 201);
      if (!this.consent.purposes.includes("social")) return this.err(route, 403, "CONSENT_REQUIRED", { purpose: "social" });
      if (b.kind === "family" && this.account.age_band !== "18+") return this.err(route, 403, "ADULT_REQUIRED");
      const id = `33333333-aaaa-4bbb-8ccc-${String(this.seq++).padStart(12, "0")}`;
      const inv: Invite = {
        invite_id: id,
        kind: b.kind as Invite["kind"],
        link: `https://t.me/TilHeroBot/app?startapp=inv_Tok${String(this.seq).padStart(29, "0")}`,
        status: "active",
        expires_at: b.kind === "friend" ? "2026-12-18T08:00:00Z" : b.kind === "referral" ? null : "2026-11-25T08:00:00Z",
        created_at: new Date().toISOString(),
        accepted_count: 0,
      };
      this.invites.unshift(inv);
      this.idem.set(k, inv);
      return this.ok(route, inv, 201);
    }
    if (key === "GET /v1/invites") return this.ok(route, { items: this.invites, next_cursor: null });
    m = /^\/v1\/invites\/([0-9a-f-]{36})$/.exec(path);
    if (m && method === "DELETE") {
      const inv = this.invites.find((i) => i.invite_id === m![1]);
      if (!inv) return this.err(route, 404, "INVITE_NOT_FOUND");
      inv.status = "revoked";
      return this.ok(route, inv);
    }
    if (key === "POST /v1/invites/open" || /^GET \/v1\/invites\/[0-9a-f-]{36}\/preview$/.test(key)) {
      // §11: open and preview — after the policy is accepted
      if (!this.consent.accepted) return this.err(route, 403, "CONSENT_REQUIRED", { purpose: "terms" });
      const entry = key.startsWith("POST")
        ? this.sc.incoming?.[String(b.token)]
        : Object.values(this.sc.incoming ?? {}).find((e) => key.includes(e.invite.invite_id));
      if (!entry) return this.err(route, 404, "INVITE_NOT_FOUND");
      return this.ok(route, this.preview(entry));
    }
    m = /^\/v1\/invites\/([0-9a-f-]{36})\/(accept|decline)$/.exec(path);
    if (m) {
      const entry = Object.values(this.sc.incoming ?? {}).find((e) => e.invite.invite_id === m![1]);
      if (!entry) return this.err(route, 404, "INVITE_NOT_FOUND");
      if (m[2] === "decline") return this.ok(route, { ...this.preview(entry), status: entry.invite.status });
      if (entry.self) return this.err(route, 409, "INVITE_SELF");
      // §11: accepting needs the optional purpose «social»
      if (!this.consent.purposes.includes("social")) return this.err(route, 403, "CONSENT_REQUIRED", { purpose: "social" });
      if (entry.invite.status === "accepted") return this.err(route, 409, "INVITE_ALREADY_USED");
      entry.invite.status = "accepted";
      if (entry.invite.kind === "family") {
        this.family = {
          family_id: "44444444-aaaa-4bbb-8ccc-000000000001",
          members: [
            { user_id: "55555555-aaaa-4bbb-8ccc-000000000001", member_id: "mb_inviter00000000000000", display_name: entry.invite.inviter_display_name, role: "owner", is_me: false },
            { user_id: F.ACCOUNT_ID, member_id: "mb_me0000000000000000000", display_name: this.account.display_name, role: "adult", is_me: true },
          ],
        };
      }
      return this.ok(route, { invite_id: entry.invite.invite_id, kind: entry.invite.kind, family: entry.invite.kind === "family" ? this.family : null });
    }
    if (key === "GET /v1/family") return this.family ? this.ok(route, this.family) : route.fulfill({ status: 204, body: "" });

    // ---- whats-new & news ----
    if (key === "GET /v1/whats-new") return this.ok(route, this.whatsNew());
    if (key === "POST /v1/whats-new/seen") {
      const set = (this.seen[this.active] ??= new Set());
      for (const id of (b.release_note_ids as string[]) ?? []) set.add(id);
      return route.fulfill({ status: 204, body: "" });
    }
    if (key === "GET /v1/news") {
      const lang = this.noteLang();
      return this.ok(route, { items: [...this.visibleNotes()].sort((a, z) => (a.published_at < z.published_at ? 1 : -1)).map((n) => F.toNote(n, lang)), next_cursor: null });
    }

    // ---- support ----
    if (key === "GET /v1/support/categories") {
      return this.ok(route, { items: SUPPORT_CATEGORIES });
    }
    if (key === "GET /v1/support/tickets") return this.ok(route, { items: this.tickets, next_cursor: null });
    if (key === "POST /v1/support/tickets") {
      const k = `tck:${headers["idempotency-key"]}`;
      if (this.idem.has(k)) return this.ok(route, this.idem.get(k), 201);
      // as support: a category that is not offered (unknown or available: false) — 422 SUPPORT_CATEGORY_INVALID
      if (!SUPPORT_CATEGORIES.some((c) => c.code === b.category && c.available)) return this.err(route, 422, "SUPPORT_CATEGORY_INVALID");
      const now = new Date().toISOString();
      const n = 3083 + this.tickets.length;
      const t: Ticket = {
        ticket_id: `66666666-aaaa-4bbb-8ccc-${String(n).padStart(12, "0")}`,
        number: `TCK-${n}`,
        category: b.category as Ticket["category"],
        subject: String(b.subject),
        status: "NEW",
        created_at: now,
        updated_at: now,
        last_message_at: now,
        unread_operator_replies: 0,
        context: null,
        sla_first_response_at: null,
        messages: [{ message_id: "m1", sender_type: "user", author_name: null, text: String(b.message), created_at: now }],
        status_history: [{ status: "NEW", at: now }],
      };
      this.tickets.unshift(t);
      this.idem.set(k, t);
      return this.ok(route, t, 201);
    }
    m = /^\/v1\/support\/tickets\/([0-9a-f-]{36})(?:\/(messages|close))?$/.exec(path);
    if (m) {
      const t = this.tickets.find((x) => x.ticket_id === m![1]);
      if (!t) return this.err(route, 404, "SUPPORT_TICKET_NOT_FOUND");
      if (m[2] === "messages") t.messages.push({ message_id: `m${t.messages.length + 1}`, sender_type: "user", author_name: null, text: String(b.text), created_at: new Date().toISOString() });
      if (m[2] === "close") t.status = "CLOSED";
      return this.ok(route, t);
    }

    // ---- release 4.1: server speech ----
    if (key === "POST /v1/speech") {
      const sp = this.sc.speech ?? {};
      if (sp.delayMs) await new Promise((r) => setTimeout(r, sp.delayMs));
      if (sp.mode === "down") return this.err(route, 503, "SPEECH_UNAVAILABLE", { service: "tts" });
      // sprint 10 (tts): zh-CN / zh-CN-m — characters only (Latin, pinyin or Cyrillic → 422 TEXT_INVALID)
      const zhVoice = b.variant === "zh-CN" || b.variant === "zh-CN-m";
      // sprint 11: uz-UZ / uz-UZ-m — Latin (no Cyrillic, no characters); the voice off (no server voice of the pair) —
      // 503 VOICE_UNAVAILABLE {variant}, not prepared — 503 VOICE_NOT_PREPARED: the Mini App falls back to the device
      const uzVoice = b.variant === "uz-UZ" || b.variant === "uz-UZ-m";
      const textOk =
        typeof b.text === "string" &&
        (zhVoice ? /[\u3400-\u9fff]/.test(b.text) && !/[A-Za-z\u00c0-\u024f\u0400-\u04ff]/.test(b.text) : uzVoice ? /[A-Za-z]/.test(b.text) && !/[\u0400-\u052f\u3400-\u9fff]/.test(b.text) : /[A-Za-z]/.test(b.text));
      if (!textOk || (b.variant !== "en-GB" && b.variant !== "en-US" && !zhVoice && !uzVoice)) return this.err(route, 422, "TEXT_INVALID", { field: "text" });
      if (uzVoice && (this.uz?.voice !== "server" || sp.mode === "voiceOff")) return this.err(route, 503, "VOICE_UNAVAILABLE", { variant: b.variant });
      if (uzVoice && (sp.mode === "notPrepared" || sp.notPreparedTexts?.includes(String(b.text)))) return this.err(route, 503, "VOICE_NOT_PREPARED", { variant: b.variant });
      return route.fulfill({ status: 200, contentType: "audio/mpeg", body: SPEECH_MP3, headers: { "cache-control": "private, max-age=86400" } });
    }

    // ---- sprint 8: the subscription and purchases for Telegram Stars; the paywall of the pair lesson ----
    const bctx = this.billingCtx();
    if (key === "POST /v1/pair-rooms" && this.billing.sc.pairInvite) {
      const r = this.billing.sc.pairInvite;
      if (r === "billing_down") return this.err(route, 503, "BILLING_UNAVAILABLE", { service: "billing" });
      return this.err(route, 403, "SUBSCRIPTION_REQUIRED", { feature: "pair_lessons", reason: r });
    }
    const s8 = this.billing.handle(method, path, b, headers, bctx);
    if (s8) {
      if (s8.code) return this.err(route, s8.status, s8.code, s8.details ?? {});
      return this.ok(route, s8.body, s8.status);
    }

    // ---- sprint 7: social, leagues and duels, pair rooms (the game down → /v1/game/* answers GAME_UNAVAILABLE below) ----
    if (!(this.game.down && path.startsWith("/v1/game/"))) {
      const ctx = this.socialCtx();
      if (key === "PATCH /v1/game/settings" && typeof b.league_opt_in === "boolean") {
        const p7 = this.social.optInProblem(ctx, b.league_opt_in);
        if (p7) return this.err(route, p7.status, p7.code!, p7.details ?? {});
      }
      const s7 = this.social.handle(method, path, url.searchParams, b, headers, ctx);
      if (s7) {
        const r7 = await s7;
        // the turn is taken, then its answer is lost on the way (once, the test's command)
        if (!r7.code && this.social.takeTurnDrop(key)) return route.abort("failed");
        if (r7.code) return this.err(route, r7.status, r7.code, r7.details ?? {});
        return this.ok(route, r7.body, r7.status);
      }
    }

    // ---- sprint 6: the game ----
    if (method === "GET" && path.startsWith("/v1/game/assets/")) {
      const a = this.game.asset(path);
      if (!a) return this.err(route, 404, "NOT_FOUND");
      return route.fulfill({ status: 200, contentType: "image/webp", body: a.body, headers: { etag: `"${a.sha}"`, "cache-control": "public, max-age=31536000, immutable" } });
    }
    const s6 = this.game.handle(method, path, url.searchParams, b, headers, this.active);
    if (s6) {
      // sprint 8: «Купить тилы» за Stars — as telegram-bff: by the catalogue of billing (a child — false)
      const pa = this.billing.purchaseAvailable(bctx);
      if (s6.body && typeof s6.body === "object" && "purchase_available" in (s6.body as object)) (s6.body as { purchase_available: boolean }).purchase_available = pa;
      if (s6.code === "INSUFFICIENT_TILS" && s6.details) s6.details = { ...s6.details, purchase_available: pa };
      if (key === "POST /v1/game/shop/purchases" && s6.status === 200 && this.game.takeDrop()) return route.abort("failed");
      if (s6.code) return this.err(route, s6.status, s6.code, s6.details ?? {});
      return this.ok(route, s6.body, s6.status);
    }

    // ---- sprint 5 ----
    const lang = (headers["accept-language"] ?? "ru").startsWith("uz") ? "uz" : "ru";
    const s5 = this.memory.handle(method, path, url.searchParams, b, headers, {
      owner: this.active,
      pair: this.plan().course_pair,
      kid: this.learner().kind === "child",
      lang,
      account: { age_band: this.account.age_band, guardian_consent: this.account.guardian_consent },
      purposes: this.consent.purposes,
      childVoice: (id) => this.learners.find((l) => l.learner_id === id && l.kind === "child")?.voice_consent ?? null,
      setChildVoice: (id, granted) => {
        const l = this.learners.find((x) => x.learner_id === id && x.kind === "child");
        if (!l) return null;
        l.voice_consent = granted;
        return { ...l, is_active: l.learner_id === this.active };
      },
      raw: method === "POST" && path === "/v1/memory/pronunciation" ? req.postDataBuffer() : null,
    });
    if (s5) {
      // "POST /v1/memory/review-sessions/*/tasks/*": the answer is handled, then the response is lost (once)
      const p5 = key.replace(/[0-9a-z]{8}-[0-9a-z]{4}-[0-9a-z]{4}-[0-9a-z]{4}-[0-9a-z]{12}/g, "*");
      if (this.dropOnce.has(key) || this.dropOnce.has(p5)) {
        this.dropOnce.delete(key);
        this.dropOnce.delete(p5);
        return route.abort("failed");
      }
      if (s5.code) return this.err(route, s5.status, s5.code, s5.details ?? {});
      return this.ok(route, s5.body, s5.status);
    }

    // ---- sprint 4 ----
    const s4 = this.lessons.handle(method, path, url.searchParams, b, headers, { owner: this.active, kids: this.learner().kind === "child", pair: this.plan().course_pair });
    if (s4) {
      // dynamic keys: "POST /v1/sessions/*/steps/*" drops the first answer to any step after handling it
      const pattern = key.replace(/[0-9a-f-]{36}/g, "*").replace(/\/s\d+(?=$|\/)/, "/*");
      if (this.dropOnce.has(key) || this.dropOnce.has(pattern)) {
        this.dropOnce.delete(key);
        this.dropOnce.delete(pattern);
        return route.abort("failed");
      }
      const late = this.lateOnce[key] ?? this.lateOnce[pattern];
      if (late) {
        delete this.lateOnce[key];
        delete this.lateOnce[pattern];
        return this.err(route, late[0], late[1], late[1] === "UPSTREAM_UNAVAILABLE" ? { service: "lessons" } : {});
      }
      if (s4.code) return this.err(route, s4.status, s4.code, s4.details ?? {});
      return this.ok(route, s4.body, s4.status);
    }

    // ---- sprint 3 ----
    const s3 = this.content.handle(method, path, url.searchParams, b, headers, { kid: this.learner().kind === "child", goal: this.plan().goal, idem: this.idem, completed: this.lessons.completed(this.active), zh: this.zh && this.pairOpen("ru-zh"), uz: this.uz && this.pairOpen("ru-uz") ? this.uz : undefined, pair: this.plan().course_pair, choiceAfterAge: (this.zh || !!this.uz) && !this.account.age_band && this.learner().kind !== "child", languagesDown: this.languagesDown }, (status, out, code, details, raw) => {
      if (raw) return route.fulfill({ status, contentType: raw.contentType, body: raw.body, headers: { etag: '"e2e-audio"', "cache-control": "private, max-age=3600" } });
      if (code) return this.err(route, status, code, details ?? {});
      return this.ok(route, out, status);
    });
    if (s3) return s3;

    // ---- deletion ----
    if (key === "POST /v1/profile/delete-request") {
      return this.ok(route, { request_id: "77777777-aaaa-4bbb-8ccc-000000000001", status: "REQUESTED", domains: ["identity-consent", "learning-plan", "social", "notifications", "support", "experience-config"], learners: this.learners.length }, 202);
    }
    return this.err(route, 404, "NOT_FOUND");
  }

  /** What the billing mock needs: a child profile, the right to pay (18+, or 14–17 with the parent's consent), children. */
  private billingCtx(): BillingCtx {
    const teen = this.account.age_band === "14-17";
    const consent = !teen || this.account.guardian_consent === "granted";
    return {
      kid: this.learner().kind === "child",
      canPay: (this.account.age_band === "18+" || teen) && consent && !this.billing.sc.consentRequired,
      consentRequired: (teen && !consent) || !!this.billing.sc.consentRequired,
      account: F.ACCOUNT_ID,
      children: this.learners.filter((l) => l.kind === "child").map((l) => ({ id: l.learner_id, name: l.display_name })),
    };
  }

  /** What the social mock needs of the session: the learner, a teen without the parent, consents, the family, the
   *  general league switch and my hero. */
  private socialCtx(): SocialCtx {
    const l = this.learner();
    const kid = l.kind === "child";
    const g = this.game.down ? null : this.game.state(this.active);
    const sum = g ? this.game.summary(this.active) : null;
    return {
      owner: this.active,
      kid,
      teenLocked: !kid && this.account.age_band === "14-17" && this.account.guardian_consent !== "granted",
      purposes: this.consent.purposes,
      family: this.family,
      optIn: !!g?.settings.league_opt_in,
      myHero: sum?.hero ? { code: sum.hero.code, stage: sum.hero.stage, image: sum.hero.image } : null,
    };
  }

  private preview(entry: NonNullable<Scenario["incoming"]>[string]): InvitePreview {
    const inv = entry.invite;
    const can = !entry.self && inv.status === "active";
    return {
      ...inv,
      can_accept: can,
      reason: entry.self ? "self" : inv.status === "accepted" ? "already_used" : inv.status === "expired" ? "expired" : inv.status === "revoked" ? "revoked" : null,
    };
  }
}
