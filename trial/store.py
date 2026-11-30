from collections.abc import Sequence
from dataclasses import dataclass
import sqlite3

from issue.issued_cards import IssuedCardStore, IssuedSet


class TrialNotFound(LookupError):
    pass


class TrialStructureError(ValueError):
    pass


class TrialConflict(ValueError):
    """展示或定稿冲突（HTTP 409）。"""

    def __init__(self, message: str, *, trial_id: int | None = None,
                 eligible: Sequence[int] = ()):
        super().__init__(message)
        self.trial_id = trial_id
        self.eligible = tuple(eligible)


@dataclass(frozen=True)
class TrialCard:
    position: int
    card_id: int
    name: str
    first_body: str
    second_body: str

    @property
    def shared(self) -> bool:
        return self.first_body == self.second_body

    def body_of(self, number: int, first_number: int, second_number: int) -> str:
        return self.first_body if number == first_number else self.second_body


@dataclass(frozen=True)
class TrialReading:
    card_id: int
    position: int
    source_number: int
    body: str
    op_id: int


@dataclass(frozen=True)
class TrialRound:
    trial_id: int
    lesson_id: str
    first_number: int
    second_number: int
    chosen_number: int | None
    completion_number: int | None
    cards: tuple[TrialCard, ...]
    readings: tuple[TrialReading, ...]

    @property
    def finalized(self) -> bool:
        return self.chosen_number is not None

    def card(self, card_id: int) -> TrialCard:
        for card in self.cards:
            if card.card_id == card_id:
                return card
        raise TrialConflict(f'原卡 {card_id} 不在本试读轮次中', trial_id=self.trial_id)

    def reading(self, card_id: int) -> TrialReading | None:
        for reading in self.readings:
            if reading.card_id == card_id:
                return reading
        return None

    def eligible_numbers(self) -> tuple[int, ...]:
        """与全部已记实读相容的原签件。"""
        eligible = []
        for number in (self.first_number, self.second_number):
            if all(reading.body == self.card(reading.card_id).body_of(
                    number, self.first_number, self.second_number)
                   for reading in self.readings):
                eligible.append(number)
        return tuple(eligible)


@dataclass(frozen=True)
class ShownReading:
    op_id: int
    trial_id: int
    reading: TrialReading


@dataclass(frozen=True)
class FinalizedTrial:
    op_id: int
    trial: TrialRound
    completion_number: int


@dataclass(frozen=True)
class OperationReplay:
    op_id: int
    trial_id: int
    kind: str
    fingerprint: str


@dataclass(frozen=True)
class Completion:
    completion_number: int
    trial_id: int
    chosen_number: int
    readings: tuple[TrialReading, ...]


class TrialStore:
    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection
        self.issued = IssuedCardStore(connection)

    def _load_issued(self, number: int) -> IssuedSet:
        snapshot = self.issued.load_snapshot(number)
        if snapshot is None:
            raise TrialNotFound(f'领取号 {number} 未找到，无法开试读')
        return snapshot

    def open_round(self, lesson_id: str, first_number: int, second_number: int) -> TrialRound:
        if first_number == second_number:
            raise TrialStructureError('试读须选择两份不同的原签件')
        left, right = (self._load_issued(number) for number in (first_number, second_number))
        if left.lesson_id != lesson_id or right.lesson_id != lesson_id or left.lesson_id != right.lesson_id:
            raise TrialStructureError('两份签件必须属于同一班次')
        if len(left.cards) != len(right.cards):
            raise TrialStructureError('两份签件的位置和原卡号顺序不一致，无法对开试读')
        paired = tuple(zip(left.cards, right.cards, strict=True))
        if any(a.position != b.position or a.card_id != b.card_id for a, b in paired):
            raise TrialStructureError('两份签件的位置和原卡号顺序不一致，无法对开试读')
        low, high = sorted((first_number, second_number))
        existing = self.connection.execute(
            'SELECT trial_id FROM trial_rounds WHERE first_number = ? AND second_number = ?',
            (low, high),
        ).fetchone()
        if existing is not None:
            return self.get_round(existing[0])
        cursor = self.connection.execute(
            'INSERT INTO trial_rounds(lesson_id, first_number, second_number) VALUES (?, ?, ?)',
            (lesson_id, low, high),
        )
        trial_id = cursor.lastrowid
        first_at_low = low == first_number
        self.connection.executemany(
            'INSERT INTO trial_cards(trial_id, position, card_id, name, first_body, second_body) '
            'VALUES (?, ?, ?, ?, ?, ?)',
            ((trial_id, a.position, a.card_id, a.name,
              a.text if first_at_low else b.text, b.text if first_at_low else a.text)
             for a, b in paired),
        )
        return self.get_round(trial_id)

    def get_round(self, trial_id: int) -> TrialRound:
        row = self.connection.execute(
            'SELECT trial_id, lesson_id, first_number, second_number, chosen_number, completion_number '
            'FROM trial_rounds WHERE trial_id = ?',
            (trial_id,),
        ).fetchone()
        if row is None:
            raise TrialNotFound(f'试读号 {trial_id} 未找到')
        cards = tuple(
            TrialCard(*values) for values in self.connection.execute(
                'SELECT position, card_id, name, first_body, second_body '
                'FROM trial_cards WHERE trial_id = ? ORDER BY position', (trial_id,))
        )
        readings = tuple(
            TrialReading(*values) for values in self.connection.execute(
                'SELECT card_id, position, source_number, body, op_id '
                'FROM trial_readings WHERE trial_id = ? ORDER BY position', (trial_id,))
        )
        return TrialRound(*row, cards, readings)

    def list_rounds(self, lesson_id: str) -> tuple[TrialRound, ...]:
        rows = self.connection.execute(
            'SELECT trial_id FROM trial_rounds WHERE lesson_id = ? ORDER BY trial_id', (lesson_id,))
        return tuple(self.get_round(trial_id) for (trial_id,) in rows)

    def reserve_operation_ids(self, count: int) -> int:
        """原子预留 count 个建议操作号，返回起始号；GET 在请求事务内推进水位。"""
        self.connection.execute(
            'INSERT INTO trial_op_watermark(watermark_id, high_value) VALUES (1, 0) '
            'ON CONFLICT(watermark_id) DO NOTHING'
        )
        self.connection.execute(
            'UPDATE trial_op_watermark SET high_value = high_value + ? WHERE watermark_id = 1',
            (count,),
        )
        high = self.connection.execute(
            'SELECT high_value FROM trial_op_watermark WHERE watermark_id = 1'
        ).fetchone()[0]
        return high - count + 1

    def _replay(self, op_id: int, fingerprint: str) -> OperationReplay | None:
        row = self.connection.execute(
            'SELECT kind, fingerprint, trial_id FROM trial_operations WHERE op_id = ?',
            (op_id,),
        ).fetchone()
        if row is None:
            return None
        kind, stored_print, trial_id = row
        if stored_print != fingerprint:
            raise TrialConflict('同一操作号已用于不同参数，不能改参复领', trial_id=trial_id)
        return OperationReplay(op_id, trial_id, kind, fingerprint)

    def show(self, trial_id: int, op_id: int, card_id: int,
             source_number: int) -> ShownReading | OperationReplay:
        trial = self.get_round(trial_id)
        fingerprint = f'show|{trial_id}|{card_id}|{source_number}'
        replay = self._replay(op_id, fingerprint)
        if replay is not None:
            return replay
        card = trial.card(card_id)
        if source_number not in (trial.first_number, trial.second_number):
            raise TrialConflict('所选签件不在本试读轮次中', trial_id=trial_id)
        body = card.body_of(source_number, trial.first_number, trial.second_number)
        if trial.finalized:
            chosen_body = card.body_of(trial.chosen_number, trial.first_number, trial.second_number)
            if body != chosen_body:
                raise TrialConflict(
                    '试读已定稿，只可新展所选原件的读法', trial_id=trial_id,
                    eligible=(trial.chosen_number,))
        else:
            eligible = trial.eligible_numbers()
            projected = [reading for reading in trial.readings if reading.card_id != card_id]
            projected.append(TrialReading(card_id, card.position, source_number, body, op_id))
            kept = tuple(
                number for number in (trial.first_number, trial.second_number)
                if all(reading.body == trial.card(reading.card_id).body_of(
                    number, trial.first_number, trial.second_number) for reading in projected)
            )
            if not kept:
                raise TrialConflict('展示与已记实读冲突，本件不展示、不记实读',
                                    trial_id=trial_id, eligible=eligible)
        self.connection.execute(
            'INSERT INTO trial_readings(trial_id, card_id, position, source_number, body, op_id) '
            'VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(trial_id, card_id) DO UPDATE SET '
            'position = excluded.position, source_number = excluded.source_number, '
            'body = excluded.body, op_id = excluded.op_id',
            (trial_id, card_id, card.position, source_number, body, op_id),
        )
        self.connection.execute(
            'INSERT INTO trial_operations(op_id, trial_id, kind, fingerprint) VALUES (?, ?, ?, ?)',
            (op_id, trial_id, 'show', fingerprint),
        )
        return ShownReading(op_id, trial_id, TrialReading(card_id, card.position, source_number, body, op_id))

    def finalize(self, trial_id: int, op_id: int,
                 chosen_number: int) -> FinalizedTrial | OperationReplay:
        trial = self.get_round(trial_id)
        fingerprint = f'finalize|{trial_id}|{chosen_number}'
        replay = self._replay(op_id, fingerprint)
        if replay is not None:
            return replay
        if chosen_number not in (trial.first_number, trial.second_number):
            raise TrialConflict('定稿须选择本试读轮次中的一份原签件', trial_id=trial_id)
        if trial.finalized:
            raise TrialConflict('试读已定稿，不能再次定稿', trial_id=trial_id,
                                eligible=(trial.chosen_number,))
        eligible = trial.eligible_numbers()
        if chosen_number not in eligible:
            raise TrialConflict('所选原件与已记实读不相容，不能定稿',
                                trial_id=trial_id, eligible=eligible)
        cursor = self.connection.execute(
            'INSERT INTO trial_completions(trial_id, chosen_number) VALUES (?, ?)',
            (trial_id, chosen_number),
        )
        completion_number = cursor.lastrowid
        self.connection.executemany(
            'INSERT INTO completion_readings(completion_number, position, card_id, name, body) '
            'VALUES (?, ?, ?, ?, ?)',
            ((completion_number, card.position, card.card_id, card.name,
              card.body_of(chosen_number, trial.first_number, trial.second_number))
             for card in trial.cards),
        )
        updated = self.connection.execute(
            'UPDATE trial_rounds SET chosen_number = ?, completion_number = ? '
            'WHERE trial_id = ? AND chosen_number IS NULL',
            (chosen_number, completion_number, trial_id),
        )
        if updated.rowcount != 1:
            raise TrialConflict('试读已定稿，不能再次定稿', trial_id=trial_id)
        self.connection.execute(
            'INSERT INTO trial_operations(op_id, trial_id, kind, fingerprint) VALUES (?, ?, ?, ?)',
            (op_id, trial_id, 'finalize', fingerprint),
        )
        return FinalizedTrial(op_id, self.get_round(trial_id), completion_number)

    def get_completion(self, completion_number: int) -> Completion:
        row = self.connection.execute(
            'SELECT trial_id, chosen_number FROM trial_completions WHERE completion_number = ?',
            (completion_number,),
        ).fetchone()
        if row is None:
            raise TrialNotFound(f'结课号 {completion_number} 未找到')
        trial_id, chosen_number = row
        readings = tuple(
            TrialReading(card_id, position, chosen_number, body, 0)
            for position, card_id, _name, body in self.connection.execute(
                'SELECT position, card_id, name, body FROM completion_readings '
                'WHERE completion_number = ? ORDER BY position', (completion_number,))
        )
        return Completion(completion_number, trial_id, chosen_number, readings)

    def operation_trial(self, op_id: int) -> int | None:
        row = self.connection.execute(
            'SELECT trial_id FROM trial_operations WHERE op_id = ?', (op_id,)).fetchone()
        return None if row is None else row[0]
