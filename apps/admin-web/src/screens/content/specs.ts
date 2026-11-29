/** Editors of every content kind for the shared Workspace (life cycle, versions, issues). */
import type { ContentKind } from "@tilhero/contracts/content";
import { LessonDifficulty } from "./LessonDifficulty";
import { LessonEditor, LessonPreview } from "./LessonEditor";
import { ExerciseEditor, MediaEditor, mediaGate } from "./MediaEditor";
import { ReadingEditor, ReadingPreview } from "./ReadingEditor";
import { RubricEditor } from "./RubricEditor";
import { ScenarioEditor, scenarioGate } from "./ScenarioEditor";
import { CourseEditor, ModuleEditor, SkillEditor } from "./StructureEditors";
import { WordSetEditor, WordSetPreview } from "./WordSetEditor";
import type { KindSpec } from "./Workspace";

export const SPECS: Readonly<Record<ContentKind, KindSpec>> = {
  course: { kind: "course", Editor: CourseEditor },
  module: { kind: "module", Editor: ModuleEditor },
  skill: { kind: "skill", Editor: SkillEditor },
  // sprint 9: «Сложность» of the lesson card — «Слишком сложно» and «Как вам урок?» of learners
  lesson: { kind: "lesson", Editor: LessonEditor, Preview: LessonPreview, Panel: LessonDifficulty },
  rubric: { kind: "rubric", Editor: RubricEditor },
  scenario: { kind: "scenario", Editor: ScenarioEditor, gate: scenarioGate },
  media_asset: { kind: "media_asset", Editor: MediaEditor, gate: mediaGate },
  media_exercise: { kind: "media_exercise", Editor: ExerciseEditor },
  // sprint 5: reading texts — the same life cycle (draft → review by another methodist → publication → archive)
  reading: { kind: "reading", Editor: ReadingEditor, Preview: ReadingPreview },
  // sprint 9: word sets — the same life cycle; the preview draws the set and the word card of the Mini App
  word_set: { kind: "word_set", Editor: WordSetEditor, Preview: WordSetPreview },
};
