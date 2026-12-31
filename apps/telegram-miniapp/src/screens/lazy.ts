/**
 * Every screen but Home is a chunk of its own (sprint 9, stream T): the start bundle carries the shell (App.tsx), the
 * boot screens, Home with its cards and the sheets of deep links; a tab, a pushed screen, onboarding and the lock
 * screen arrive on their first opening (ui/lazy.tsx: skeleton while loading, «Повторить» when the chunk fails).
 * Modules that several screens share (domain, parts) become shared chunks — Vite decides.
 */
import { lazyScreen } from "../ui/lazy";

// tabs
export const ProfileScreen = lazyScreen(() => import("./profile/Profile").then((m) => m.Profile));
export const SkillMap = lazyScreen(() => import("./skills/SkillMap").then((m) => m.SkillMap));
export const LessonsTab = lazyScreen(() => import("./lessons/LessonsTab").then((m) => m.LessonsTab));
export const Dictionary = lazyScreen(() => import("./memory/Dictionary").then((m) => m.Dictionary));

// before the main shell: the lock screen of the parent code, onboarding, the end of the session
export const LockScreen = lazyScreen(() => import("./lock/LockScreen").then((m) => m.LockScreen));
export const Onboarding = lazyScreen(() => import("./onboarding/Onboarding").then((m) => m.Onboarding));
export const DeletionDone = lazyScreen(() => import("./profile/DeleteScreen").then((m) => m.DeletionDone));

// pushed screens: the profile
export const Inbox = lazyScreen(() => import("./inbox/Inbox").then((m) => m.Inbox));
export const News = lazyScreen(() => import("./news/News").then((m) => m.News));
export const ScheduleScreen = lazyScreen(() => import("./profile/ScheduleScreen").then((m) => m.ScheduleScreen));
export const NotifSettings = lazyScreen(() => import("./profile/NotifSettings").then((m) => m.NotifSettings));
export const LanguageScreen = lazyScreen(() => import("./profile/LanguageScreen").then((m) => m.LanguageScreen));
export const ThemeScreen = lazyScreen(() => import("./profile/ThemeScreen").then((m) => m.ThemeScreen));
export const GoalScreen = lazyScreen(() => import("./profile/GoalScreen").then((m) => m.GoalScreen));
export const Family = lazyScreen(() => import("./profile/Family").then((m) => m.Family));
export const Guardian = lazyScreen(() => import("./profile/Guardian").then((m) => m.Guardian));
export const Privacy = lazyScreen(() => import("./profile/Privacy").then((m) => m.Privacy));
export const ParentCode = lazyScreen(() => import("./profile/ParentCode").then((m) => m.ParentCode));
export const DeleteScreen = lazyScreen(() => import("./profile/DeleteScreen").then((m) => m.DeleteScreen));
export const MyLanguages = lazyScreen(() => import("./profile/MyLanguages").then((m) => m.MyLanguages));
export const VoiceConsent = lazyScreen(() => import("./profile/VoiceConsent").then((m) => m.VoiceConsent));
export const Support = lazyScreen(() => import("./support/Support").then((m) => m.Support));
export const TicketScreen = lazyScreen(() => import("./support/Support").then((m) => m.TicketScreen));

// sprint 3: diagnostics, the plan, practice
export const Diagnostics = lazyScreen(() => import("./diagnostics/Diagnostics").then((m) => m.Diagnostics));
export const DiagResultScreen = lazyScreen(() => import("./diagnostics/Result").then((m) => m.DiagResultScreen));
export const PlanScreen = lazyScreen(() => import("./plan/PlanScreen").then((m) => m.PlanScreen));
export const Practice = lazyScreen(() => import("./practice/Practice").then((m) => m.Practice));
export const ScenarioScreen = lazyScreen(() => import("./practice/ScenarioScreen").then((m) => m.ScenarioScreen));
export const MediaScreen = lazyScreen(() => import("./practice/MediaScreen").then((m) => m.MediaScreen));
export const MediaRequests = lazyScreen(() => import("./practice/MediaRequests").then((m) => m.MediaRequests));

// sprint 4: lessons
export const LessonCardScreen = lazyScreen(() => import("./lessons/LessonCardScreen").then((m) => m.LessonCardScreen));
export const LessonPlayer = lazyScreen(() => import("./lessons/Player").then((m) => m.LessonPlayer));
export const LessonSummaryScreen = lazyScreen(() => import("./lessons/Summary").then((m) => m.LessonSummaryScreen));
export const AppealScreen = lazyScreen(() => import("./lessons/AppealScreen").then((m) => m.AppealScreen));

// sprint 5: memory and reading
export const ReviewPlayer = lazyScreen(() => import("./memory/ReviewPlayer").then((m) => m.ReviewPlayer));
export const ReviewSummaryScreen = lazyScreen(() => import("./memory/ReviewSummary").then((m) => m.ReviewSummaryScreen));
export const CardScreen = lazyScreen(() => import("./memory/CardScreen").then((m) => m.CardScreen));
export const ReadingScreen = lazyScreen(() => import("./reading/ReadingScreen").then((m) => m.ReadingScreen));

// sprint 6: the game
export const HeroesScreen = lazyScreen(() => import("./game/HeroPicker").then((m) => m.HeroesScreen));
export const ShopScreen = lazyScreen(() => import("./game/Shop").then((m) => m.ShopScreen));
export const GameHistoryScreen = lazyScreen(() => import("./game/History").then((m) => m.GameHistoryScreen));
export const BadgesScreen = lazyScreen(() => import("./game/Badges").then((m) => m.BadgesScreen));
export const GameSettingsScreen = lazyScreen(() => import("./game/GameSettings").then((m) => m.GameSettingsScreen));

// sprint 7: social
export const FriendsScreen = lazyScreen(() => import("./social/Friends").then((m) => m.FriendsScreen));
export const BlockedScreen = lazyScreen(() => import("./social/Moderation").then((m) => m.BlockedScreen));
export const SanctionsScreen = lazyScreen(() => import("./social/Moderation").then((m) => m.SanctionsScreen));
export const LeaguesScreen = lazyScreen(() => import("./social/Leagues").then((m) => m.LeaguesScreen));
export const LeagueHistoryScreen = lazyScreen(() => import("./social/Leagues").then((m) => m.LeagueHistoryScreen));
export const DuelsScreen = lazyScreen(() => import("./social/Duels").then((m) => m.DuelsScreen));
export const DuelScreen = lazyScreen(() => import("./social/Duels").then((m) => m.DuelScreen));
export const DuelReviewScreen = lazyScreen(() => import("./social/Duels").then((m) => m.DuelReviewScreen));
export const PairRoomsScreen = lazyScreen(() => import("./social/Pair").then((m) => m.PairRoomsScreen));
export const PairInviteScreen = lazyScreen(() => import("./social/Pair").then((m) => m.PairInviteScreen));
export const PairRoomScreen = lazyScreen(() => import("./social/PairRoom").then((m) => m.PairRoomScreen));
export const PairReportScreen = lazyScreen(() => import("./social/PairReport").then((m) => m.PairReportScreen));
export const ReferralsScreen = lazyScreen(() => import("./social/Referrals").then((m) => m.ReferralsScreen));

// sprint 8: the subscription and purchases for Telegram Stars
export const SubscriptionScreen = lazyScreen(() => import("./billing/Subscription").then((m) => m.SubscriptionScreen));
export const PaymentsScreen = lazyScreen(() => import("./billing/Payments").then((m) => m.PaymentsScreen));
export const MinutesScreen = lazyScreen(() => import("./billing/Payments").then((m) => m.MinutesScreen));
export const TilShopScreen = lazyScreen(() => import("./billing/TilShop").then((m) => m.TilShopScreen));

// sprint 9: a word set of «Словарь», the result of «Проверить уровень»
export const WordSetScreen = lazyScreen(() => import("./memory/WordSets").then((m) => m.WordSetScreen));
export const LevelResultScreen = lazyScreen(() => import("./lessons/LevelResult").then((m) => m.LevelResultScreen));

// 31.12.2026: «Итоги года»
export const YearReviewScreen = lazyScreen(() => import("./year/YearReview").then((m) => m.YearReviewScreen));
