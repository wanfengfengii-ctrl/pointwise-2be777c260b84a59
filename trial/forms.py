from workspace.forms import Fields, object_id, one


def parse_trial_open_form(fields: Fields) -> tuple[str, int, int]:
    return one(fields, 'lesson'), object_id(fields, 'first'), object_id(fields, 'second')


def parse_trial_show_form(fields: Fields) -> tuple[int, int, int, int]:
    return (object_id(fields, 'trial'), object_id(fields, 'op'),
            object_id(fields, 'card'), object_id(fields, 'source'))


def parse_trial_finalize_form(fields: Fields) -> tuple[int, int, int]:
    return object_id(fields, 'trial'), object_id(fields, 'op'), object_id(fields, 'chosen')
