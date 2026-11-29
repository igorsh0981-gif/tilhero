/**
 * Спринт 9 (docs/sprint9/INTERNAL_API.md §2.3, §2.4, §6; AT-107, AT-108, AT-111, AT-114): сложность урока и
 * «Проверить уровень» — lessons, те же пути, что у домена.
 *
 *  GET /admin/v1/lessons/{lesson_id}/difficulty?from=&to= (content.read | qa.read) → LessonDifficultyStats — нажатия
 *      «Слишком сложно» с причинами и ответы «Как вам урок?» за период (карточка урока в «Контенте»);
 *  GET /admin/v1/level-checks/stats?from=&to= (qa.read) → LevelCheckStats — по уровням: начато, завершено, засчитано,
 *      средняя доля верных («Контроль диалогов» → «Проверки уровня»).
 *
 * Период — время ISO-8601 с зоной (без зоны lessons сравнил бы его с временем отзывов неверно); `from` позже `to` →
 * 422 до домена; без периода — 30 дней до сейчас (lessons). Права проверяются здесь до вызова домена; lessons
 * проверяет их повторно. Только агрегаты: ни учеников, ни сессий в ответах нет.
 */
import { LESSON_DIFFICULTY, LEVEL_CHECK_STATS } from "../contractAi.js";
import type { BffContext } from "../context.js";
import { staffOf, validationError, type App } from "../http.js";
import { requirePermission } from "../rbac.js";
import { CONTENT_KEY, PERIOD_QUERY, params } from "../schemas.js";
import { DOMAIN, upstreamUnavailable } from "../upstream.js";
import { out, shaped } from "./common.js";

const LESSONS = DOMAIN.lessons;
type PeriodQ = { from?: string; to?: string };

/** from ≤ to (оба — время с зоной по схеме входа). */
function period(q: PeriodQ): PeriodQ {
  if (q.from && q.to && Date.parse(q.from) > Date.parse(q.to)) throw validationError("from", "Начало периода позже конца", "querystring");
  return { ...(q.from ? { from: q.from } : {}), ...(q.to ? { to: q.to } : {}) };
}

export function lessonQualityRoutes(app: App, ctx: BffContext): void {
  const lessons = ctx.domains.lessons;

  app.get<{ Params: { lessonId: string }; Querystring: PeriodQ }>(
    "/admin/v1/lessons/:lessonId/difficulty",
    {
      config: requirePermission("content.read", "qa.read"),
      schema: { response: out(LESSON_DIFFICULTY), params: params({ lessonId: CONTENT_KEY }), querystring: PERIOD_QUERY },
    },
    async (req) => {
      const auth = staffOf(req);
      const body = await lessons.get<unknown>(`/admin/v1/lessons/${encodeURIComponent(req.params.lessonId)}/difficulty`, {
        actor: auth.actor,
        query: period(req.query),
      });
      const stats = await shaped(ctx, auth, LESSONS, LESSON_DIFFICULTY, body);
      // ответ — про запрошенный урок (защита от перепутанного ответа домена)
      if (stats.lesson_id !== req.params.lessonId) {
        ctx.log.warn({ upstream: LESSONS, upstream_code: "UPSTREAM_BAD_RESPONSE", field: "$.lesson_id" }, "domain response rejected by normalization");
        throw upstreamUnavailable(LESSONS);
      }
      return stats;
    },
  );

  app.get<{ Querystring: PeriodQ }>(
    "/admin/v1/level-checks/stats",
    { config: requirePermission("qa.read"), schema: { response: out(LEVEL_CHECK_STATS), querystring: PERIOD_QUERY } },
    async (req) => {
      const auth = staffOf(req);
      const body = await lessons.get<unknown>("/admin/v1/level-checks/stats", { actor: auth.actor, query: period(req.query) });
      return shaped(ctx, auth, LESSONS, LEVEL_CHECK_STATS, body);
    },
  );
}
