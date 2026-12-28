"""行情、体检、费用、教学和组合分析。"""

import json
import numpy as np
import pandas as pd
import streamlit as st
import plotly.express as px
from components import tips, table, download, lines, heat
from market import ASSETS
from backtest import xirr, metrics


def prices(pool, keys):
    return pd.concat({k: pool[k][0].价格 for k in keys}, axis=1, join="inner")


def dashboard(pool, page):
    tips("最大回撤", "波动率", "分位", "跟踪误差")
    st.caption(
        "以下为基金或模拟方向的表现，分位使用收益序列。模拟方向不能代表实际指数行情。涨跌及波动按百分数显示。"
    )
    from html import escape

    cards = []
    for name, (d, status) in pool.items():
        change = 100 * (d.价格.iloc[-1] / d.价格.iloc[-2] - 1)
        color = "#ad3932" if change > 0 else "#067457"
        date = d.index[-1].date()
        if (
            status != "模拟"
            and (pd.Timestamp.now("Asia/Shanghai").date() - date).days > 5
        ):
            status = "超过5天未更新"
        cards.append(
            f'<article><b>{escape(name)}</b><div>单位净值 {d.净值.iloc[-1]:.4f} <strong style="color:{color}">{change:+.2f}%</strong></div><small>{date} · {escape(status)}</small></article>'
        )
    st.html(
        """<style>.navdeck{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,245px),1fr));gap:12px}.navdeck article{background:white;border:1px solid #d9e5e5;border-radius:14px;padding:15px;overflow-wrap:anywhere}.navdeck div{margin:10px 0 4px;font-size:1.02rem}.navdeck small{color:#48636a}.navdeck strong{float:right}</style><section class="navdeck">"""
        + "".join(cards)
        + "</section>"
    )
    rows = {}
    for name, (d, s) in pool.items():
        p = d.价格
        last = p.index[-1]

        def change(date):
            base = p.asof(date)
            return 100 * (p.iloc[-1] / base - 1)

        r = {
            "净值日": last.date(),
            "1日": change(p.index[-2]),
            "1周": change(last - pd.Timedelta(days=7)),
            "今年": change(pd.Timestamp(last.year - 1, 12, 31)),
            "最大回撤": 100 * (p / p.cummax() - 1).min(),
            "波动": 100 * p.pct_change().std() * np.sqrt(252),
        }
        for n in (1, 3, 12):
            r[str(n) + "月"] = change(last - pd.DateOffset(months=n))
        for n in (3, 5):
            t = last - pd.DateOffset(years=n)
            q = (p.loc[t:] <= p.iloc[-1]).mean() if p.index[0] <= t else np.nan
            r[f"{n}年分位"] = q * 100
            r[f"{n}年位置"] = (
                "不足"
                if np.isnan(q)
                else "偏低"
                if q <= 0.2
                else "偏高"
                if q >= 0.8
                else "中性"
            )
        years = (last - p.index[0]).days / 365.25
        r["记录年数"] = years
        r["长期年化"] = (
            ((p.iloc[-1] / p.iloc[0]) ** (1 / years) - 1) * 100
            if years >= 3
            else np.nan
        )
        rows[name] = r
    df = pd.DataFrame(rows).T.infer_objects()
    st.subheader("每日简报")
    for title, mask in [
        ("单日涨幅至少2%", df["1日"] >= 2),
        ("单日跌幅至少2%", df["1日"] <= -2),
        ("三年相对低位", df["3年分位"] <= 20),
        ("历史波动超过25%", df.波动 > 25),
    ]:
        st.write(
            title + "　" + "、".join(df[mask].index)
            if mask.any()
            else title + "　暂无符合记录"
        )
    st.caption("各行按各自净值日计算，可能不同步。")
    with st.expander("同类评分 · 补充资料与调整权重"):
        same = st.multiselect("仅勾选同基准、同币种、区间可比的基金", list(pool))
        extra = st.data_editor(
            pd.DataFrame(
                index=df.index,
                columns=["跟踪误差", "规模亿元", "流动性分", "成立年数"],
                dtype=float,
            )
        )
        st.caption(
            "手动填入已核实资料，流动性按0至100打分。每项用组内百分位，误差和波动越小越好，回撤用负数。仅资料齐全者参与。"
        )
        default = dict(
            zip(
                ["最大回撤", "长期年化", "波动", *extra.columns],
                [25, 20, 20, 15, 8, 7, 5],
            )
        )
        w = pd.Series({k: st.slider(k, 0, 100, v) for k, v in default.items()})
        w = w[w > 0]
        if len(w):
            valid = df.join(extra).loc[same, w.index].dropna()
            if len(valid) > 1:
                for col in ("跟踪误差", "波动"):
                    if col in valid:
                        valid[col] *= -1
                df["评分"] = valid.rank(pct=True).dot(w / w.sum()) * 100
    a, b = st.columns(2)
    v = a.slider("波动上限 %", 1, 200, 200)
    m = b.slider("最大可接受历史跌幅 %", 1, 100, 100)
    table(df[(df.波动 <= v) & (df.最大回撤 >= -m)].round(2))
    k = st.selectbox("查看走势", list(pool))
    lines(pool[k][0][["价格"]], "收益序列 · 起点为1")


def example():
    names = ["示例甲A", "示例甲C", "示例乙A", "示例丙A", "示例丁A", "示例戊C"]
    v = np.array([3000, 800, 1500, 2200, 1500, 1000])
    return pd.DataFrame(
        {
            "基金": names,
            "标的": [ASSETS[i] for i in [0, 0, 0, 4, 7, 6]],
            "类别": ["A股"] * 3 + ["美股", "债券", "黄金"],
            "金额": v,
            "持仓收益": -v * 0.04,
            "累计收益": -v * 0.03,
            "昨日收益": 0.0,
        }
    )


def holdings(pool, page):
    tips("时间加权收益率", "XIRR", "相关性", "A/C/I份额")
    st.caption(
        "当前会话由服务器内存处理。请勿上传身份信息。按填写标的归类，不等于股票级穿透。"
    )
    template = example()
    st.download_button(
        "下载持仓模板",
        template.iloc[:0].to_csv(index=False).encode("utf-8-sig"),
        "模板.csv",
    )
    mode = st.radio("持仓来源", ["脱敏示例", "自定义录入", "上传"], horizontal=True)
    key = mode
    if mode == "上传":
        f = st.file_uploader("持仓文件", type=["csv", "json"])
        if not f:
            return
        key += f.file_id
        base = (
            pd.read_csv(f)
            if f.name.lower().endswith("csv")
            else pd.DataFrame(json.load(f))
        )
    else:
        base = template if mode == "脱敏示例" else template.iloc[:0]
    if not set(template) <= set(base):
        raise ValueError("列名应与模板一致")
    store = "持仓" + key
    if store not in st.session_state:
        st.session_state[store] = base
    if "表" + key not in st.session_state:
        st.session_state["底稿" + key] = st.session_state[store].copy()
    d = st.data_editor(
        st.session_state["底稿" + key], num_rows="dynamic", key="表" + key
    )
    st.session_state[store] = d
    if d.empty:
        st.session_state.pop("当前", None)
        return
    d = d[template.columns].copy()
    for k in template.columns[3:]:
        d[k] = pd.to_numeric(d[k], errors="coerce")
    if d.isna().any().any() or (d.金额 < 0).any() or d.金额.sum() <= 0:
        raise ValueError("请补齐所有列，持有金额非负且合计应大于零")
    st.session_state["当前"] = d
    total = d.金额.sum()
    cost = total - d.持仓收益.sum()
    st.metric("总资产", f"{total:,.2f} 元")
    st.write(
        f"持仓收益 {d.持仓收益.sum():.2f} 元　累计收益 {d.累计收益.sum():.2f} 元　昨日 {d.昨日收益.sum():.2f} 元"
    )
    if cost > 0:
        st.write(f"持仓简单收益率 {total / cost - 1:.2%}，以剩余持仓成本为分母。")
    invested = st.number_input("历史累计投入（元，未知填0）", 0.0)
    if invested:
        st.write(f"累计收益 / 累计投入 {d.累计收益.sum() / invested:.2%}")
    st.caption(
        "下表填每次入金前估值、净入金（取出为负），首行从零开始，末行填期末估值和零入金。"
    )
    cf = st.data_editor(
        pd.DataFrame(columns=["日期", "入金前", "净入金"]),
        num_rows="dynamic",
        key="flows",
    )
    if len(cf) >= 2:
        cf["日期"] = pd.to_datetime(cf.日期)
        cf = cf.sort_values("日期")
        pre = cf.入金前.astype(float)
        flow = cf.净入金.astype(float)
        if (
            flow.iloc[-1] != 0
            or pre.iloc[0] != 0
            or ((pre + flow).iloc[:-1] <= 0).any()
        ):
            raise ValueError("请检查起始值、末笔入金和期间余额")
        flows = -flow.copy()
        flows.iloc[-1] += pre.iloc[-1]
        st.write(
            f"XIRR {xirr(cf.日期.to_list(), flows):.2%}　时间加权收益率 {(pre / (pre + flow).shift()).iloc[1:].prod() - 1:.2%}"
        )
    group = d.groupby("标的").金额.sum().to_frame()
    group["占比%"] = 100 * group.金额 / total
    table(group)
    st.plotly_chart(px.pie(d, names="类别", values="金额", hole=0.55))
    if group["占比%"].max() > 50:
        st.warning(group["占比%"].idxmax() + " 超过一半，产品数量可能高估了分散程度。")
    if not d.loc[d.类别.isin(["债券", "现金", "活期", "债券与活期"]), "金额"].sum():
        st.warning("录入范围内未发现债券或现金。")
    names = d.基金.str.replace(r"人民币|份额", "", regex=True)
    if set(names[names.str.endswith("A")].str[:-1]) & set(
        names[names.str.endswith("C")].str[:-1]
    ):
        st.warning("发现同名 A/C 份额，请核对费用。")
    mapping = {}
    if mode == "脱敏示例" and all(v[1] == "模拟" for v in pool.values()):
        st.caption("默认按标的模拟序列代替基金，重复标的相关性为1仅用于教学。")
    for name in d.基金.unique():
        options = ["未关联", *pool]
        fallback = d.loc[d.基金 == name, "标的"].iloc[0]
        default = (
            options.index(fallback)
            if fallback in pool and pool[fallback][1] == "模拟"
            else 0
        )
        k = st.selectbox(
            name + " 对应研究池序列", options, index=default, key="map" + str(name)
        )
        if k in pool:
            mapping[name] = pool[k][0].价格
    if len(mapping) > 1:
        p = pd.DataFrame(mapping).dropna()
        heat(p)
        if len(p) >= 21 and (p.tail(21) / p.tail(21).cummax() - 1).min().min() < -0.1:
            st.warning("有基金近21期回撤超过10%。")
    download(d, "持仓.csv")
    st.download_button(
        "导出 JSON", d.to_json(orient="records", force_ascii=False), "持仓.json"
    )


def fees(pool, page):
    tips("A/C/I份额", "QDII")
    a, b = st.columns(2)
    money = a.number_input("金额（元）", 1.0, value=10000.0)
    days = b.slider("预计持有天数", 1, 3650, 365)
    t = np.arange(1, 3651)
    costs = {}
    for col, k in [(a, "A"), (b, "C")]:
        fee = col.number_input(k + " 申购费 %", 0.0, 99.0, 1.2 if k == "A" else 0.0)
        discount = col.number_input(k + " 折扣（1为一折）", 0.0, 10.0, 1.0)
        service = col.number_input(
            k + " 年服务费 %", 0.0, 99.0, 0.0 if k == "A" else 0.3
        )
        tiers = [
            col.number_input(k + " " + n + "赎回 %", 0.0, 99.0, v)
            for n, v in zip(
                ["不足7天", "7至29天", "30至364天", "满365天"], [1.5, 1.0, 0.5, 0.0]
            )
        ]
        costs[k] = money - money / (1 + fee * discount / 1000) * (
            1 - service / 36500
        ) ** t * (
            1 - np.array(tiers)[np.searchsorted([7, 30, 365], t, side="right")] / 100
        )
    df = pd.DataFrame(costs, index=t)
    st.caption("假设市场不涨不跌，服务费按365天计提。实际费率与期限以产品文件为准。")
    lines(df.rename_axis("持有天数"), "费用（元）")
    st.write(f"第{days}天 A {df.A[days]:.2f} 元，C {df.C[days]:.2f} 元。")
    sign = np.sign((df.A - df.C).round(8))
    for _, s in sign.groupby(sign.ne(sign.shift()).cumsum()):
        st.write(
            f"第{s.index[0]}至{s.index[-1]}天　"
            + {-1: "A成本低", 0: "相同", 1: "C成本低"}[s.iloc[0]]
        )
    d = st.session_state.get("当前", example()).copy()
    d["持仓成本"] = d.金额 - d.持仓收益
    st.subheader("同标的合并 · 当前持仓或默认示例")
    table(d.groupby("标的")[["金额", "持仓成本", "持仓收益"]].sum())
    st.caption("限购请核对产品公告。渠道可能共享额度，不能直接相加。")


def school(pool, page):
    st.subheader("风险问答 · 教学示例")
    score = sum(
        st.radio(q, opts, horizontal=True, index=0, format_func=str) == opts[1]
        for q, opts in [
            ("能接受短期较大亏损吗？", ["不能", "可以"]),
            ("五年内不需要这笔钱？", ["可能需要", "不需要"]),
            ("已有应急资金？", ["没有", "有"]),
        ]
    )
    st.write(["保守", "稳健", "平衡", "进取"][score] + "型示例，非正式风险测评。")
    d = st.session_state.get("当前", example())
    actual = d.groupby("类别").金额.sum() * 100 / d.金额.sum()
    known = [
        "美股",
        "A股",
        "港股",
        "欧股",
        "权益",
        "债券",
        "活期",
        "现金",
        "债券与活期",
        "黄金",
    ]
    if not set(actual.index) <= set(known):
        st.warning("存在未分类持仓，已单独排除。")
    now = [
        actual.reindex(known[:5]).sum(),
        actual.reindex(known[5:-1]).sum(),
        actual.get("黄金", 0),
    ]
    ref = np.array([[10, 85, 5], [30, 60, 10], [55, 35, 10], [80, 10, 10]][score])
    table(
        pd.DataFrame(
            {
                "示例范围%": [f"{i - 5}至{i + 5}" for i in ref],
                "已录入或示例%": now,
                "偏离中点（百分点）": now - ref,
            },
            index=["股票", "债券现金", "黄金"],
        )
    )
    st.subheader("每月末定投模拟")
    monthly = st.number_input("每月投入", 1.0, value=500.0)
    n = st.slider("年数", 1, 40, 10)
    r = st.slider("假设年收益率 %", -30, 30, 4)
    m = np.arange(12 * n + 1)

    def fv(v):
        a = (1 + v / 100) ** (1 / 12)
        return monthly * (a**m - 1) / (a - 1) if v else monthly * m

    lines(
        pd.DataFrame(
            {"本金": monthly * m, "假设情景": fv(r), "下跌情景": fv(-8)}
        ).rename_axis("月数"),
        "固定收益率假设，不含费用（元）",
    )
    tips()


def optimize(pool, page):
    from pypfopt import EfficientFrontier, expected_returns, risk_models

    tips("夏普比率", "最大回撤", "相关性")
    st.warning(
        "历史最优不等于未来最优。以下按样本内估计权重，假设每天恢复目标比例，未扣交易费用。"
    )
    keys = st.multiselect("选择基金池", list(pool), list(pool)[:4])
    if len(keys) < 2:
        return
    p = prices(pool, keys)
    if len(p) < 120:
        raise ValueError("至少需要120条共同记录")
    mu = expected_returns.mean_historical_return(p)
    cov = risk_models.CovarianceShrinkage(p).ledoit_wolf()
    weights = {"等权": np.full(len(keys), 1 / len(keys))}
    for name in ["最小波动", "最大夏普"]:
        try:
            ef = EfficientFrontier(mu, cov)
            if name == "最小波动":
                ef.min_volatility()
            else:
                ef.max_sharpe(risk_free_rate=0)
            weights[name] = ef.weights
        except Exception:
            st.warning(name + " 未能求解，请核对历史收益和约束。")
    w = pd.DataFrame(weights, index=keys)
    table(w)
    curves = (1 + p.pct_change().fillna(0).dot(w)).cumprod()
    table(pd.DataFrame({k: metrics(curves[k], 1) for k in curves}).T)
    lines(curves, "历史组合走势")
    heat(p)
