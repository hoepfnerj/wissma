// Shapes of the JSON the server sends (see app/routes/* and app/live/*).

// ---------------------------------------------------------------- teacher API
export interface Teacher {
  id: number;
  name: string;
  school: string;
  lang: string; // language of the school
  default_course_end: string | null; // YYYY-MM-DD: suggested end date for a new course (school default)
  ai: boolean; // the server can generate questions (Mistral key configured)
}

/** Final leaderboard of a course that has ended. */
export interface YearBoard {
  id: number;
  course_name: string;
  course_end: string;
  rows: { rank: number; nickname: string; emoji: string; points: number }[];
}

export interface Course {
  id: number;
  name: string;
  subject: string;
  class_name: string;
  end_date: string; // YYYY-MM-DD, the day after it the course is deleted
  join_code: string;
  /** number of enrolled student devices */
  devices: number;
  /** id of the running lesson, if any */
  session_id: number | null;
}

export interface CourseDevice {
  id: string;
  nickname: string;
  emoji: string;
  last_seen: number | null;
  joined_at: number;
  points: number; // in this course
}

export interface CourseDetail extends Omit<Course, "devices" | "session_id"> {
  devices: CourseDevice[];
}

/** Question as stored by the server: `options[correct]` is the right answer. */
export interface ApiQuestion {
  text: string;
  options: string[];
  correct: number;
  explanation: string;
}

export interface SetSummary {
  id: number;
  title: string;
  updated_at: number;
  /** YYYY-MM-DD */
  lesson_date: string | null;
  course_id: number | null;
  course: string | null;
  count: number;
}

export interface QuestionSet {
  id: number;
  title: string;
  questions: ApiQuestion[];
  course_id: number | null;
  lesson_date: string | null;
  updated_at: number;
}

export interface SessionRow {
  id: number;
  started_at: number;
  ended_at: number;
  course_id: number;
  course: string;
  rounds: number;
}

// ---------------------------------------------------------------- report
export type RoundKind = "set" | "abcd" | "tf";

export interface ReportRound {
  id: number;
  idx: number;
  kind: RoundKind;
  text: string;
  options: string[];
  correct: number | null;
  explanation: string;
  opened_at: number;
  counts: number[];
  answered: number;
  participants: number;
  correct_count: number | null;
  no_answer: string[];
}

export interface ReportCell {
  answer: string | null;
  ok: boolean | null;
  seconds: number | null;
}

export interface ReportDevice {
  nickname: string;
  emoji: string;
  /** one entry per round; null if the device did not take part */
  cells: (ReportCell | null)[];
}

export interface Report {
  id: number;
  course: string;
  teacher: string;
  course_id: number | null;
  started_at: number;
  ended_at: number | null;
  rounds: ReportRound[];
  devices: ReportDevice[];
}

// ---------------------------------------------------------------- live (teacher socket)
export type Phase = "lobby" | "open" | "closed" | "revealed";
export type CloseReason = "time" | "all" | "teacher";

export interface QuestionSource {
  set_id: number;
  index: number;
}

export interface TeacherDevice {
  id: string;
  nickname: string;
  emoji: string;
  online: boolean;
  answered: boolean;
}

export interface HistoryItem {
  id: number;
  idx: number;
  kind: RoundKind;
  text: string;
  source?: QuestionSource | null;
  answered: number;
  participants: number;
  correct_count: number | null;
}

export interface TeacherRound {
  id: number;
  idx: number;
  kind: RoundKind;
  text: string;
  options: string[];
  correct: number | null;
  explanation: string;
  source?: QuestionSource | null;
  answered: number;
  expected: number;
  show_explanation: boolean;
  close_reason: CloseReason | null;
  /** only after the round has been closed */
  counts?: number[];
  participants?: number;
  no_answer?: string[];
}

export interface TeacherState {
  type: "state";
  session_id: number;
  course: string;
  course_id: number;
  join_code: string;
  show_board: boolean;
  join_locked: boolean;
  phase: Phase;
  devices: TeacherDevice[];
  online: number;
  enrolled: number;
  history: HistoryItem[];
  round?: TeacherRound;
  /** while a round is open */
  remaining_ms?: number;
  duration_ms?: number;
  paused?: boolean;
}

/** Question the teacher sends to start a round (see app/live/questions.py). */
export interface StartMessage {
  cmd: "start";
  quick?: "abcd" | "tf";
  question?: ApiQuestion;
  duration: number;
  source?: QuestionSource;
  last?: boolean;
}

// ---------------------------------------------------------------- admin API
export interface AdminSchool {
  id: number;
  name: string;
  language: string;
  year_end: string | null;
  created_at: number;
  teachers: number;
}

export interface AdminTeacher {
  id: number;
  name: string;
  school_id: number;
  school: string;
  active: number;
  created_at: number;
  devices: number;
  courses: number;
  joined_at: number | null;   // first time a device was set up with the setup code
  last_active: number | null; // last time a teacher device used the app
}

/** Numbers of the admin's status tab (the same as exported at /metrics). */
export interface AdminStatus {
  version: string;
  python: string;
  started_at: number;      // Unix seconds
  uptime_seconds: number;
  counts: { schools: number; teachers: number; students: number; courses: number;
            question_sets: number; lessons: number; rounds: number; answers: number };
  activity: { last_teacher: number | null; last_student: number | null; last_lesson: number | null; // ms
              teachers_24h: number; teachers_7d: number; students_24h: number; students_7d: number };
  live: { lessons_running: number; rounds_open: number; students_connected: number; teacher_connections: number };
  server: { memory_bytes: number | null; cpu_seconds: number; threads: number; open_fds: number | null;
            load: number[] | null; db_bytes: number | null };
  ai: { enabled: boolean; ok: number; error: number; rate_limited: number };
  prometheus: boolean;
  websockets: { student: number; teacher: number };
  purged: { devices: number; lessons: number };
}

/** A student device in the admin's student list. */
export interface AdminStudent {
  id: string;
  nickname: string;
  emoji: string;
  created_at: number;
  last_active: number;  // last connection; registration if it never connected
  courses: number;
  schools: string[];
  online: boolean;
  points: number;       // correct answers in revealed rounds, all courses together
}

export interface SetupCode {
  code: string;
  link: string;
  expires_at: number;
}
