BEGIN IMMEDIATE;

CREATE TABLE IF NOT EXISTS lessons (
    lesson_id TEXT PRIMARY KEY,
    title TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cues (
    card_id INTEGER PRIMARY KEY,
    lesson_id TEXT NOT NULL REFERENCES lessons(lesson_id),
    source_key TEXT NOT NULL,
    name TEXT NOT NULL,
    original TEXT NOT NULL,
    UNIQUE (lesson_id, source_key)
);
CREATE TABLE IF NOT EXISTS cue_order (
    lesson_id TEXT NOT NULL REFERENCES lessons(lesson_id),
    position INTEGER NOT NULL CHECK (position >= 1),
    card_id INTEGER NOT NULL REFERENCES cues(card_id),
    PRIMARY KEY (lesson_id, position),
    UNIQUE (lesson_id, card_id)
);
CREATE TABLE IF NOT EXISTS draft_cards (
    card_id INTEGER PRIMARY KEY REFERENCES cues(card_id),
    body TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK (revision >= 0)
);
CREATE TABLE IF NOT EXISTS draft_revisions (
    card_id INTEGER NOT NULL REFERENCES draft_cards(card_id),
    version INTEGER NOT NULL CHECK (version >= 1),
    start_offset INTEGER NOT NULL CHECK (start_offset >= 0),
    end_offset INTEGER NOT NULL CHECK (end_offset >= start_offset),
    replacement TEXT NOT NULL,
    source TEXT NOT NULL,
    PRIMARY KEY (card_id, version)
);
CREATE TABLE IF NOT EXISTS proofs (
    proof_id INTEGER PRIMARY KEY,
    lesson_id TEXT NOT NULL REFERENCES lessons(lesson_id),
    left_id INTEGER NOT NULL REFERENCES draft_cards(card_id),
    right_id INTEGER NOT NULL REFERENCES draft_cards(card_id),
    left_revision INTEGER NOT NULL,
    right_revision INTEGER NOT NULL,
    left_text TEXT NOT NULL,
    right_text TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 0,
    separated INTEGER NOT NULL DEFAULT 0 CHECK (separated IN (0, 1)),
    CHECK (left_id <> right_id)
);
CREATE INDEX IF NOT EXISTS proof_left_active ON proofs(left_id) WHERE separated = 0;
CREATE INDEX IF NOT EXISTS proof_right_active ON proofs(right_id) WHERE separated = 0;
CREATE TABLE IF NOT EXISTS proof_edits (
    proof_id INTEGER NOT NULL REFERENCES proofs(proof_id),
    version INTEGER NOT NULL,
    start_offset INTEGER NOT NULL,
    end_offset INTEGER NOT NULL,
    replacement TEXT NOT NULL,
    left_start INTEGER,
    left_end INTEGER,
    right_start INTEGER,
    right_end INTEGER,
    CHECK ((left_start IS NULL) = (left_end IS NULL)),
    CHECK ((right_start IS NULL) = (right_end IS NULL)),
    CHECK (left_start IS NOT NULL OR right_start IS NOT NULL),
    PRIMARY KEY (proof_id, version)
);
CREATE TABLE IF NOT EXISTS pending_replacements (
    pending_id INTEGER PRIMARY KEY,
    proof_id INTEGER NOT NULL UNIQUE REFERENCES proofs(proof_id),
    left_id INTEGER NOT NULL REFERENCES draft_cards(card_id),
    right_id INTEGER NOT NULL REFERENCES draft_cards(card_id),
    left_revision INTEGER NOT NULL,
    right_revision INTEGER NOT NULL,
    left_start INTEGER NOT NULL,
    left_end INTEGER NOT NULL CHECK (left_end > left_start),
    right_start INTEGER NOT NULL,
    right_end INTEGER NOT NULL CHECK (right_end > right_start),
    replacement TEXT NOT NULL,
    target_id INTEGER REFERENCES draft_cards(card_id),
    CHECK (left_id <> right_id),
    CHECK (target_id IS NULL OR target_id IN (left_id, right_id))
);
CREATE INDEX IF NOT EXISTS pending_left_open ON pending_replacements(left_id) WHERE target_id IS NULL;
CREATE INDEX IF NOT EXISTS pending_right_open ON pending_replacements(right_id) WHERE target_id IS NULL;
CREATE TABLE IF NOT EXISTS issued_sets (
    number INTEGER PRIMARY KEY,
    lesson_id TEXT NOT NULL REFERENCES lessons(lesson_id)
);
CREATE TABLE IF NOT EXISTS issued_cards (
    number INTEGER NOT NULL REFERENCES issued_sets(number),
    position INTEGER NOT NULL CHECK (position >= 1),
    card_id INTEGER NOT NULL REFERENCES cues(card_id),
    name TEXT NOT NULL,
    body TEXT NOT NULL,
    PRIMARY KEY (number, position),
    UNIQUE (number, card_id)
);

-- 试读轮次：同一班次、原卡号与位置顺序均相同的两份原签件对开。
CREATE TABLE IF NOT EXISTS trial_rounds (
    trial_id INTEGER PRIMARY KEY,
    lesson_id TEXT NOT NULL REFERENCES lessons(lesson_id),
    first_number INTEGER NOT NULL REFERENCES issued_sets(number),
    second_number INTEGER NOT NULL REFERENCES issued_sets(number),
    chosen_number INTEGER REFERENCES issued_sets(number),
    completion_number INTEGER,
    CHECK (first_number < second_number),
    CHECK (chosen_number IS NULL OR chosen_number IN (first_number, second_number))
);
CREATE UNIQUE INDEX IF NOT EXISTS trial_pair ON trial_rounds(first_number, second_number);
CREATE TABLE IF NOT EXISTS trial_cards (
    trial_id INTEGER NOT NULL REFERENCES trial_rounds(trial_id),
    position INTEGER NOT NULL CHECK (position >= 1),
    card_id INTEGER NOT NULL REFERENCES cues(card_id),
    name TEXT NOT NULL,
    first_body TEXT NOT NULL,
    second_body TEXT NOT NULL,
    PRIMARY KEY (trial_id, position),
    UNIQUE (trial_id, card_id)
);
-- 实读：展示一经受理即落账，回包丢失也保留；同轮同卡只记最新一次。
CREATE TABLE IF NOT EXISTS trial_readings (
    trial_id INTEGER NOT NULL REFERENCES trial_rounds(trial_id),
    card_id INTEGER NOT NULL REFERENCES cues(card_id),
    position INTEGER NOT NULL,
    source_number INTEGER NOT NULL,
    body TEXT NOT NULL,
    op_id INTEGER NOT NULL,
    PRIMARY KEY (trial_id, card_id),
    UNIQUE (trial_id, op_id)
);
-- 操作号台账：同号同参复领原结果，同号改参冲突；支撑断联后的查回与续办。
CREATE TABLE IF NOT EXISTS trial_operations (
    op_id INTEGER PRIMARY KEY,
    trial_id INTEGER NOT NULL REFERENCES trial_rounds(trial_id),
    kind TEXT NOT NULL CHECK (kind IN ('show', 'finalize')),
    fingerprint TEXT NOT NULL,
    UNIQUE (op_id, fingerprint)
);
-- 操作号水位：渲染试读页时预留一段建议号，保证跨轮次、跨表单、跨重开都不重复。
CREATE TABLE IF NOT EXISTS trial_op_watermark (
    watermark_id INTEGER PRIMARY KEY CHECK (watermark_id = 1),
    high_value INTEGER NOT NULL
);
-- 结课件：定稿后冻结，后续展示不改变结课件；结课号全库唯一。
CREATE TABLE IF NOT EXISTS trial_completions (
    completion_number INTEGER PRIMARY KEY,
    trial_id INTEGER NOT NULL UNIQUE REFERENCES trial_rounds(trial_id),
    chosen_number INTEGER NOT NULL REFERENCES issued_sets(number)
);
CREATE TABLE IF NOT EXISTS completion_readings (
    completion_number INTEGER NOT NULL REFERENCES trial_completions(completion_number),
    position INTEGER NOT NULL CHECK (position >= 1),
    card_id INTEGER NOT NULL REFERENCES cues(card_id),
    name TEXT NOT NULL,
    body TEXT NOT NULL,
    PRIMARY KEY (completion_number, position)
);

COMMIT;
