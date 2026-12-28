"""在独立进程中访问 AKShare，父进程负责超时与缓存。"""

import sys
import akshare as ak
import pandas as pd


def fetch(kind, code):
    if kind == "list":
        return ak.fund_name_em()[["基金代码", "基金简称", "基金类型"]]
    if kind == "info":
        d = ak.fund_individual_basic_info_xq(symbol=code)
        return pd.DataFrame([dict(zip(d["item"], d["value"]))])
    if kind == "limit":
        return ak.fund_purchase_em()[["基金代码", "申购状态", "日累计限定金额"]]
    if kind == "nav":
        return ak.fund_open_fund_info_em(symbol=code, indicator="单位净值走势")
    raise ValueError("未知数据请求")


if __name__ == "__main__":
    fetch(*sys.argv[1:3]).to_csv(sys.argv[3], index=False)
