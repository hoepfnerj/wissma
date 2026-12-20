// Shared mutable state of the live view (created in index.ts, passed to the helpers).
import type { LiveSocket } from "../../../common";
import type { QuestionSet, SetSummary, TeacherState } from "../../../types";

export interface LiveCtx {
  sets: SetSummary[];
  setCache: Map<number, QuestionSet>;
  /** latest state pushed by the server */
  st: TeacherState | null;
  socket: LiveSocket | null;
  deadline: number;
  ticker: ReturnType<typeof setInterval> | null;
  quickCorrect: number | null;
  /** animate the "round over" banner only once */
  justClosed: boolean;
  /** question index clicked in the list (preview, not started yet) */
  picked: number | null;
  duration: number;
  /** chosen when the first state (with course_id) arrives */
  setId: number | null;
  courseId: number | null;
  send(msg: Record<string, unknown>): void;
}
