import re
import unittest
from http.client import RemoteDisconnected

from catalog.lessons import Lesson
from tests.loopback import WebCase, running_app, sample_packet
from tests.trial_fixture import issue_pair, running_link
from workspace.application import create_app


def data_values(html: str, attr: str) -> list[str]:
    return re.findall(rf'{attr}="([^"]*)"', html)


def data_map(html: str, key_attr: str, value_attr: str) -> dict[str, str]:
    pattern = rf'{key_attr}="(\d+)"[^>]*{value_attr}="([^"]*)"'
    return dict(re.findall(pattern, html))


class TrialRoundTest(WebCase):
    def setUp(self):
        super().setUp()
        self.first, self.second = issue_pair(self.browser)

    def _open(self, first=None, second=None):
        root = self.browser.get('/trial')
        page = self.browser.submit(
            root, 'trial-open', first=self.first if first is None else first,
            second=self.second if second is None else second)
        self.assertEqual(page.status, 200)
        trial_id = int(data_values(page.html, r'data-trial(?!-)')[0])
        return trial_id, page

    def test_open_round_and_show_available_readings(self):
        trial_id, page = self._open()
        self.assertEqual(data_values(page.html, 'data-first'), [str(self.first)])
        self.assertEqual(data_values(page.html, 'data-second'), [str(self.second)])
        cards = data_map(page.html, 'data-trial-card', 'data-shared')
        self.assertEqual(cards, {str(self.jia): '1', str(self.yi): '0'})
        self.assertEqual(page.forms[f'show-{self.yi}'].options['source'],
                         [str(self.first), str(self.second)])
        self.assertEqual(page.forms[f'show-{self.jia}'].options['source'], [str(self.first)])

    def test_show_records_reading_and_same_op_replays_changed_params_conflict(self):
        trial_id, page = self._open()
        form = page.forms[f'show-{self.yi}']
        op_id = int(form.fields['op'])
        shown = self.browser.submit(page, f'show-{self.yi}', source=self.second)
        self.assertEqual(shown.status, 200)
        self.assertEqual(data_map(shown.html, 'data-actual', 'data-source').get(str(self.yi)),
                         str(self.second))
        self.assertEqual(self.count('trial_readings'), 1)
        replayed = self.browser.submit(page, f'show-{self.yi}', op=op_id, source=self.second)
        self.assertEqual(replayed.status, 200)
        self.assertEqual(data_values(replayed.html, 'data-op-state'), ['replayed'])
        self.assertEqual(self.count('trial_readings'), 1)
        changed = self.browser.submit(page, f'show-{self.yi}', op=op_id, source=self.first)
        self.assertEqual(changed.status, 409)
        self.assertEqual(data_values(changed.html, 'data-trial-conflict'), ['1'])
        self.assertNotIn('data-actual', changed.html)
        self.assertEqual(self.count('trial_readings'), 1)

    def test_variant_flip_is_allowed_but_two_card_incompatibility_conflicts(self):
        from pathlib import Path
        split_path = self.folder / 'split.sqlite3'
        with running_app(split_path) as split_browser:
            split_first, split_second = issue_pair(
                split_browser, edits=(('jia', 0, 1, '请'), ('yi', 0, 1, '诵')))
            root = split_browser.get('/trial')
            page = split_browser.submit(root, 'trial-open', first=split_first, second=split_second)
            jia, yi, _ = split_browser.get('/').order
            trial_id = int(data_values(page.html, r'data-trial(?!-)')[0])
            cards = data_map(page.html, 'data-trial-card', 'data-shared')
            self.assertEqual(cards, {str(jia): '0', str(yi): '0'})
            first_y = split_browser.submit(page, f'show-{yi}', source=split_second)
            self.assertEqual(first_y.status, 200)
            flipped = split_browser.submit(first_y, f'show-{yi}', source=split_first)
            self.assertEqual(flipped.status, 200)
            jia_first = split_browser.submit(flipped, f'show-{jia}', source=split_first)
            self.assertEqual(jia_first.status, 200)
            fresh = split_browser.get('/trial', trial=trial_id)
            conflict = split_browser.submit(fresh, f'show-{yi}', source=split_second)
            self.assertEqual(conflict.status, 409)
            self.assertEqual(data_values(conflict.html, 'data-eligible'), [str(split_first)])
            self.assertNotIn('data-actual', conflict.html)
            self.assertNotIn('诵 后', conflict.html)

    def test_finalize_limits_later_displays_and_freezes_completion(self):
        trial_id, page = self._open()
        shown = self.browser.submit(page, f'show-{self.yi}', source=self.second)
        self.assertEqual(shown.status, 200)
        finalize_page = self.browser.get('/trial', trial=trial_id)
        bad = self.browser.submit(finalize_page, 'finalize', chosen=self.first)
        self.assertEqual(bad.status, 409)
        self.assertEqual(data_values(bad.html, 'data-eligible'), [str(self.second)])
        good = self.browser.submit(finalize_page, 'finalize', chosen=self.second)
        self.assertEqual(good.status, 200)
        self.assertEqual(data_values(good.html, 'data-chosen'), [str(self.second)])
        completion_number = int(data_values(good.html, 'data-completion')[0])
        finalize_form = self.browser.get('/trial', trial=trial_id).forms.get('finalize')
        self.assertIsNone(finalize_form)
        again = self.browser.request('POST', '/finalize', {
            'trial': trial_id, 'op': 900001, 'chosen': self.second})
        self.assertEqual(again.status, 409)
        after = self.browser.get('/trial', trial=trial_id)
        blocked = self.browser.submit(after, f'show-{self.yi}', source=self.first)
        self.assertEqual(blocked.status, 409)
        shared = self.browser.submit(after, f'show-{self.jia}', source=self.first)
        self.assertEqual(shared.status, 200)
        completion = self.browser.get('/completion', number=completion_number)
        self.assertEqual(completion.status, 200)
        self.assertEqual(data_map(completion.html, 'data-completion-reading', 'data-position'),
                         {str(self.jia): '1', str(self.yi): '2'})
        self.assertIn('诵 后', completion.html)
        self.browser.submit(shared, f'show-{self.jia}', source=self.first)
        reread = self.browser.get('/completion', number=completion_number)
        self.assertIn('先 慢', reread.html)
        self.assertEqual(self.count('completion_readings'), 2)

    def test_handoff_pending_then_shared_reading_and_recover(self):
        trial_id, page = self._open()
        op_id = int(page.forms[f'show-{self.yi}'].fields['op'])
        pending = self.browser.get('/trial-op', op=op_id)
        self.assertEqual(pending.status, 200)
        self.assertEqual(data_values(pending.html, 'data-op-state'), ['pending'])
        shared = self.browser.submit(page, f'show-{self.jia}', source=self.first)
        self.assertEqual(shared.status, 200)
        recovered = self.browser.submit(page, f'show-{self.yi}', op=op_id, source=self.second)
        self.assertEqual(recovered.status, 200)
        lookup = self.browser.get('/trial-op', op=op_id)
        self.assertEqual(data_values(lookup.html, 'data-op-state'), ['replayed'])

    def test_reopen_round_is_idempotent_and_persists_across_restart(self):
        trial_id, page = self._open()
        shown = self.browser.submit(page, f'show-{self.yi}', source=self.first)
        self.assertEqual(shown.status, 200)
        root = self.browser.get('/trial')
        duplicate = self.browser.submit(root, 'trial-open', first=self.second, second=self.first)
        self.assertEqual(duplicate.status, 200)
        self.assertEqual(int(data_values(duplicate.html, r'data-trial(?!-)')[0]), trial_id)
        import shutil
        path = self.folder / 'trial-restart.sqlite3'
        shutil.copy(self.db, path)
        with running_app(path) as restarted:
            reopened = restarted.get('/trial', trial=trial_id)
            self.assertEqual(reopened.status, 200)
            self.assertEqual(data_map(reopened.html, 'data-actual', 'data-source').get(str(self.yi)),
                             str(self.first))

    def test_structure_mismatch_and_unknown_numbers(self):
        root = self.browser.get('/trial')
        self.assertEqual(self.browser.submit(
            root, 'trial-open', first=self.first, second=self.first).status, 400)
        self.assertEqual(self.browser.submit(
            root, 'trial-open', first=self.first, second=9999).status, 404)
        self.assertEqual(self.browser.get('/trial', trial=9999).status, 404)
        self.assertEqual(self.browser.get('/completion', number=9999).status, 404)

    def test_cross_lesson_and_position_count_mismatch_are_rejected(self):
        from dataclasses import replace
        create_app(self.db, replace(sample_packet(), lesson=Lesson('qinghe-other', '另一班')))
        other_home = self.browser.get('/', lesson='qinghe-other')
        other = self.browser.submit(
            self.browser.get('/issue', lesson='qinghe-other'), 'issue', cards=other_home.order[:2])
        cross = self.browser.request('POST', '/trial', {
            'lesson': 'qinghe-sat', 'first': self.first, 'second': other.number})
        self.assertEqual(cross.status, 400)
        full = self.browser.submit(self.browser.get('/issue'), 'issue', cards=self.home.order)
        subset = self.browser.submit(
            self.browser.get('/issue'), 'issue', cards=self.home.order[:2])
        mismatch = self.browser.request('POST', '/trial', {
            'lesson': 'qinghe-sat', 'first': full.number, 'second': subset.number})
        self.assertEqual(mismatch.status, 400)

    def test_finalize_without_readings_freezes_chosen_original(self):
        trial_id, page = self._open()
        good = self.browser.submit(page, 'finalize', chosen=self.first)
        self.assertEqual(good.status, 200)
        completion_number = int(data_values(good.html, 'data-completion')[0])
        completion = self.browser.get('/completion', number=completion_number)
        self.assertIn('读 后', completion.html)
        self.assertNotIn('诵 后', completion.html)
        self.assertEqual(data_values(completion.html, 'data-chosen'), [str(self.first)])

    def test_ordinary_issue_and_read_still_work(self):
        page = self.browser.get('/read', number=self.first)
        self.assertEqual(page.status, 200)
        self.assertEqual(len(page.issued), 2)

    def test_suggested_operation_ids_do_not_collapse_across_rounds(self):
        first_trial, first_page = self._open()
        first_ops = [int(form.fields['op']) for name, form in first_page.forms.items()
                     if name.startswith('show-') or name == 'finalize']
        self.browser.submit(first_page, f'show-{self.yi}', source=self.second)
        split = issue_pair(self.browser, edits=(('jia', 0, 1, '请'), ('yi', 0, 1, '诵')))
        second_page = self.browser.submit(
            self.browser.get('/trial'), 'trial-open', first=split[0], second=split[1])
        second_ops = [int(form.fields['op']) for name, form in second_page.forms.items()
                      if name.startswith('show-') or name == 'finalize']
        self.assertEqual(len(set(first_ops) & set(second_ops)), 0)
        self.assertEqual(len(second_ops), len(set(second_ops)))
        first_result = self.browser.submit(first_page, f'show-{self.jia}', source=self.first)
        self.assertEqual(first_result.status, 200)


class TrialLinkTest(unittest.TestCase):
    def test_lost_reply_after_accepted_show_is_recovered_by_operation_id(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from tests.loopback import Browser
        with TemporaryDirectory() as folder:
            db = Path(folder) / 'linked.sqlite3'
            with running_link() as (link, port):
                browser = Browser(port)
                with running_app(db) as upstream:
                    link.set_target(upstream.port)
                    first, second = issue_pair(browser)
                    jia, yi, _ = browser.get('/').order
                    root = browser.get('/trial')
                    opened = browser.submit(root, 'trial-open', first=first, second=second)
                    self.assertEqual(opened.status, 200)
                    form_id = f'show-{yi}'
                    op_id = int(opened.forms[form_id].fields['op'])
                    link.drop_next('POST', '/show')
                    with self.assertRaises(RemoteDisconnected):
                        browser.submit(opened, form_id, source=second)
                    link.set_target(None)
                    self.assertEqual(browser.get('/trial-op', op=op_id).status, 503)
                with running_app(db) as restarted:
                    link.set_target(restarted.port)
                    try:
                        lookup = browser.get('/trial-op', op=op_id)
                        self.assertEqual(lookup.status, 200)
                        trial_id = int(data_values(lookup.html, 'data-trial')[0])
                        round_page = browser.get('/trial', trial=trial_id)
                        actual = data_map(round_page.html, 'data-actual', 'data-source')
                        self.assertEqual(list(actual.values()), [str(second)])
                        card_id = next(iter(actual))
                        replayed = browser.submit(round_page, f'show-{card_id}', op=op_id, source=second)
                        self.assertEqual(data_values(replayed.html, 'data-op-state'), ['replayed'])
                    finally:
                        link.set_target(None)


if __name__ == '__main__':
    unittest.main(verbosity=2)
