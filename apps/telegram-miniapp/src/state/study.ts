import type { PairFeatures } from "@tilhero/contracts/bff";
import type { Band, CourseLevelLabels } from "@tilhero/contracts/content";
import { useMemo } from "react";
import { defaultFeatures, levelLabel, targetOf, targetOfPair, textLangOf, voiceOf, type Target, type TextLang } from "../domain/zh";
import { useI18n } from "../i18n";
import { useApp } from "./app";
import type { PairVoice, Voice } from "@tilhero/contracts/content";

/** Sprint 10: what the learner studies now — the active pair of the plan and its language (domain/zh.ts). */
export interface Study {
  pairId: string;
  target: Target;
  /** `lang` of a text in the studied language */
  textLang: TextLang;
  voice: Voice;
  /** sprint 11 (MyLanguages.pairs[].voice): the voice of the pair — server (tts), device, null (К7); no field — server */
  pairVoice: PairVoice;
  labels: CourseLevelLabels | null;
  features: PairFeatures;
  /** «HSK 1» / «A1» */
  level(band: Band): string;
  /** the bands of the course of the pair (filters of levels): with labels — only the labelled ones (zh-core: A0–B1, no
   *  B2), without — every band (English, as before) */
  bands: readonly Band[];
}

const ALL_BANDS: readonly Band[] = ["A0", "A1", "A2", "B1", "B2"];

/** Sprint 11: the bands of a course without level labels that is shorter than A0–B2 (uz-core: A0–B1, PLAN «Объём»). */
const SHORT_COURSES: Partial<Record<Target, readonly Band[]>> = { uz: ["A0", "A1", "A2", "B1"] };

/** The bands of a course by its level labels: none — all (English; sprint 11 — Uzbek A0–B1); some — only those (a band
 *  without a label is not in the course). */
export function courseBands(labels: CourseLevelLabels | null | undefined, target: Target = "en"): readonly Band[] {
  if (!labels) return SHORT_COURSES[target] ?? ALL_BANDS;
  const own = ALL_BANDS.filter((b) => !!labels[b]);
  return own.length ? own : ALL_BANDS;
}

export function useStudy(): Study {
  const { plan, langs } = useApp();
  const { l } = useI18n();
  const pairId = plan?.course_pair ?? "ru-en";
  return useMemo(() => {
    const row = langs?.pairs.find((p) => p.pair_id === pairId) ?? null;
    // sprint 11: the target of the row as it is (en | zh | uz; another one — English, R3)
    const target = row ? targetOf(row.target) : targetOfPair(pairId);
    const labels = row?.level_labels ?? null;
    return {
      pairId,
      target,
      textLang: textLangOf(target),
      voice: voiceOf(target),
      pairVoice: row && row.voice !== undefined ? row.voice : "server",
      labels,
      features: row?.features ?? defaultFeatures(target),
      level: (band: Band) => levelLabel(band, labels, l),
      bands: courseBands(labels, target),
    };
  }, [pairId, langs, l]);
}
