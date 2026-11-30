from collections.abc import Sequence
from html import escape

from trial.store import Completion, TrialRound
from workspace.cards import action_form, hidden, notice


def _option(number: int, label: str, selected: bool = False) -> str:
    return (f'<option value="{number}"{" selected" if selected else ""}>'
            f'{escape(label)} {number}</option>')


def render_trial_root(lesson_id: str, rounds: Sequence[TrialRound], message: str = '') -> str:
    open_form = action_form(
        'trial-open', '/trial',
        hidden('lesson', lesson_id)
        + '<label>第一份原签件领取号 <input name="first" type="number" min="1" required></label>'
        + '<label>第二份原签件领取号 <input name="second" type="number" min="1" required></label>',
        '对开试读',
    )
    if rounds:
        items = ''.join(
            f'<li><a data-trial-link="{trial.trial_id}" href="/trial?trial={trial.trial_id}">'
            f'试读 {trial.trial_id}：签件 {trial.first_number} 与 {trial.second_number}'
            + ('（已定稿）' if trial.finalized else '') + '</a></li>'
            for trial in rounds
        )
        history = f'<h2>本班试读轮次</h2><ul>{items}</ul>'
    else:
        history = ''
    return f'<h1>试读轮次</h1>{notice(message)}{open_form}{history}'


def _show_forms(trial: TrialRound, next_op: int) -> str:
    forms = []
    for index, card in enumerate(trial.cards):
        reading = trial.reading(card.card_id)
        if card.shared:
            options = _option(trial.first_number, '两件共有读法')
        else:
            options = (_option(trial.first_number, f'签件 {trial.first_number} 读法')
                       + _option(trial.second_number, f'签件 {trial.second_number} 读法'))
        if reading is not None:
            options = _option(reading.source_number, '当前实读', selected=True) + options
        fields = (hidden('trial', trial.trial_id) + hidden('op', next_op + index)
                  + hidden('card', card.card_id)
                  + f'<label>按卡选原件读法 <select name="source">{options}</select></label>')
        forms.append(
            f'<form id="show-{card.card_id}" method="post" action="/show" data-show-form="{card.card_id}">'
            f'{fields}<button type="submit">展示实读</button></form>'
        )
    return ''.join(forms)


def render_trial_round(trial: TrialRound, next_op: int, message: str = '') -> str:
    header = (f'<h1>试读 {trial.trial_id}</h1>{notice(message)}'
              f'<p data-trial="{trial.trial_id}" data-first="{trial.first_number}" '
              f'data-second="{trial.second_number}" data-chosen="{trial.chosen_number or ""}"'
              + (f' data-completion="{trial.completion_number}"' if trial.finalized else '')
              + f'>原签件 {trial.first_number} 与 {trial.second_number}，'
              + (f'已定稿所选原件 {trial.chosen_number}，结课号 {trial.completion_number}'
                 if trial.finalized else '尚未定稿') + '</p>')
    card_blocks = []
    for card in trial.cards:
        reading = trial.reading(card.card_id)
        actual = ''
        if reading is not None:
            actual = (f'<p>实读：<span data-actual="{card.card_id}" data-position="{card.position}" '
                      f'data-source="{reading.source_number}">{escape(reading.body)}</span></p>')
        kind = '共有' if card.shared else '异文'
        card_blocks.append(
            f'<section data-trial-card="{card.card_id}" data-position="{card.position}" '
            f'data-shared="{int(card.shared)}"><h2>{card.position}. {escape(card.name)} · '
            f'原卡 {card.card_id}（{kind}）</h2>'
            f'<p>签件 {trial.first_number}：<span data-option-text="{card.card_id}" '
            f'data-source="{trial.first_number}">{escape(card.first_body)}</span></p>'
            f'<p>签件 {trial.second_number}：<span data-option-text="{card.card_id}" '
            f'data-source="{trial.second_number}">{escape(card.second_body)}</span></p>{actual}</section>'
        )
    body = header + ''.join(card_blocks)
    if not trial.finalized:
        chosen = ''.join(
            _option(number, f'原签件 {number} 定稿')
            for number in (trial.first_number, trial.second_number)
        )
        finalize = action_form(
            'finalize', '/finalize',
            hidden('trial', trial.trial_id) + hidden('op', next_op + len(trial.cards))
            + f'<label>凭试读号申请定稿，选择原件 <select name="chosen">{chosen}</select></label>',
            '申请定稿',
        )
    else:
        finalize = ''
    lookup = (
        '<form id="op-lookup" method="get" action="/trial-op">'
        '<label>操作号查回 <input name="op" type="number" min="1" required></label>'
        '<button type="submit">查回/续办</button></form>'
    )
    return body + _show_forms(trial, next_op) + finalize + lookup


def render_trial_conflict(message: str, eligible: Sequence[int], trial_id: int | None) -> str:
    listing = ''
    if eligible:
        items = ''.join(f'<li data-eligible="{number}">可选原签件 {number}</li>' for number in eligible)
        listing = f'<ul data-eligible-list>{items}</ul>'
    link = f'<p><a href="/trial?trial={trial_id}">返回试读 {trial_id}</a></p>' if trial_id else ''
    return (f'<h1 data-trial-conflict="1">试读办理冲突</h1>{notice(message)}{listing}{link}'
            '<p>冲突未展示正文，也未记实读。</p>')


def render_operation_pending(op_id: int) -> str:
    return (f'<h1>操作号 {op_id}</h1>'
            f'<p data-op-state="pending" data-op="{op_id}">交接失答，状态待核。</p>'
            '<p>若请求尚未受理，可用同一操作号与相同参数续办；两件共有的读法仍可展示。</p>')


def render_operation_replay(op_id: int, trial_id: int, kind: str) -> str:
    label = '展示实读' if kind == 'show' else '定稿'
    return (f'<h1>操作号 {op_id}</h1>'
            f'<p data-op-state="replayed" data-op="{op_id}" data-trial="{trial_id}">'
            f'该操作已受理（{label}），同号同参复领原结果。</p>'
            f'<p><a href="/trial?trial={trial_id}">打开试读 {trial_id}</a></p>')


def render_completion(completion: Completion) -> str:
    cards = ''.join(
        f'<section><h2>{reading.position}. 原卡 {reading.card_id}</h2>'
        f'<div class="body" data-completion-reading="{reading.card_id}" '
        f'data-position="{reading.position}">{escape(reading.body)}</div></section>'
        for reading in completion.readings
    )
    return (f'<h1>结课号 {completion.completion_number}</h1>'
            f'<p data-completion="{completion.completion_number}" data-trial="{completion.trial_id}" '
            f'data-chosen="{completion.chosen_number}">试读 {completion.trial_id} 定稿所选原签件 '
            f'{completion.chosen_number}，结课件按定稿所据实读冻结，后来展示不改变本件。</p>{cards}')
