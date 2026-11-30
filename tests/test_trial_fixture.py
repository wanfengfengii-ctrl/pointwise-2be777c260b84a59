from http.client import RemoteDisconnected
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tests.loopback import Browser, running_app, sample_packet
from tests.trial_fixture import issue_pair, running_link


class TrialFixtureTest(unittest.TestCase):
    def test_issue_examples_keep_original_card_identity(self):
        cases = (
            ("shared", sample_packet(), (("yi", 0, 1, "诵"),),
             ("先 慢", "读 后"), ("先 慢", "诵 后")),
            ("split", sample_packet(), (("jia", 0, 1, "请"), ("yi", 0, 1, "诵")),
             ("先 慢", "读 后"), ("请 慢", "诵 后")),
            ("same_text", sample_packet(yi="先 慢"), (("yi", 0, 1, "诵"),),
             ("先 慢", "先 慢"), ("先 慢", "诵 慢")),
        )
        with TemporaryDirectory() as folder:
            for name, packet, edits, body_a, body_b in cases:
                with self.subTest(name=name), running_app(Path(folder) / f"{name}.sqlite3", packet) as browser:
                    a, b = issue_pair(browser, edits)
                    jia, yi, _ = browser.get("/").order
                    for number, expected in ((a, body_a), (b, body_b)):
                        page = browser.get("/read", number=number)
                        self.assertEqual((page.status, page.issued),
                                         (200, [(jia, 1, expected[0]), (yi, 2, expected[1])]))

    def test_link_can_lose_reply_after_commit_and_reconnect(self):
        with TemporaryDirectory() as folder:
            teacher_db = Path(folder) / "teacher.sqlite3"
            reader_db = Path(folder) / "reader.sqlite3"
            with running_app(teacher_db) as teacher, running_link() as (link, port):
                peer = Browser(port)
                with running_app(reader_db) as reader:
                    self.assertEqual(peer.get("/").status, 503)
                    jia, yi, bing = reader.get("/").order
                    link.set_target(reader.port)
                    form = peer.get("/")
                    self.assertEqual(form.order, [jia, yi, bing])
                    link.drop_next("POST", "/guide")
                    with self.assertRaises(RemoteDisconnected):
                        peer.submit(form, "guide", keys="yi jia bing")
                    link.set_target(None)
                    self.assertEqual(peer.get("/").status, 503)
                    self.assertEqual(reader.get("/").order, [yi, jia, bing])
                    self.assertEqual(teacher.get("/").order, [jia, yi, bing])
                with running_app(reader_db) as restarted:
                    link.set_target(restarted.port)
                    page = peer.get("/")
                    self.assertEqual((page.status, page.order), (200, [yi, jia, bing]))
