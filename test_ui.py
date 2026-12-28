"""离线点击全部页面，并运行两套交易实验。"""

from pathlib import Path
import unittest
from streamlit.testing.v1 import AppTest


class Web(unittest.TestCase):
    def test_pages(self):
        at = AppTest.from_file(
            str(Path(__file__).with_name("app.py").resolve()), default_timeout=60
        ).run()
        at.sidebar.radio[0].set_value("离线模拟").run()
        for name in at.main.selectbox[0].options:
            at.main.selectbox[0].set_value(name).run()
            if name in ["模型实验室", "定投回测"]:
                next(
                    b for b in at.button if "训练" in b.label or "回测" in b.label
                ).click().run()
                self.assertIn("last_" + name, at.session_state)
            self.assertFalse(at.exception, name)
            self.assertFalse(at.error, name)
