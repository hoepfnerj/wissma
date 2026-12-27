// Message shapes of the student websocket (see app/live/snapshots.py `student_state`).

export interface StudentDevice {
  id: string;
  secret: string;
  nickname: string;
  emoji: string;
  recovery?: string; // recovery code as shown to the student (ABCD-EFGH); missing on iPads from before codes
}

export interface StudentMe {
  nickname: string;
  emoji: string;
}

export interface StudentCourse {
  name: string;
  teacher: string;
}

export interface BoardRow {
  nickname: string;
  emoji: string;
  points: number;
  rank: number;
  crown: number; // 0 = none, 1-3 = gold/silver/bronze
  me: boolean;
}

export interface StudentRound {
  id: number;
  idx: number;
  kind: string;
  text: string;
  options: string[];
  my_answer: number | null;
  close_reason: string | null;
  correct?: number | null;  // only when revealed
  explanation?: string;     // only when revealed and shown
}

export type StudentPhase = "idle" | "lobby" | "open" | "closed" | "revealed";

export interface StudentState {
  type: "state";
  version?: string;           // frontend release of the server (see maybeReload)
  phase: StudentPhase;
  me: StudentMe;
  lang?: string;              // language of the school of the lesson / last joined course
  courses?: StudentCourse[];  // idle
  course?: string;
  teacher?: string;
  school?: string;
  score?: number;
  board?: BoardRow[];
  recap?: { id: number; points: number; total: number; rank?: number | null; rank_before?: number | null }; // idle, right after a lesson ended
  has_rounds?: boolean;       // lobby
  remaining_ms?: number;      // open
  duration_ms?: number;       // open
  paused?: boolean;           // open
  round?: StudentRound;
}

export interface StudentErrorMessage {
  type: "error";
  code?: string;
}

export type StudentMessage = StudentState | StudentErrorMessage;

/** Answer sent to the server and kept until confirmed. */
export interface PendingAnswer {
  round_id: number;
  option: number;
}
