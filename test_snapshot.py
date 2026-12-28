import json
import unittest
from unittest.mock import patch
from pathlib import Path
from streamlit.testing.v1 import AppTest
import market


class Snapshot(unittest.TestCase):
    def test_public(self):
        with (
            patch.dict("os.environ", {"FUNDLAB_LOCAL_LIVE": "0"}),
            patch("market.read", side_effect=AssertionError("禁止在线访问")) as client,
        ):
            at = AppTest.from_file(
                str(Path(__file__).with_name("app.py").resolve()), default_timeout=60
            ).run()
            self.assertNotIn(market.REAL, at.sidebar.radio[0].options)
            for page in at.main.selectbox[0].options:
                at.main.selectbox[0].set_value(page).run()
                self.assertFalse(at.exception, page)
                self.assertFalse(at.error, page)
            client.assert_not_called()

    def test_files(self):
        raw = (market.ROOT / "data/index.json").read_text(encoding="utf-8")
        self.assertEqual(len(market.load_snapshot(raw)), len(json.loads(raw)["funds"]))
