import sqlite3

from trial.forms import (
    parse_trial_finalize_form, parse_trial_open_form, parse_trial_show_form,
)
from trial.pages import (
    render_completion, render_operation_pending, render_operation_replay,
    render_trial_conflict, render_trial_root, render_trial_round,
)
from trial.store import (
    FinalizedTrial, OperationReplay, ShownReading, TrialConflict, TrialStore,
)
from workspace.forms import Fields


class TrialActions:
    def __init__(self, connection: sqlite3.Connection):
        self.store = TrialStore(connection)

    def root_page(self, lesson_id: str, message: str = '') -> str:
        return render_trial_root(lesson_id, self.store.list_rounds(lesson_id), message)

    def round_page(self, trial_id: int, message: str = '') -> str:
        trial = self.store.get_round(trial_id)
        form_count = len(trial.cards) + (0 if trial.finalized else 1)
        base = self.store.reserve_operation_ids(form_count)
        return render_trial_round(trial, base, message)

    def open_round(self, fields: Fields) -> str:
        lesson_id, first, second = parse_trial_open_form(fields)
        trial = self.store.open_round(lesson_id, first, second)
        return self.round_page(trial.trial_id)

    def show(self, fields: Fields) -> str:
        trial_id, op_id, card_id, source = parse_trial_show_form(fields)
        result = self.store.show(trial_id, op_id, card_id, source)
        if isinstance(result, OperationReplay):
            return render_operation_replay(op_id, result.trial_id, result.kind)
        assert isinstance(result, ShownReading)
        return self.round_page(trial_id)

    def finalize(self, fields: Fields) -> str:
        trial_id, op_id, chosen = parse_trial_finalize_form(fields)
        result = self.store.finalize(trial_id, op_id, chosen)
        if isinstance(result, OperationReplay):
            return render_operation_replay(op_id, result.trial_id, result.kind)
        assert isinstance(result, FinalizedTrial)
        return self.round_page(trial_id)

    def operation_page(self, op_id: int | None) -> str:
        if op_id is None:
            return ('<h1>操作号查回</h1>'
                    '<form id="op-lookup" method="get" action="/trial-op">'
                    '<label>操作号 <input name="op" type="number" min="1" required></label>'
                    '<button type="submit">查回/续办</button></form>')
        trial_id = self.store.operation_trial(op_id)
        if trial_id is None:
            return render_operation_pending(op_id)
        row = self.store.connection.execute(
            'SELECT kind FROM trial_operations WHERE op_id = ?', (op_id,)).fetchone()
        return render_operation_replay(op_id, trial_id, row[0])

    def completion_page(self, completion_number: int | None) -> str:
        if completion_number is None:
            return ('<h1>按结课号查回</h1>'
                    '<form id="completion-lookup" method="get" action="/completion">'
                    '<label>结课号 <input name="number" type="number" min="1" required></label>'
                    '<button type="submit">查回结课件</button></form>')
        return render_completion(self.store.get_completion(completion_number))

    def conflict_page(self, error: TrialConflict) -> str:
        return render_trial_conflict(str(error), error.eligible, error.trial_id)
