"""命令行敏感性复核。读取用户下载的原始 AKShare 日表，不依赖固定基金代码。"""

import sys
import json
from pathlib import Path
import pandas as pd
from market import clean
from model import walk, visible
from backtest import simulate
from labs import export


def audit(csv, name, folder):
    folder = Path(folder)
    folder.mkdir(exist_ok=True, parents=True)
    d = clean(pd.read_csv(csv))
    diff = (d.价格.pct_change() - d.净值.pct_change()).abs()
    d.assign(
        来源增长率=d.价格.pct_change(), 单位净值涨跌=d.净值.pct_change(), 绝对差异=diff
    ).loc[diff > 0.0002].to_csv(folder / "异常记录.csv", encoding="utf-8-sig")
    end = d.index[-1]
    start = end - pd.Timedelta(days=365)
    cfg = {
        "申购": 0.0012,
        "限购": 500,
        "赎回": [0.015, 0.01, 0.005, 0],
        "买确认": 1,
        "卖确认": 1,
        "净值内扣": True,
    }
    for basis in ("价格", "净值"):
        temp = d.copy()
        temp["价格"] = d[basis] / d[basis].iloc[0]
        temp["可用"] = visible(temp, 2)
        pred, meta = walk(temp, 2, start, end)
        s, ledger = simulate(
            {name: temp},
            {name: 1},
            start,
            end,
            "周",
            200,
            12000,
            {name: cfg},
            2,
            pred.模型,
        )
        meta.update(
            {
                "来源": "AKShare / fund_open_fund_info_em / 单位净值走势",
                "基金": name,
                "口径": "来源日增长率" if basis == "价格" else "单位净值直接比值",
                "输入起止": [str(d.index[0]), str(end)],
                "频率": "周",
                "预算": 12000,
                "每期": 200,
                "费率假设": cfg,
                "止盈": 0.1,
                "披露假设": "净值日后第2个观测日18点",
                "警告": "收益差异待核实。本次为敏感性分析，非正式验证。",
            }
        )
        (folder / (basis + "敏感性.zip")).write_bytes(
            export(meta, s, ledger, pred, {name: temp})
        )
        print(basis, json.dumps(meta["样本外得分"], ensure_ascii=False))
        print(
            s[["收益率", "最大回撤", "夏普比率", "XIRR", "买入", "期末资产"]]
            .round(5)
            .to_string()
        )


if __name__ == "__main__":
    audit(*sys.argv[1:])
