CREATE TABLE schools(
    id INTEGER PRIMARY KEY,
    name TEXT UNIQUE NOT NULL,
    language TEXT NOT NULL,               -- UI language of the school's teachers and students
    created_at INTEGER NOT NULL
);
-- Every teacher belongs to a school; courses, question sets, lessons and
-- results belong to the school through their teacher.
CREATE TABLE teachers(
    id INTEGER PRIMARY KEY,
    school_id INTEGER NOT NULL REFERENCES schools(id),
    name TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    created_at INTEGER NOT NULL
);
CREATE TABLE teacher_tokens(
    id INTEGER PRIMARY KEY,
    teacher_id INTEGER NOT NULL REFERENCES teachers(id),
    token_hash TEXT UNIQUE NOT NULL,
    label TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL,
    last_used INTEGER
);
CREATE TABLE setup_codes(
    code TEXT PRIMARY KEY,
    teacher_id INTEGER NOT NULL REFERENCES teachers(id),
    expires_at INTEGER NOT NULL
);
CREATE TABLE courses(
    id INTEGER PRIMARY KEY,
    teacher_id INTEGER NOT NULL REFERENCES teachers(id),
    name TEXT NOT NULL,
    subject TEXT NOT NULL DEFAULT '',     -- e.g. "Englisch"
    class_name TEXT NOT NULL DEFAULT '',  -- e.g. "7c"
    join_code TEXT UNIQUE NOT NULL,
    archived INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL
);
CREATE TABLE devices(
    id TEXT PRIMARY KEY,
    secret_hash TEXT NOT NULL,
    nickname TEXT UNIQUE NOT NULL,
    emoji TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    last_seen INTEGER
);
CREATE TABLE enrollments(
    course_id INTEGER NOT NULL REFERENCES courses(id),
    device_id TEXT NOT NULL REFERENCES devices(id),
    joined_at INTEGER NOT NULL,
    PRIMARY KEY(course_id, device_id)
);
CREATE TABLE question_sets(
    id INTEGER PRIMARY KEY,
    teacher_id INTEGER NOT NULL REFERENCES teachers(id),
    course_id INTEGER REFERENCES courses(id),
    title TEXT NOT NULL,
    questions TEXT NOT NULL DEFAULT '[]',
    lesson_date TEXT,                     -- YYYY-MM-DD
    updated_at INTEGER NOT NULL
);
CREATE TABLE sessions(
    id INTEGER PRIMARY KEY,
    course_id INTEGER NOT NULL REFERENCES courses(id),
    teacher_id INTEGER NOT NULL REFERENCES teachers(id),
    started_at INTEGER NOT NULL,
    ended_at INTEGER
);
CREATE TABLE rounds(
    id INTEGER PRIMARY KEY,
    session_id INTEGER NOT NULL REFERENCES sessions(id),
    idx INTEGER NOT NULL,
    question TEXT NOT NULL,
    opened_at INTEGER NOT NULL,
    closed_at INTEGER,
    revealed_at INTEGER,
    participants TEXT NOT NULL DEFAULT '[]'
);
CREATE TABLE answers(
    round_id INTEGER NOT NULL REFERENCES rounds(id),
    device_id TEXT NOT NULL,
    option_idx INTEGER NOT NULL,
    answered_at INTEGER NOT NULL,
    PRIMARY KEY(round_id, device_id)
);
CREATE INDEX idx_teachers_school ON teachers(school_id);
CREATE INDEX idx_enroll_device ON enrollments(device_id);
CREATE INDEX idx_sets_course ON question_sets(course_id);
CREATE INDEX idx_rounds_session ON rounds(session_id);
CREATE INDEX idx_answers_device ON answers(device_id);
