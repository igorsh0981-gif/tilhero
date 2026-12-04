import type { LessonPartsInfo } from "@tilhero/contracts/bff";
import { useMemo } from "react";
import { useApp } from "../../state/app";
import { useLoad } from "../../state/hooks";

/** Minutes of the lessons by their parts (GET /v1/lessons/parts) — a decoration: a failure keeps duration_min. Shared by
 *  «Мой план», «Все уроки» and the simpler lesson of «Слишком сложно» / «Как вам урок?» (the same minutes everywhere). */
export function useParts(ids: readonly string[]): Map<string, LessonPartsInfo> {
  const { bff } = useApp();
  const key = ids.join(",");
  const parts = useLoad(() => (ids.length ? bff.lessonParts(ids).catch(() => ({ items: [] })) : Promise.resolve({ items: [] })), [key]);
  return useMemo(() => new Map((parts.data?.items ?? []).map((p) => [p.lesson_id, p])), [parts.data]);
}
