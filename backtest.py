"""定投账本。预算期初到账，收益含未用现金，末日清仓。"""

import numpy as np
import pandas as pd
from scipy.optimize import brentq
from config import SEED
from model import features


def xirr(dates, flows):
    years = (pd.DatetimeIndex(dates) - pd.Timestamp(dates[0])).days.to_numpy() / 365
    if years.max() <= 0:
        return np.nan
    try:
        root = brentq(lambda z: np.dot(flows, np.exp(-years * z)), -20, 50)
        return np.expm1(root)
    except (ValueError, OverflowError):
        return np.nan


def fee_rate(days, rates):
    return rates[0 if days < 7 else 1 if days < 30 else 2 if days < 365 else 3]


def adjust(d, annual):
    # 仅限服务费尚未计入的总收益序列；跨周末逐自然日扣费。
    d = d.copy()
    days = pd.date_range(d.index.min(), d.index.max())
    factors = pd.Series(1 - annual / np.where(days.is_leap_year, 366, 365), index=days)
    factors.iloc[0] = 1
    d["价格"] *= factors.cumprod().reindex(d.index)
    return d


def schedule(idx, freq):
    if freq == "日":
        return set(idx)
    dates = idx.to_series()
    if freq == "月":
        return set(dates.groupby(idx.to_period("M")).first())
    weeks = (idx - idx[0]).days // (14 if freq == "双周" else 7)
    return set(dates.groupby(weeks).first())


def metrics(equity, budget):
    r = equity.pct_change(fill_method=None)
    r.iloc[0] = equity.iloc[0] / budget - 1
    nav = equity / budget
    months = nav.resample("ME").last()
    month_r = months / months.shift(fill_value=1) - 1
    result = {
        "期初预算": budget,
        "期末资产": equity.iloc[-1],
        "收益额": equity.iloc[-1] - budget,
        "收益率": nav.iloc[-1] - 1,
        "最大回撤": (nav / nav.cummax().clip(lower=1) - 1).min(),
        "夏普比率": r.mean() / r.std() * np.sqrt(252) if r.std() > 1e-12 else np.nan,
        "XIRR": xirr(equity.index[[0, -1]], [-budget, equity.iloc[-1]]),
        "正收益月份占比": (month_r > 0).mean(),
    }
    try:
        import quantstats as qs

        result["夏普交叉校验"] = (
            qs.stats.sharpe(r, periods=252) if r.std() > 1e-12 else np.nan
        )
    except Exception:
        result["夏普交叉校验"] = np.nan
    return result


def simulate(
    data, weights, start, end, freq, amount, budget, fees, lag, prob=None, target=0.1
):
    price = (
        pd.concat({k: d.价格 for k, d in data.items()}, axis=1, join="inner")
        .sort_index()
        .loc[start:end]
    )
    idx = price.index
    if len(idx) < 2 or budget <= 0 or not np.isclose(sum(weights.values()), 1):
        raise ValueError("请检查共同净值日期、预算和权重")
    if prob is not None and (not prob.index.equals(idx) or prob.isna().any()):
        raise ValueError("样本外概率与回测日期不一致")
    # 交易只使用决策前已知的信号，当天价格仅用于成交、收盘估值。
    ma = {}
    known = {}
    for k, d in data.items():
        z, a = features(d, lag)
        ma[k] = z["60日乖离"].reindex(idx).fillna(0)
        known[k] = a["可见净值日"].reindex(idx).map(d.价格)
    plans = schedule(idx[:-1], freq)
    names = ["固定定投", "均线智能", "止盈再平衡", "随机定投", "全仓基准"]
    if prob is not None:
        names.insert(0, "模型定投")
    rng = np.random.default_rng(SEED)
    ledger = {}
    summary = {}
    for strategy in names:
        cash = budget
        reserved = 0.0
        lots = {k: [] for k in data}
        rows = []
        for day in idx:
            final = day == idx[-1]
            active = day in plans
            multiplier = 1.0
            if strategy == "模型定投":
                multiplier = 0.25 if prob.at[day] >= 0.5 else 1.0
            if strategy == "随机定投" and active:
                multiplier = rng.choice([0.25, 1.0])
            if strategy == "均线智能":
                gap = sum(weights[k] * ma[k].at[day] for k in data)
                multiplier = [2, 1.5, 1, 0.75, 0.5][
                    np.searchsorted([-0.2, -0.1, 0.1, 0.2], gap)
                ]
            allocation = (
                0
                if final
                else (
                    cash
                    if strategy == "全仓基准"
                    else min(cash, amount * multiplier)
                    if active
                    else 0
                )
            )
            buy = front = exitfee = sold = value = 0.0
            details = {}
            for k in data:
                px = price.at[day, k]
                cfg = fees[k]
                cost = sum(entry[2] for entry in lots[k])
                seen = known[k].at[day]
                # 只用已披露价格触发，且不使用尚未披露的成交份额。
                take = (
                    strategy == "止盈再平衡"
                    and active
                    and cost > 0
                    and pd.notna(seen)
                    and all(
                        entry[3] < day + pd.Timedelta(hours=14) for entry in lots[k]
                    )
                    and sum(entry[1] for entry in lots[k]) * seen >= cost * (1 + target)
                )
                fraction = 1 if final else 0.5 if take else 0
                charge = proceeds = 0.0
                if fraction:
                    for lot in lots[k]:
                        gross = lot[1] * fraction * px
                        sell_date = (
                            data[k].at[day, "卖出确认日"]
                            if "卖出确认日" in data[k]
                            else day + pd.Timedelta(days=cfg["卖确认"])
                        )
                        days = (sell_date - lot[0]).days
                        if days < 0:
                            raise ValueError("卖出确认早于申购确认，请核对确认日期")
                        charge += gross * fee_rate(days, cfg["赎回"])
                        proceeds += gross
                        lot[1] *= 1 - fraction
                        lot[2] *= 1 - fraction
                    reserved += proceeds - charge
                    exitfee += charge
                    sold += proceeds
                order = (
                    max(0, min(allocation * weights[k], cfg["限购"], cash))
                    if not take
                    else 0
                )
                net = order / (1 + cfg["申购"])
                if order > 0:
                    buy_date = (
                        data[k].at[day, "买入确认日"]
                        if "买入确认日" in data[k]
                        else day + pd.Timedelta(days=cfg["买确认"])
                    )
                    lots[k].append([buy_date, net / px, order, data[k].at[day, "可用"]])
                buy += order
                front += order - net
                cash -= order
                value += sum(entry[1] for entry in lots[k]) * px
                details[k + "计价"] = px
                details[k + "买入"] = order
                details[k + "赎回费"] = charge
            rows.append(
                {
                    "资产": cash + reserved + value,
                    "未投入": cash,
                    "止盈及赎回款": reserved,
                    "买入": buy,
                    "申购费": front,
                    "赎回": sold,
                    "赎回费": exitfee,
                    **details,
                }
            )
        frame = pd.DataFrame(rows, index=idx)
        ledger[strategy] = frame
        summary[strategy] = {
            **metrics(frame.资产, budget),
            **frame[["买入", "申购费", "赎回费"]].sum().to_dict(),
        }
    return pd.DataFrame(summary).T, ledger
