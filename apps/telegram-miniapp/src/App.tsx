import type { DeletionResponse, ExperienceConfig, LearningPlan, MyLanguages as MyLanguagesData, Profile, SessionResponse, WhatsNew, WhatsNewNote } from "@tilhero/contracts/bff";
import { Suspense, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { createBff } from "./api/bff";
import { ApiClient, type ClientOptions } from "./api/client";
import { ApiError, displayCode } from "./api/errors";
import { applyTheme, fetchExperience, FALLBACK_CONFIG, flag } from "./config/experience";
import { deviceTimeZone } from "./domain/schedule";
import { consentIsCurrent } from "./domain/onboarding";
import { hasWhatsNew } from "./domain/whatsNew";
import { markYearOpened, yearAutoOpenActive, yearOpened, YEAR_NOTE_SLUGS } from "./domain/year";
import { env } from "./env";
import { resolveLang, useI18n } from "./i18n";
import { AppProvider, useApp, type AppCtx } from "./state/app";
import { routeAllowed, useNav, type Nav, type Pushed, type Tab } from "./state/nav";
import { bindTelegramEnvironment, needsOnboarding, parseStartParam, setSpeechSource, syncNativeChrome, tgReady, type AppRoute, type BootMode, type DeepLink } from "./tg";
import { cx } from "./ui/kit";
import { PopupHost, ToastHost } from "./ui/overlays";
import { Bar, Tabs } from "./ui/shell";
import { BootError, Loading, Outside, type BootErrorKind } from "./screens/boot/BootScreens";
import { GuardianSheet } from "./screens/deeplink/GuardianSheet";
import { InviteSheet, type InviteTarget } from "./screens/deeplink/InviteSheet";
import { Home } from "./screens/home/Home";
import { Soon } from "./screens/soon/Soon";
import { WhatsNewSheet } from "./screens/whatsnew/WhatsNewSheet";
import { isOpen, playerMarker } from "./domain/lessons";
import { ChunkBoundary, ScreenLoading } from "./ui/lazy";
// sprint 9: every other screen is a lazy chunk (screens/lazy.ts)
import {
  AppealScreen,
  BadgesScreen,
  YearReviewScreen,
  BlockedScreen,
  CardScreen,
  DeleteScreen,
  DeletionDone,
  DiagResultScreen,
  Diagnostics,
  Dictionary,
  DuelReviewScreen,
  DuelScreen,
  DuelsScreen,
  Family,
  FriendsScreen,
  GameHistoryScreen,
  GameSettingsScreen,
  GoalScreen,
  Guardian,
  HeroesScreen,
  Inbox,
  LanguageScreen,
  LeagueHistoryScreen,
  LeaguesScreen,
  LessonCardScreen,
  LessonPlayer,
  LevelResultScreen,
  LessonSummaryScreen,
  LessonsTab,
  LockScreen,
  MediaRequests,
  MediaScreen,
  MinutesScreen,
  MyLanguages,
  News,
  NotifSettings,
  Onboarding,
  PairInviteScreen,
  PairReportScreen,
  PairRoomScreen,
  PairRoomsScreen,
  ParentCode,
  PaymentsScreen,
  PlanScreen,
  Practice,
  Privacy,
  ProfileScreen,
  ReadingScreen,
  ReferralsScreen,
  ReviewPlayer,
  ReviewSummaryScreen,
  SanctionsScreen,
  ScenarioScreen,
  ScheduleScreen,
  ShopScreen,
  SkillMap,
  SubscriptionScreen,
  Support,
  ThemeScreen,
  TicketScreen,
  TilShopScreen,
  VoiceConsent,
  WordSetScreen,
} from "./screens/lazy";

type Phase =
  | { kind: "boot" }
  | { kind: "outside" }
  | { kind: "error"; err: BootErrorKind; code: string }
  | { kind: "locked" }
  | { kind: "ready" }
  | { kind: "deleted"; res: DeletionResponse };

type Overlay = { kind: "invite"; target: InviteTarget } | { kind: "guardian"; token: string } | { kind: "wn"; data: WhatsNew };

export function bootErrorPhase(e: unknown): Phase {
  if (e instanceof ApiError) {
    if (e.status === 410 || e.code === "USER_DELETED") return { kind: "error", err: "deleted", code: "USER_DELETED" };
    if (e.status === 401 || e.status === 403) return { kind: "error", err: "reopen", code: e.code.startsWith("INIT_DATA_") ? e.code : "SESSION_REVOKED" };
    if (e.code === "RATE_LIMITED") return { kind: "error", err: "network", code: "RATE_LIMITED" };
    return { kind: "error", err: "network", code: e.status === 0 ? "NETWORK" : "SERVICE_UNAVAILABLE" };
  }
  return { kind: "error", err: "network", code: "UNKNOWN" };
}

/**
 * The shell: session by initData (AT-01) → parent code if required → onboarding or the main screens; deep links
 * (inv_ / invite_ / gc_ / ticket_ / route_), «Что нового» after onboarding and at every next login (AT-11), the
 * unread counter of the notification center (AT-12).
 */
export function App({ boot, client: injected }: { boot: BootMode; client?: Partial<ClientOptions> }) {
  const i18n = useI18n();
  const deviceTz = useMemo(deviceTimeZone, []);
  const [phase, setPhase] = useState<Phase>(boot.kind === "outside" ? { kind: "outside" } : { kind: "boot" });
  const [session, setSession] = useState<SessionResponse | null>(null);
  const [plan, setPlan] = useState<LearningPlan | null>(null);
  // sprint 10: «Мои языки» — the studied language of the active pair, level labels, features (loaded after the plan,
  // in the background: until then the language comes from plan.course_pair)
  const [langs, setLangs] = useState<MyLanguagesData | null>(null);
  const [config, setConfig] = useState<ExperienceConfig>(FALLBACK_CONFIG);
  const [online, setOnline] = useState(true);
  const [unread, setUnread] = useState(0);
  const [overlay, setOverlayState] = useState<Overlay | null>(null);
  const overlayRef = useRef<Overlay | null>(null);
  const queue = useRef<Overlay[]>([]);
  const pending = useRef<DeepLink | null>(null);
  const wnChecked = useRef(new Set<string>());
  const firstDone = useRef(false);
  const started = useRef(false);
  const shellNav = useNav();
  const configRef = useRef<ExperienceConfig>(FALLBACK_CONFIG);
  configRef.current = config;
  // a route (deep link, «Что нового», a notification, the news feed) into the game leads Home when the operator has
  // switched the game off (flag `game`) — release 6.1
  const nav = useMemo<Nav>(
    () => ({ ...shellNav, route: (r: AppRoute) => shellNav.route(routeAllowed(r, flag(configRef.current, "game"))) }),
    [shellNav],
  );
  const langRef = useRef(i18n.lang);
  langRef.current = i18n.lang;

  // one client for the life of the app (tests may inject fetch / storage)
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const client = useMemo(() => new ApiClient({ baseUrl: env.bffUrl, lang: () => langRef.current, timezone: () => deviceTz, ...injected }), []);
  const bff = useMemo(() => {
    const b = createBff(client);
    // release 4.1: the server speech player (tg/tts.ts) fetches MP3 through this client
    setSpeechSource(b.speech);
    return b;
  }, [client]);
  // the session flag (set at login from the plan, and by «Открыть главную» after the done step) — not the plan itself:
  // completing the plan must still show the done step of onboarding
  const onboarded = !!session?.onboarding_completed;
  const onboardedRef = useRef(onboarded);
  onboardedRef.current = onboarded;

  /* ---------- overlays: one at a time, the rest wait ---------- */
  const showOverlay = useCallback((o: Overlay) => {
    if (overlayRef.current) {
      queue.current.push(o);
      return;
    }
    overlayRef.current = o;
    setOverlayState(o);
  }, []);
  const closeOverlay = useCallback(() => {
    const next = queue.current.shift() ?? null;
    overlayRef.current = next;
    setOverlayState(next);
  }, []);

  /* ---------- deep links ---------- */
  const handleLink = useCallback(
    (link: DeepLink) => {
      switch (link.kind) {
        case "invite":
          return showOverlay({ kind: "invite", target: { token: link.token } });
        case "invitePreview":
          return showOverlay({ kind: "invite", target: { inviteId: link.inviteId } });
        case "guardian":
          return showOverlay({ kind: "guardian", token: link.token });
        case "ticket":
        case "route":
        case "duel":
        case "room":
          if (needsOnboarding(link) && !onboardedRef.current) {
            pending.current = link;
            return;
          }
          if (link.kind === "route") return nav.route(link.route);
          // sprint 7: a duel (a challenge, the result) and a pair lesson (the invitation, the room, the report)
          if (link.kind === "duel") return flag(configRef.current, "game") ? nav.push({ name: "duel", id: link.id }) : nav.route("home");
          if (link.kind === "room") return nav.push({ name: "pairRoom", id: link.id });
          nav.goTab("profile");
          return nav.push({ name: "support", number: link.number });
      }
    },
    [nav, showOverlay],
  );
  const openLink = useCallback((raw: string | null) => {
    const link = parseStartParam(raw);
    if (link) handleLink(link);
  }, [handleLink]);

  /* ---------- session ---------- */
  const loadAfterSession = useCallback(
    async (s: SessionResponse) => {
      setSession(s);
      i18n.setLang(resolveLang(s.account.locale, boot.kind === "outside" ? null : boot.languageCode));
      if (s.security.pin_required) {
        setPhase({ kind: "locked" });
        return;
      }
      const p = await bff.plan(deviceTz);
      setPlan(p);
      setSession({ ...s, onboarding_completed: s.onboarding_completed || !!p.onboarding_completed_at });
      setPhase({ kind: "ready" });
      if (!firstDone.current) {
        firstDone.current = true;
        const link = parseStartParam(s.start_param ?? (boot.kind === "outside" ? null : boot.startParam));
        if (link) {
          onboardedRef.current = !!p.onboarding_completed_at || s.onboarding_completed;
          handleLink(link);
        }
      }
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [bff, boot, deviceTz, handleLink],
  );

  const start = useCallback(async () => {
    if (boot.kind === "outside") return;
    setPhase({ kind: "boot" });
    try {
      await loadAfterSession(await client.resumeSession(boot.initData));
    } catch (e) {
      setPhase(bootErrorPhase(e));
    }
  }, [boot, client, loadAfterSession]);

  useEffect(() => {
    client.hooks = {
      onPinRequired: () => setPhase({ kind: "locked" }),
      onSessionLost: (e) => setPhase(e.status === 410 ? { kind: "error", err: "deleted", code: "USER_DELETED" } : { kind: "error", err: "reopen", code: displayCode(e) }),
      onConnectivity: setOnline,
      onSession: (s) => setSession((prev) => (prev ? { ...s, start_param: prev.start_param } : s)),
    };
  }, [client]);

  useEffect(() => {
    const off = bindTelegramEnvironment(() => syncNativeChrome());
    tgReady();
    if (started.current) return off;
    started.current = true;
    void fetchExperience((signal) => bff.experience(signal)).then(({ config: c }) => {
      setConfig(c);
      applyTheme(c);
      syncNativeChrome();
    });
    void start();
    return off;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  /* ---------- after onboarding (and the consents): deferred deep link, then «Что нового» ---------- */
  const consentOk = !!session && consentIsCurrent(session.consent);
  useEffect(() => {
    const link = pending.current;
    if (phase.kind !== "ready" || !onboarded || !link) return;
    // the server opens invitations only after the policy is accepted (INTERNAL_API §11)
    if ((link.kind === "invite" || link.kind === "invitePreview") && !consentOk) return;
    pending.current = null;
    handleLink(link);
  }, [phase.kind, onboarded, consentOk, handleLink]);

  const learnerId = session?.learner.learner_id ?? null;
  useEffect(() => {
    if (phase.kind !== "ready" || !onboarded || !learnerId || wnChecked.current.has(learnerId)) return;
    wnChecked.current.add(learnerId);
    bff.whatsNew().then(
      (w) => {
        const sheet = () => {
          // the operator may switch the sheet at login off (flag whats_new_on_login); the welcome tour stays
          if (hasWhatsNew(w) && (w.mode === "welcome" || flag(configRef.current, "whats_new_on_login"))) showOverlay({ kind: "wn", data: w });
        };
        // 31.12.2026 (the owner: «сразу при входе показать итоги вашего года»): until 31.01.2027 the year album opens by
        // itself at a login — the first one after the release (the note y2026 / y2026-kids is still unseen: it is marked
        // seen, the album replaces its card) or, for a learner who already saw the note, once on this device while the
        // note is in their news (published for them). The other notes wait for the next login; the welcome tour of a new
        // learner goes first.
        const isYear = (n: WhatsNewNote) => (YEAR_NOTE_SLUGS as readonly string[]).includes(n.slug);
        const openYear = (seenNote: WhatsNewNote | null) => {
          markYearOpened(learnerId);
          if (seenNote) void bff.whatsNewSeen([seenNote.release_note_id]).catch(() => undefined);
          nav.push({ name: "yearReview" });
        };
        if (w.mode === "welcome" || !yearAutoOpenActive()) return sheet();
        const yearNote = w.notes.find(isYear);
        if (yearNote) return openYear(yearNote);
        if (yearOpened(learnerId) !== false) return sheet();
        bff.news(null).then(
          (page) => (page.items.some(isYear) ? openYear(null) : sheet()),
          sheet,
        );
      },
      () => undefined,
    );
  }, [phase.kind, onboarded, learnerId, bff, showOverlay, nav]);

  const refreshUnread = useCallback(() => {
    bff.unreadCount().then(
      (r) => setUnread(r.unread),
      () => undefined,
    );
  }, [bff]);
  useEffect(() => {
    if (phase.kind !== "ready" || !onboarded) return;
    refreshUnread();
    const id = setInterval(refreshUnread, 60_000);
    return () => clearInterval(id);
  }, [phase.kind, onboarded, learnerId, refreshUnread]);

  /* ---------- context ---------- */
  const applySession = useCallback(
    async (s: SessionResponse) => {
      setSession((prev) => ({ ...s, start_param: prev?.start_param ?? s.start_param }));
      if (s.security.pin_required) {
        setPhase({ kind: "locked" });
        return;
      }
      const p = await bff.plan(deviceTz);
      setPlan(p);
      if (p.onboarding_completed_at && !s.onboarding_completed) setSession((prev) => (prev ? { ...prev, onboarding_completed: true } : prev));
    },
    [bff, deviceTz],
  );
  const syncProfile = useCallback((p: Profile) => {
    setSession((prev) => (prev ? { ...prev, account: p.account, learner: p.learner, learners: p.learners, security: p.security, consent: p.consent } : prev));
  }, []);
  const patchSession = useCallback(
    (patch: Partial<SessionResponse> | ((prev: SessionResponse) => Partial<SessionResponse>)) =>
      setSession((prev) => (prev ? { ...prev, ...(typeof patch === "function" ? patch(prev) : patch) } : prev)),
    [],
  );
  const reloadLangs = useCallback(async () => {
    try {
      const m = await bff.languages(true);
      setLangs(m);
      return m;
    } catch {
      return null;
    }
  }, [bff]);
  const learnerForLangs = session?.learner.learner_id ?? null;
  useEffect(() => {
    if (phase.kind !== "ready" || !learnerForLangs) return;
    setLangs(null);
    void reloadLangs();
  }, [phase.kind, learnerForLangs, reloadLangs]);

  const reloadPlan = useCallback(async () => {
    try {
      const p = await bff.plan(deviceTz);
      setPlan(p);
      return p;
    } catch {
      return null;
    }
  }, [bff, deviceTz]);
  const finishOnboarding = useCallback(
    (p: LearningPlan) => {
      setPlan(p);
      setSession((prev) => {
        if (!prev) return prev;
        const me = prev.learner.learner_id;
        return {
          ...prev,
          onboarding_completed: true,
          learner: { ...prev.learner, onboarding_completed: true },
          learners: prev.learners.map((l) => (l.learner_id === me ? { ...l, onboarding_completed: true } : l)),
        };
      });
      nav.reset();
    },
    [nav],
  );

  const ctx: AppCtx | null = useMemo(
    () =>
      session
        ? {
            bff,
            session,
            applySession,
            syncProfile,
            patchSession,
            plan,
            setPlan,
            reloadPlan,
            langs,
            reloadLangs,
            config,
            nav,
            unread,
            setUnread,
            refreshUnread,
            openLink,
            endSession: (_kind, res) => {
              client.clear();
              client.forgetInitData();
              setPhase({ kind: "deleted", res });
            },
            deviceTz,
            online,
          }
        : null,
    [session, bff, applySession, syncProfile, patchSession, plan, reloadPlan, langs, reloadLangs, config, nav, unread, refreshUnread, openLink, client, deviceTz, online],
  );

  /* ---------- render ---------- */
  if (phase.kind === "outside") return <Frame><Outside /></Frame>;
  if (phase.kind === "error") return <Frame><BootError kind={phase.err} code={phase.code} onRetry={() => void start()} /></Frame>;
  if (phase.kind === "deleted") return <Frame><Lazy><DeletionDone res={phase.res} /></Lazy></Frame>;
  if (phase.kind === "locked" && session) {
    return (
      <Frame>
        <Lazy>
          <LockScreen
            length={session.security.pin_length ?? 4}
            pendingAt={session.security.pin_reset_effective_at}
            verify={async (pin) => {
              const s = await bff.verifyPin(pin);
              await loadAfterSession(s);
              return s;
            }}
            reset={{
              request: () => bff.pinResetRequest(),
              // review T-8: the reset waits 24 h — the session stays locked, the lock screen shows the pending reset
              confirm: async (code, pin) => {
                const security = await bff.pinResetConfirm(code, pin);
                setSession((prev) => (prev ? { ...prev, security } : prev));
                return security;
              },
            }}
          />
        </Lazy>
      </Frame>
    );
  }
  if (phase.kind !== "ready" || !ctx || !plan) return <Frame><Loading /></Frame>;

  const tabsVisible = onboarded && !nav.top;
  return (
    <AppProvider value={ctx}>
      <div className={cx("app", tabsVisible && "has-tabs")} data-learner={session?.learner.kind}>
        {!online ? (
          <div className="offline" role="status" data-testid="offline">
            {i18n.t("c.offline")}
          </div>
        ) : null}
        {onboarded ? (
          <MainShell />
        ) : (
          <Lazy>
            <Onboarding onFinished={finishOnboarding} />
          </Lazy>
        )}
        {overlay?.kind === "invite" ? (
          <InviteSheet
            target={overlay.target}
            onClose={closeOverlay}
            onAccepted={(r) => {
              closeOverlay();
              if (onboardedRef.current && r.family) nav.route("family");
            }}
            onDefer={(target) => {
              pending.current = "token" in target ? { kind: "invite", token: target.token } : { kind: "invitePreview", inviteId: target.inviteId };
              closeOverlay();
            }}
          />
        ) : null}
        {overlay?.kind === "guardian" ? <GuardianSheet token={overlay.token} onClose={closeOverlay} /> : null}
        {overlay?.kind === "wn" ? (
          <WhatsNewSheet
            data={overlay.data}
            onClose={(ids, route) => {
              if (ids.length) void bff.whatsNewSeen(ids).catch(() => undefined);
              closeOverlay();
              if (route) nav.route(route);
            }}
          />
        ) : null}
        <PopupHost />
        <ToastHost />
      </div>
    </AppProvider>
  );
}

/** A full-screen lazy flow outside the tabs (the lock screen, onboarding, the end of the session): the boot look while
 *  its chunk arrives, «Повторить» when it fails (ui/lazy.tsx). */
function Lazy({ children }: { children: ReactNode }) {
  return (
    <ChunkBoundary resetKey="">
      <Suspense fallback={<Loading />}>{children}</Suspense>
    </ChunkBoundary>
  );
}

function Frame({ children }: { children: ReactNode }) {
  return (
    <div className="app">
      {children}
      <PopupHost />
      <ToastHost />
    </div>
  );
}

function MainShell() {
  const { nav, unread, bff, session } = useApp();
  const { t } = useI18n();
  const top = nav.top;
  // the page went away with the lesson player open (reload of the Mini App, the webview restored it): continue the
  // same session from the same step (AT-42) — once per learner, only if it is still unfinished on the server
  const resumed = useRef<string | null>(null);
  useEffect(() => {
    const id = playerMarker.get();
    const me = session.learner.learner_id;
    if (!id || resumed.current === me) return;
    resumed.current = me;
    bff.activeSession(true).then(
      (r) => {
        if (r.session && r.session.session_id === id && isOpen(r.session)) nav.push({ name: "player", sessionId: id });
        else playerMarker.clear();
      },
      () => undefined,
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [session.learner.learner_id]);
  if (top) {
    // a pushed screen: the skeleton with «Назад» while its chunk arrives; a failed chunk — «Повторить» (sprint 9).
    // Suspense is keyed by the screen: another screen replaces the previous one at once, as before the split (React
    // would otherwise keep the previous screen mounted and hidden next to the skeleton while the chunk loads)
    return (
      <ChunkBoundary resetKey={`${nav.stack.length}:${top.name}`} onBack={nav.back}>
        <Suspense key={top.name} fallback={<ScreenLoading onBack={nav.back} />}>
          <PushedScreen p={top} />
        </Suspense>
      </ChunkBoundary>
    );
  }
  const bell = { unread, onClick: () => nav.push({ name: "inbox" }) };
  return (
    <>
      {nav.tab === "home" ? <Bar logo bell={bell} /> : <Bar title={t(`tab.${nav.tab}`)} bell={bell} />}
      <ChunkBoundary resetKey={nav.tab}>
        <Suspense key={nav.tab} fallback={<ScreenLoading />}>
          <TabScreen tab={nav.tab} />
        </Suspense>
      </ChunkBoundary>
      <Tabs current={nav.tab} onTab={nav.goTab} />
    </>
  );
}

function TabScreen({ tab }: { tab: Tab }) {
  switch (tab) {
    case "home":
      return <Home />;
    case "profile":
      return <ProfileScreen />;
    case "progress":
      return <SkillMap />;
    case "lessons":
      return <LessonsTab />;
    case "review":
      // sprint 5: the tab «Словарь» (dictionary, error journal, «Повторение дня» on top)
      return <Dictionary />;
    default:
      return <Soon what={tab} />;
  }
}

function PushedScreen({ p }: { p: Pushed }) {
  const { nav } = useApp();
  const { t } = useI18n();
  switch (p.name) {
    case "inbox":
      return <Inbox />;
    case "news":
      return <News />;
    case "schedule":
      return <ScheduleScreen />;
    case "notifSettings":
      return <NotifSettings />;
    case "language":
      return <LanguageScreen />;
    case "theme":
      return <ThemeScreen />;
    case "goal":
      return <GoalScreen />;
    case "family":
      return <Family />;
    case "guardian":
      return <Guardian />;
    case "privacy":
      return <Privacy />;
    case "parentCode":
      return <ParentCode cancel={p.cancel} />;
    case "delete":
      return <DeleteScreen />;
    case "support":
      return <Support number={p.number} category={p.category} subject={p.subject} />;
    case "ticket":
      return <TicketScreen id={p.id} />;
    case "diagnostics":
      return <Diagnostics />;
    case "diagResult":
      return <DiagResultScreen result={p.result} />;
    case "skills":
      return (
        <>
          <Bar title={t("sk.title")} onBack={nav.back} />
          <SkillMap />
        </>
      );
    case "plan":
      return <PlanScreen />;
    case "practice":
      return <Practice tab={p.tab} />;
    case "scenario":
      return <ScenarioScreen id={p.id} />;
    case "mediaItem":
      return <MediaScreen id={p.id} />;
    case "mediaRequests":
      return <MediaRequests />;
    case "languages":
      return <MyLanguages />;
    case "lessonCard":
      return <LessonCardScreen key={p.id} id={p.id} replaces={p.replaces} />;
    case "player":
      return <LessonPlayer key={p.sessionId} sessionId={p.sessionId} duelId={p.duelId} />;
    case "lessonSummary":
      return <LessonSummaryScreen key={p.sessionId} sessionId={p.sessionId} initial={p.summary} fresh={!!p.fresh} />;
    case "appeal":
      return <AppealScreen evaluationId={p.evaluationId} title={p.title} />;
    case "review":
      return <ReviewPlayer key={p.sessionId ?? "daily"} autostart={p.autostart} sessionId={p.sessionId} />;
    case "reviewSummary":
      return <ReviewSummaryScreen key={p.sessionId} summary={p.summary} fresh={!!p.fresh} />;
    case "card":
      return <CardScreen key={p.id} id={p.id} />;
    case "reading":
      return <ReadingScreen key={p.id} id={p.id} />;
    case "voiceConsent":
      return <VoiceConsent />;
    // sprint 6: the game
    case "heroes":
      return <HeroesScreen />;
    case "shop":
      return <ShopScreen />;
    case "gameHistory":
      return <GameHistoryScreen />;
    case "badges":
      return <BadgesScreen />;
    // 31.12.2026: «Итоги года»
    case "yearReview":
      return <YearReviewScreen year={p.year} />;
    case "gameSettings":
      return <GameSettingsScreen />;
    // sprint 7: social
    case "friends":
      return <FriendsScreen />;
    case "blocked":
      return <BlockedScreen />;
    case "sanctions":
      return <SanctionsScreen />;
    case "leagues":
      return <LeaguesScreen initial={p.tab} />;
    case "leagueHistory":
      return <LeagueHistoryScreen />;
    case "duels":
      return <DuelsScreen />;
    case "duel":
      return <DuelScreen key={p.id} id={p.id} />;
    case "duelReview":
      return <DuelReviewScreen key={p.sessionId} sessionId={p.sessionId} duelId={p.duelId} />;
    case "pairRooms":
      return <PairRoomsScreen />;
    case "pairInvite":
      return <PairInviteScreen partner={p.partner} partnerLabel={p.partnerLabel} />;
    case "pairRoom":
      return <PairRoomScreen key={p.id} id={p.id} />;
    case "pairReport":
      return <PairReportScreen key={p.id} id={p.id} />;
    case "referrals":
      return <ReferralsScreen />;
    // sprint 8: the subscription and purchases for Telegram Stars
    case "subscription":
      return <SubscriptionScreen />;
    case "payments":
      return <PaymentsScreen />;
    case "minutes":
      return <MinutesScreen />;
    case "tilShop":
      return <TilShopScreen />;
    // sprint 9: a word set, the result of «Проверить уровень»
    case "wordSet":
      return <WordSetScreen key={p.id} id={p.id} />;
    case "levelResult":
      return <LevelResultScreen key={p.result.session_id} result={p.result} />;
  }
}
