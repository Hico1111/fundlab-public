"""离线回归测试，运行 python -m unittest -v。"""

import unittest
import pandas as pd
from market import demo, share, matches
from model import features, targets, walk, visible
from backtest import simulate, adjust, fee_rate
from labs import export


class Checks(unittest.TestCase):
    def setUp(self):
        self.d = demo()["沪深300"][0].iloc[:800].copy()
        self.d["可用"] = visible(self.d, 2)
        self.i = self.d.index
        self.f = {
            "申购": 0.001,
            "限购": 100,
            "赎回": [0.015, 0.01, 0.005, 0],
            "买确认": 1,
            "卖确认": 1,
        }

    def test_future(self):
        a, b = features(self.d, 2)
        changed = self.d.copy()
        changed.loc[self.i[498] :, "价格"] *= 5
        c, _ = features(changed, 2)
        pd.testing.assert_frame_equal(a.iloc[:501], c.iloc[:501])
        self.assertEqual(b.iloc[500, 0], self.i[497])

    def test_late(self):
        self.d["披露"] = self.i + pd.Timedelta(hours=19)
        self.d.loc[self.i[498], "披露"] = self.i[500] + pd.Timedelta(hours=15)
        self.assertEqual(features(self.d, 2)[1].iloc[500, 0], self.i[497])

    def test_target(self):
        self.d["价格"] = 1.0
        self.d.loc[self.i[30], "价格"] = 0.8
        y, _ = targets(self.d, 2)
        self.assertEqual(y.iloc[30], 0)
        self.assertEqual(y.iloc[10], 1)
        self.assertEqual(y.iloc[9], 0)
        self.assertTrue(y.tail(20).isna().all())

    def test_fees(self):
        self.assertEqual(
            [fee_rate(i, self.f["赎回"]) for i in [6, 7, 29, 30, 364, 365]],
            [0.015, 0.01, 0.01, 0.005, 0.005, 0],
        )
        adj = adjust(self.d, 0.003)
        self.assertAlmostEqual((adj.价格 / self.d.价格).iloc[5], (1 - 0.003 / 365) ** 7)
        pd.testing.assert_series_equal(adjust(self.d, 0).价格, self.d.价格)

    def test_account(self):
        self.d["价格"] = 1.0
        s, entry = simulate(
            {"x": self.d},
            {"x": 1},
            self.i[0],
            self.i[3],
            "日",
            200,
            1000,
            {"x": self.f},
            2,
        )
        for name, frame in entry.items():
            self.assertLessEqual(frame.买入.max(), 100)
            self.assertAlmostEqual(
                frame.资产.iloc[-1], 1000 - frame.申购费.sum() - frame.赎回费.sum()
            )
            self.assertAlmostEqual(frame.赎回费.sum(), frame.赎回.sum() * 0.015)

    def test_walk(self):
        args = (self.d, 2, self.i[500], self.i[-1])
        p, m = walk(*args)
        pd.testing.assert_frame_equal(p, walk(*args)[0])
        for f in m["区间"]:
            self.assertLess(
                pd.Timestamp(f["最后标签可用"]),
                pd.Timestamp(f["测试起"]) + pd.Timedelta(hours=14),
            )
        s, entry = simulate(
            {"x": self.d},
            {"x": 1},
            self.i[500],
            self.i[-1],
            "周",
            200,
            5000,
            {"x": self.f},
            2,
            p.模型,
        )
        self.assertEqual(len(entry), 6)
        self.assertTrue(export(m, s, entry, p, {"x": self.d}).startswith(b"PK"))

    def test_class(self):
        a = "摩根纳斯达克100指数(QDII)人民币A"
        c = a[:-1] + "C"
        self.assertEqual(share(a), "A")
        self.assertEqual(matches(pd.DataFrame({"基金简称": [c, a]}), a).iloc[0, 0], a)

    def test_confirm_dates(self):
        # 原始日期相差6天，确认日相差7天，应切换费率。
        d = self.d.copy()
        d["价格"] = 1.0
        d["买入确认日"] = self.i + pd.Timedelta(days=1)
        d["卖出确认日"] = self.i + pd.Timedelta(days=2)
        day = self.i[0] + pd.Timedelta(days=6)
        _, ledger = simulate(
            {"x": d}, {"x": 1}, self.i[0], day, "月", 100, 100, {"x": self.f}, 2
        )
        self.assertAlmostEqual(ledger["固定定投"].赎回费.sum(), 100 / 1.001 * 0.01)

    def test_prediction_prefix(self):
        # 改动测试期后段不能改变前段模型信号。
        pred, _ = walk(self.d, 2, self.i[500], self.i[-1])
        alt = self.d.copy()
        alt.loc[self.i[600] :, "价格"] *= 2
        new, _ = walk(alt, 2, self.i[500], self.i[-1])
        pd.testing.assert_series_equal(pred.模型.iloc[:100], new.模型.iloc[:100])

    def test_no_cash(self):
        self.f["限购"] = 0
        s, _ = simulate(
            {"x": self.d},
            {"x": 1},
            self.i[0],
            self.i[90],
            "周",
            200,
            5000,
            {"x": self.f},
            2,
        )
        self.assertTrue((s.期末资产 == 5000).all())
