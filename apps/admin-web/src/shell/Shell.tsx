import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { RoleCode } from "@tilhero/contracts/admin";
import { Auth, Support, type SupportStats } from "../api/endpoints";
import { useI18n, fmtCountdown } from "../i18n";
import { useUiPrefs } from "../App";
import { prefs } from "../lib/storage";
import { activity, confirmIdle, idleState, shareActivity } from "../state/activity";
import { GROUP_OF, homePage, navItem, pageAllowed, visibleNav, type PageId } from "../state/nav";
import { useHashRoute } from "../state/route";
import { useSession } from "../state/session";
import { Icon } from "../ui/Icon";
import { Btn, cx, IconBtn, Spinner } from "../ui/kit";
import { MenuButton, MenuItem, Modal } from "../ui/overlays";
import { useToast } from "../ui/toasts";
import { errMeta, errText } from "../ui/errors";
import { initials } from "../lib/ids";
import { ThemeMenu } from "./ThemeMenu";
import { AccountDrawer } from "./AccountDrawer";
import { NavCtx } from "./navctx";
import { RateWaitNotice } from "../ui/RateWait";
import { Wordmark } from "../ui/Wordmark";
import { ROLE_CODES } from "../state/roles";
import { Soon } from "../screens/soon/Soon";
import { ErrorBoundary } from "../ui/ErrorBoundary";
import { lazyPage } from "./lazyPage";
import { SECTIONS as ALL_SECTIONS } from "../i18n/sections";

// Every section is a chunk of its own with the dictionaries of the sections it uses (sprint 9, stream T; review T2-5 —
// one 545 kB bundle; sprint 3 began with «Контент»). Loaded on first visit, same origin (CSP). The list of dictionary
// sections of a page — test/i18nSections.test.ts (every key a page can show is in the core or in these sections).
// sprint 1–2: overview, learners, support, news, interface configuration, roles, audit
const Overview = lazyPage(() => import("../screens/overview/Overview").then((m) => m.Overview), ALL_SECTIONS);
const LearnersPage = lazyPage(() => import("../screens/learners/Learners").then((m) => m.LearnersPage), ["content", "ai", "memory", "game", "social", "money"]);
const SupportPage = lazyPage(() => import("../screens/support/Support").then((m) => m.SupportPage), []);
const NewsPage = lazyPage(() => import("../screens/news/News").then((m) => m.NewsPage), ["content", "social"]);
const ConfigPage = lazyPage(() => import("../screens/config/Config").then((m) => m.ConfigPage), []);
const Roles = lazyPage(() => import("../screens/roles/Roles").then((m) => m.Roles), ["content", "ai", "memory", "game", "social", "money"]);
const AuditPage = lazyPage(() => import("../screens/audit/Audit").then((m) => m.AuditPage), []);
// sprint 3: content, languages
// sprint 9: + words (word sets, «Сложность» of the lesson card)
const ContentPage = lazyPage(() => import("../screens/content/ContentPage").then((m) => m.ContentPage), ["content", "ai", "memory", "words"]);
const LangsPage = lazyPage(() => import("../screens/langs/Langs").then((m) => m.LangsPage), ["content"]);
// sprint 4 sections — one chunk each (their shared model/parts form a common chunk)
const AgentsPage = lazyPage(() => import("../screens/ai/Agents").then((m) => m.AgentsPage), ["content", "ai", "memory", "game", "social"]);
// sprint 9: + words («Проверки уровня», the format of a lesson session)
const QaPage = lazyPage(() => import("../screens/ai/Qa").then((m) => m.QaPage), ["content", "ai", "memory", "game", "social", "words"]);
const CostsPage = lazyPage(() => import("../screens/ai/Costs").then((m) => m.CostsPage), ["content", "ai", "memory", "game", "social", "money"]);
// sprint 5: «Память и повторения»
const MemoryPage = lazyPage(() => import("../screens/memory/MemoryPage").then((m) => m.MemoryPage), ["content", "ai", "memory", "game", "social"]);
// sprint 6: «Герои», «Геймификация», «События и сезоны»
const HeroesPage = lazyPage(() => import("../screens/game/HeroesPage").then((m) => m.HeroesPage), ["content", "ai", "game"]);
const GamePage = lazyPage(() => import("../screens/game/GamePage").then((m) => m.GamePage), ["content", "ai", "memory", "game", "social"]);
const EventsPage = lazyPage(() => import("../screens/game/EventsPage").then((m) => m.EventsPage), ["content", "ai", "game"]);
// sprint 7: «Сообщество» — friends and complaints, moderation, referral campaigns, leagues and duels, pair rooms
const FriendsPage = lazyPage(() => import("../screens/social/FriendsPage").then((m) => m.FriendsPage), ["content", "memory", "game", "social"]);
const ModerationPage = lazyPage(() => import("../screens/social/ModerationPage").then((m) => m.ModerationPage), ["content", "memory", "social"]);
const ReferralsPage = lazyPage(() => import("../screens/social/ReferralsPage").then((m) => m.ReferralsPage), ["content", "memory", "game", "social"]);
const LeaguesPage = lazyPage(() => import("../screens/social/LeaguesPage").then((m) => m.LeaguesPage), ["content", "memory", "game", "social"]);
const PairRoomsPage = lazyPage(() => import("../screens/social/PairRoomsPage").then((m) => m.PairRoomsPage), ["content", "ai", "memory", "game", "social"]);
// sprint 8: «Деньги» — tariffs and products, orders and payments, adjustments, reconciliation, the financial overview
const TariffsPage = lazyPage(() => import("../screens/money/TariffsPage").then((m) => m.TariffsPage), ["content", "memory", "social", "money"]);
const PaymentsPage = lazyPage(() => import("../screens/money/PaymentsPage").then((m) => m.PaymentsPage), ["content", "ai", "memory", "social", "money"]);
const AdjustmentsPage = lazyPage(() => import("../screens/money/AdjustmentsPage").then((m) => m.AdjustmentsPage), ["content", "memory", "social", "money"]);
const ReconciliationPage = lazyPage(() => import("../screens/money/ReconciliationPage").then((m) => m.ReconciliationPage), ["content", "memory", "social", "money"]);
const FinancePage = lazyPage(() => import("../screens/money/FinancePage").then((m) => m.FinancePage), ["content", "ai", "memory", "game", "social", "money"]);

export const APP_VERSION = "admin-web 0.3.0";

/** Sections whose route id is a tab or an object: «#/news/templates/streak.reminder», «#/support/TCK-1042». */
function crumbOf(page: PageId | "", id: string | null): string | null {
  if (!id) return null;
  if (page === "news") return id.split("/").slice(1).join("/") || null;
  if (page === "content") return id.split("/").slice(1).join("/") || null;
  if (page === "qa") return id.startsWith("sessions/") ? id.slice(9, 17) : id.startsWith("appeals/") ? id.slice(8, 16) : null;
  if (page === "agents") return id === "models" ? null : id;
  if (page === "memory") return null;
  if (page === "game") return id.split("/").slice(1).join("/") || null;
  // sprint 7: a tab alone is not an object; a learner, a case, a referral, a group, a duel or a room is
  if (page === "moderation" || page === "referrals" || page === "leagues") return id.split("/").slice(1).join("/") || null;
  // sprint 8: an order (#/payments/orders/<id>) and a catalog version (#/tariffs/v/<n>) are objects, a tab is not
  if (page === "payments") return id.startsWith("orders/") ? id.slice(7, 15) : null;
  if (page === "tariffs") return id.startsWith("v/") ? `v${id.slice(2)}` : null;
  // the requests of one account (#/adjustments/<account_id>)
  if (page === "adjustments") return id.slice(0, 8);
  return id;
}

export function Shell() {
  const i = useI18n();
  const { t, lang, setLang } = i;
  const session = useSession();
  const me = session.me!;
  const toast = useToast();
  const { theme, setTheme } = useUiPrefs();
  const [route, go] = useHashRoute();
  const [collapsed, setCollapsed] = useState(() => prefs.get<boolean>("navCollapsed", false) === true);
  const [navOpen, setNavOpen] = useState(false);
  const [account, setAccount] = useState(false);
  const [stats, setStats] = useState<SupportStats | null>(null);
  const [idle, setIdle] = useState<{ left: number } | null>(null);
  const mainRef = useRef<HTMLElement>(null);
  const perms = useMemo(() => new Set(me.permissions), [me.permissions]);
  const menu = session.adminLayout?.menu ?? null;
  const home = homePage(perms, menu);

  // guard: unknown/forbidden/switched-off section → the role's start screen
  useEffect(() => {
    if (!route.page) {
      if (home) go(home, null, true);
      return;
    }
    if (!pageAllowed(route.page, perms, menu)) {
      if (navItem(route.page)) toast(t("nav.denied", { page: t(`page.${route.page as PageId}`) }), "err");
      if (home) go(home, null, true);
    }
  }, [route.page, perms, menu, home, go, toast, t]);

  const navigate = useCallback(
    (page: string, id?: string | null) => {
      setNavOpen(false);
      go(page, id ?? null);
      window.scrollTo(0, 0);
      setTimeout(() => mainRef.current?.focus({ preventScroll: true }), 0);
    },
    [go],
  );

  // open-ticket counter of the sidebar (support stats; background poll — never extends the session)
  const canSupport = perms.has("support.read");
  const loadStats = useCallback(() => {
    if (!canSupport) return;
    Support.stats("today", true)
      .then(setStats)
      .catch(() => setStats(null));
  }, [canSupport]);
  useEffect(() => {
    loadStats();
    const id = setInterval(loadStats, 60_000);
    return () => clearInterval(id);
  }, [loadStats]);

  // inactivity: warning 2 min before the 30-min idle timeout, heartbeat GET /me while the user is active
  const timeout = me.session.idle_timeout_seconds || 1800;
  const idleRef = useRef(idle);
  idleRef.current = idle;
  const sessionRef = useRef(session);
  sessionRef.current = session;
  useEffect(() => shareActivity(), []);
  useEffect(() => activity.touch(), []);
  useEffect(() => {
    const mark = () => {
      if (!idleRef.current) activity.touch();
    };
    const evs = ["pointerdown", "keydown", "wheel", "touchstart"] as const;
    evs.forEach((e) => document.addEventListener(e, mark, { passive: true, capture: true }));
    let checking = false;
    const id = setInterval(() => {
      if (checking) return;
      const s = idleState(Date.now(), activity.user, activity.server, timeout);
      if (s.expired) {
        checking = true;
        void confirmIdle().then((last) => {
          if (idleState(Date.now(), last, activity.server, timeout).expired) void sessionRef.current.signOut("idle");
          else checking = false;
        });
        return;
      }
      if (s.heartbeat) {
        activity.serverTouch();
        void sessionRef.current.refreshMe();
      }
      setIdle(s.warn ? { left: s.left } : null);
    }, 1000);
    return () => {
      clearInterval(id);
      evs.forEach((e) => document.removeEventListener(e, mark, { capture: true }));
    };
  }, [timeout]);

  const stayIn = async () => {
    activity.touch();
    setIdle(null);
    const m = await session.refreshMe();
    if (m) toast(t("idle.extended"), "ok");
  };

  const impersonate = async (role: RoleCode | null) => {
    try {
      const m = await Auth.impersonate(role);
      const fresh = m && typeof m === "object" && "staff" in m ? m : await session.refreshMe();
      if (fresh) session.setMe(fresh);
      toast(role ? t("imp.done", { r: t(`role.${role}`) }) : t("imp.off"), "info", t("imp.devOnly"));
      go(homePage(new Set(fresh?.permissions ?? []), menu) ?? "overview", null, true);
    } catch (e) {
      toast(errText(i, e), "err", errMeta(e));
    }
  };

  const page = (pageAllowed(route.page, perms, menu) ? route.page : "") as PageId | "";
  const item = page ? navItem(page) : undefined;
  const crumbId = crumbOf(page, route.id);
  const title = page ? t(`page.${page}`) : "";
  const groups = visibleNav(perms, menu);
  const navCount = groups.reduce((n, g) => n + g.items.length, 0);
  // sprint 8: on short windows a long menu scrolls inside — the current section is always in view
  useEffect(() => {
    document.querySelector<HTMLElement>('#sidenav [aria-current="page"]')?.scrollIntoView?.({ block: "nearest" });
  }, [page, navCount]);
  const openCount = stats ? stats.open : null;
  const hot = !!stats && stats.breached > 0;
  const roleName = t(`role.${me.impersonating ?? me.staff.role}`);

  return (
    <NavCtx.Provider value={{ route, navigate }}>
      <div className={cx("shell", collapsed && "is-collapsed", navOpen && "is-nav-open", session.adminLayout?.density === "comfortable" && "density-comfortable")} data-testid="shell">
        <aside className={cx("sidenav", navCount > 17 && "is-many", navCount > 22 && "is-crowded")} id="sidenav" aria-label={t("nav.label")}>
          <div className="sn-head">
            <Wordmark compact={collapsed} sub={t("nav.brandSub", { env: me.env })} />
          </div>
          <nav className="sn-scroll" data-testid="sidenav">
            {groups.map((g) => (
              <div className="sn-group" key={g.group} data-group={g.group}>
                <div className="sn-group-label">{t(`nav.g.${g.group}`)}</div>
                {g.items.map((it) => (
                  <button
                    key={it.id}
                    type="button"
                    className={cx("sn-item", !!it.soon && "is-soon")}
                    aria-current={page === it.id ? "page" : undefined}
                    title={collapsed ? t(`page.${it.id}`) : undefined}
                    onClick={() => navigate(it.id)}
                    data-nav={it.id}
                  >
                    <Icon name={it.icon} />
                    <span className="sn-label">{t(`page.${it.id}`)}</span>
                    {it.id === "support" && openCount ? (
                      <span className={cx("sn-count", hot && "is-hot")} title={hot ? t("nav.breached", { n: stats!.breached }) : t("nav.openTickets")} data-testid="support-count">
                        {openCount}
                      </span>
                    ) : null}
                    {!!it.soon && <span className="sn-tag">{t("nav.soonN", { n: it.soon })}</span>}
                  </button>
                ))}
              </div>
            ))}
          </nav>
          <div className="sn-foot">
            <span className={cx("env-chip", `env-${me.env}`)} title={t("nav.env")} data-testid="env-chip">
              <span>{me.env}</span>
            </span>
            <span className="sn-ver" title={session.themeVersion ? `${APP_VERSION} · admin ${session.themeVersion}` : APP_VERSION}>
              {session.themeVersion ? `admin ${session.themeVersion}` : APP_VERSION}
            </span>
            <button
              type="button"
              className="sn-collapse"
              aria-label={collapsed ? t("nav.expand") : t("nav.collapse")}
              title={collapsed ? t("nav.expand") : t("nav.collapse")}
              onClick={() => {
                prefs.set("navCollapsed", !collapsed);
                setCollapsed(!collapsed);
              }}
            >
              <Icon name="chevsL" />
            </button>
          </div>
        </aside>
        {navOpen && <div className="nav-scrim" onClick={() => setNavOpen(false)} />}
        <div className="main-col">
          <header className="topbar" data-testid="topbar">
            <IconBtn icon="menu" label={t("nav.open")} className="tb-burger" onClick={() => setNavOpen(true)} expanded={navOpen} testId="burger" />
            <div className="tb-title">
              <div className="crumbs" aria-label={t("nav.crumbs")}>
                {page && <span>{t(`nav.g.${GROUP_OF[page]}`)}</span>}
                {page && crumbId && (
                  <>
                    <span className="sep">/</span>
                    <button type="button" onClick={() => navigate(page)}>
                      {title}
                    </button>
                  </>
                )}
              </div>
              <h1 className="page-title" title={crumbId ?? title} data-testid="page-title">
                {crumbId && page === "support" ? crumbId : title}
              </h1>
            </div>
            <div className="tb-spacer" />
            <div className="tb-actions">
              {me.env === "dev" ? (
                <MenuButton
                  label={t("imp.title")}
                  className="role-btn"
                  testId="imp-btn"
                  menuClass="demo-menu"
                  render={(close) => (
                    <>
                      <div className="menu-h">
                        {t("imp.title")} <span className="menu-h-sub">· ENV=dev</span>
                      </div>
                      <div className="menu-note imp-note">
                        <Icon name="alert" />
                        <span>{t("imp.note")}</span>
                      </div>
                      <MenuItem checked={!me.impersonating} onClick={() => { close(); void impersonate(null); }}>
                        {t("imp.own", { r: t(`role.${me.staff.role}`) })}
                      </MenuItem>
                      {ROLE_CODES.filter((r) => r !== me.staff.role).map((r) => (
                        <MenuItem key={r} checked={me.impersonating === r} onClick={() => { close(); void impersonate(r); }} testId={`imp-${r}`}>
                          {t(`role.${r}`)}
                        </MenuItem>
                      ))}
                    </>
                  )}
                >
                  <Icon name="sliders" />
                  <span className="role-k">{t("imp.short")}:</span>
                  <span className="role-name">{roleName}</span>
                  <Icon name="chevD" />
                </MenuButton>
              ) : (
                <span className="pill no-dot tb-role tb-hide-sm" data-testid="role-pill">
                  {t("account.rolePill", { r: roleName })}
                </span>
              )}
              <div className="seg-mini tb-lang" role="group" aria-label={t("common.language")}>
                <button type="button" aria-pressed={lang === "ru"} onClick={() => setLang("ru")} data-testid="lang-ru">
                  RU
                </button>
                <button type="button" aria-pressed={lang === "en"} onClick={() => setLang("en")} data-testid="lang-en">
                  EN
                </button>
              </div>
              <ThemeMenu theme={theme} setTheme={setTheme} />
              <MenuButton
                label={`${t("account.title")}: ${me.staff.display_name}`}
                className="avatar"
                testId="avatar"
                render={(close) => (
                  <>
                    <div className="menu-id">
                      <span className="avatar lg">{initials(me.staff.display_name)}</span>
                      <span>
                        <b>{me.staff.display_name}</b>
                        <span className="mono block">{me.staff.email}</span>
                      </span>
                    </div>
                    <div className="menu-note">
                      {t("account.role")}: <b>{t(`role.${me.staff.role}`)}</b>
                      {me.impersonating ? ` · ${t("imp.as", { r: t(`role.${me.impersonating}`) })}` : ""} · {me.mfa_enabled ? "TOTP" : t("account.noMfa")}
                      <br />
                      {t("account.sessionUntil", { t: i.fmt.dateTime(me.session.expires_at) })}
                      <br />
                      {t("account.idle", { n: Math.round(timeout / 60) })}
                    </div>
                    <div className="menu-sep" />
                    <div className="menu-h">{t("common.language")}</div>
                    <MenuItem checked={lang === "ru"} onClick={() => setLang("ru")}>
                      {t("lang.ru")}
                    </MenuItem>
                    <MenuItem checked={lang === "en"} onClick={() => setLang("en")}>
                      {t("lang.en")}
                    </MenuItem>
                    <div className="menu-sep" />
                    <MenuItem icon="key" onClick={() => { close(); setAccount(true); }} testId="menu-password">
                      {t("account.changePwd")}
                    </MenuItem>
                    <MenuItem icon="logout" danger onClick={() => { close(); void session.signOut("explicit"); }} testId="menu-logout">
                      {t("account.logout")}
                    </MenuItem>
                  </>
                )}
              >
                {initials(me.staff.display_name)}
              </MenuButton>
            </div>
          </header>
          <main className="main" tabIndex={-1} ref={mainRef} id="main" data-testid={page ? `page-${page}` : undefined}>
            <RateWaitNotice scope={[]} testId="staff-rate-wait" />
            <ErrorBoundary scope="section" resetKey={`${page}/${route.id ?? ""}`}>
              {/* sprint 9: every section is lazy; Suspense keyed by the section — another section replaces the previous
                  one at once (React would otherwise keep the previous page mounted and hidden next to the spinner) */}
              <Suspense key={page} fallback={<Spinner label={t("common.loading")} />}>
                {item?.soon ? (
                  <Soon page={item.id} sprint={item.soon} />
                ) : page === "overview" ? (
                  <Overview />
                ) : page === "users" ? (
                  <LearnersPage openId={route.id} />
                ) : page === "support" ? (
                  <SupportPage ticketRef={route.id} onStats={loadStats} />
                ) : page === "news" ? (
                  <NewsPage routeId={route.id} />
                ) : page === "config" ? (
                  <ConfigPage />
                ) : page === "roles" ? (
                  <Roles />
                ) : page === "audit" ? (
                  <AuditPage />
                ) : page === "content" ? (
                  <ContentPage routeId={route.id} />
                ) : page === "langs" ? (
                  <LangsPage />
                ) : page === "agents" ? (
                  <AgentsPage routeId={route.id} />
                ) : page === "qa" ? (
                  <QaPage routeId={route.id} />
                ) : page === "costs" ? (
                  <CostsPage />
                ) : page === "memory" ? (
                  <MemoryPage routeId={route.id} />
                ) : page === "heroes" ? (
                  <HeroesPage routeId={route.id} />
                ) : page === "game" ? (
                  <GamePage routeId={route.id} />
                ) : page === "events" ? (
                  <EventsPage routeId={route.id} />
                ) : page === "friends" ? (
                  <FriendsPage routeId={route.id} />
                ) : page === "moderation" ? (
                  <ModerationPage routeId={route.id} />
                ) : page === "referrals" ? (
                  <ReferralsPage routeId={route.id} />
                ) : page === "leagues" ? (
                  <LeaguesPage routeId={route.id} />
                ) : page === "pair_rooms" ? (
                  <PairRoomsPage routeId={route.id} />
                ) : page === "tariffs" ? (
                  <TariffsPage routeId={route.id} />
                ) : page === "payments" ? (
                  <PaymentsPage routeId={route.id} />
                ) : page === "adjustments" ? (
                  <AdjustmentsPage routeId={route.id} />
                ) : page === "reconciliation" ? (
                  <ReconciliationPage />
                ) : page === "finance" ? (
                  <FinancePage />
                ) : null}
              </Suspense>
            </ErrorBoundary>
          </main>
        </div>
      </div>
      {account && <AccountDrawer onClose={() => setAccount(false)} />}
      {idle && (
        <Modal
          title={t("idle.t")}
          text={t("idle.m")}
          icon="clock"
          tone="warn"
          onClose={() => void stayIn()}
          testId="idle-warning"
          footer={
            <>
              <Btn label={t("account.logout")} onClick={() => void session.signOut("explicit")} />
              <Btn label={t("idle.stay")} kind="primary" onClick={() => void stayIn()} testId="idle-stay" />
            </>
          }
        >
          <div className="idle-count">
            <span className="mono" data-testid="idle-countdown">
              {fmtCountdown(idle.left)}
            </span>
            <span className="small muted">{t("idle.left")}</span>
          </div>
        </Modal>
      )}
    </NavCtx.Provider>
  );
}
