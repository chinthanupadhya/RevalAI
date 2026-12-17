# backend/app/db.py
"""
SQLite persistence layer for RevalAI (stdlib sqlite3, no extra dependency).

Stores every graded paper, every evaluation run (versioned so a paper can be
re-evaluated and the teacher can keep the best result), per-question results,
atomic predicate breakdowns, and teacher review actions — enabling cross-paper
analytics. The full report JSON is also retained verbatim on each evaluation row
for fidelity / replay.
"""

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Optional

from backend.app.config import BASE_DIR

DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "revalai.db"

_lock = threading.Lock()
_schema_ready = False


def _connect(db_path: Optional[Path] = None) -> sqlite3.Connection:
    path = Path(db_path) if db_path else DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


_SCHEMA = """
CREATE TABLE IF NOT EXISTS papers (
    submission_id TEXT PRIMARY KEY,
    student_name  TEXT,
    usn           TEXT,
    subject       TEXT,
    semester      INTEGER,
    page_files    TEXT,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS evaluations (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    submission_id    TEXT NOT NULL REFERENCES papers(submission_id) ON DELETE CASCADE,
    version          INTEGER NOT NULL,
    status           TEXT,
    original_total   REAL,
    suggested_total  REAL,
    final_total      REAL,
    recheck_count    INTEGER DEFAULT 0,
    cost_usd         REAL,
    is_best          INTEGER DEFAULT 0,
    approval_status  TEXT DEFAULT 'draft',
    approved_at      TEXT,
    approved_by      TEXT,
    raw_result       TEXT,
    created_at       TEXT NOT NULL,
    UNIQUE(submission_id, version)
);

CREATE TABLE IF NOT EXISTS question_results (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    evaluation_id     INTEGER NOT NULL REFERENCES evaluations(id) ON DELETE CASCADE,
    question_no       TEXT,
    max_marks         REAL,
    original_marks    REAL,
    suggested_marks   REAL,
    final_marks       REAL,
    flag              TEXT,
    evaluation_stage  TEXT,
    ocr_confidence    REAL,
    discrepancy_score REAL
);

CREATE TABLE IF NOT EXISTS atomic_breakdowns (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    question_result_id INTEGER NOT NULL REFERENCES question_results(id) ON DELETE CASCADE,
    predicate_id       TEXT,
    description        TEXT,
    weight             REAL,
    earned_marks       REAL,
    score_fraction     REAL,
    passed             INTEGER,
    confidence         REAL
);

CREATE TABLE IF NOT EXISTS reviews (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    evaluation_id   INTEGER NOT NULL REFERENCES evaluations(id) ON DELETE CASCADE,
    question_no     TEXT,
    action          TEXT,
    final_marks     REAL,
    override_reason TEXT,
    actor           TEXT,
    created_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS student_flags (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    evaluation_id INTEGER NOT NULL REFERENCES evaluations(id) ON DELETE CASCADE,
    usn           TEXT,
    question_no   TEXT,
    reason        TEXT,
    status        TEXT DEFAULT 'open',
    created_at    TEXT NOT NULL,
    resolved_at   TEXT
);

CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    email         TEXT UNIQUE,
    usn           TEXT UNIQUE,
    phone         TEXT,
    password_hash TEXT,
    role          TEXT NOT NULL DEFAULT 'student',
    display_name  TEXT,
    department    TEXT,
    is_active     INTEGER DEFAULT 1,
    created_at    TEXT NOT NULL,
    last_login_at TEXT
);

CREATE TABLE IF NOT EXISTS subject_assignments (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    subject TEXT NOT NULL,
    PRIMARY KEY (user_id, subject)
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    last_seen_at TEXT,
    revoked_at TEXT
);

CREATE TABLE IF NOT EXISTS otp_challenges (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    usn         TEXT,
    email       TEXT,
    code_hash   TEXT NOT NULL,
    expires_at  TEXT NOT NULL,
    attempts    INTEGER DEFAULT 0,
    consumed_at TEXT,
    created_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_evals_submission ON evaluations(submission_id);
CREATE INDEX IF NOT EXISTS idx_evals_best ON evaluations(submission_id, is_best);
CREATE INDEX IF NOT EXISTS idx_qr_evaluation ON question_results(evaluation_id);
CREATE INDEX IF NOT EXISTS idx_atomic_qr ON atomic_breakdowns(question_result_id);
CREATE INDEX IF NOT EXISTS idx_papers_usn ON papers(usn);
CREATE INDEX IF NOT EXISTS idx_papers_subject ON papers(subject);
CREATE INDEX IF NOT EXISTS idx_flags_status ON student_flags(status);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_otp_usn ON otp_challenges(usn);
"""


def init_db(db_path: Optional[Path] = None) -> None:
    """Create tables if missing (idempotent). Safe to call repeatedly."""
    global _schema_ready
    with _lock:
        conn = _connect(db_path)
        try:
            conn.executescript(_SCHEMA)
            # Idempotent column migrations for existing DBs.
            cols = {r[1] for r in conn.execute("PRAGMA table_info(evaluations)").fetchall()}
            if "approval_status" not in cols:
                conn.execute("ALTER TABLE evaluations ADD COLUMN approval_status TEXT DEFAULT 'draft'")
            if "approved_at" not in cols:
                conn.execute("ALTER TABLE evaluations ADD COLUMN approved_at TEXT")
            if "approved_by" not in cols:
                conn.execute("ALTER TABLE evaluations ADD COLUMN approved_by TEXT")
            rev_cols = {r[1] for r in conn.execute("PRAGMA table_info(reviews)").fetchall()}
            if "actor" not in rev_cols:
                conn.execute("ALTER TABLE reviews ADD COLUMN actor TEXT")
            user_cols = {r[1] for r in conn.execute("PRAGMA table_info(users)").fetchall()}
            if "phone" not in user_cols:
                conn.execute("ALTER TABLE users ADD COLUMN phone TEXT")
            conn.commit()
        finally:
            conn.close()
        _schema_ready = True


@contextmanager
def get_conn(db_path: Optional[Path] = None) -> Iterator[sqlite3.Connection]:
    """Yield a connection, ensuring the schema exists, and commit on success."""
    if not _schema_ready:
        init_db(db_path)
    conn = _connect(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
