"""历史实验和模型实验共享同一执行引擎及费用设置。"""

import json
import io
import zipfile
import hashlib
import html
import streamlit as st
import pandas as pd
from components import tips, lines, table
from config import NOTICE, SEED, VERSION
from model import walk, visible
from backtest import adjust, simulate
from market import share


def fee_form(name, can_gross):
    with st.expander("费用与限购 · " + name):
        st.caption(
            "示例费率，须根据产品和渠道修改。百分数填写，例如1.5代表1.5%。限购为每个可申购日的含费上限。"
        )
        c = st.columns(2)

        def number(title, v, i=0, limit=100.0):
            return c[i].number_input(
                title, 0.0, limit, float(v), format="%.4f", key=name + title
            )

        front = number("折后申购费 %", 0 if share(name) == "C" else 0.12)
        cap = number("每日上限（元，0 表示暂停）", 1000000, 1, 1e10)
        tiers = [
            number(title, v, i % 2) / 100
            for i, (title, v) in enumerate(
                zip(
                    ["不足7天 %", "7至29天 %", "30至364天 %", "365天及以上 %"],
                    [1.5, 1.0, 0.5, 0.0],
                )
            )
        ]
        buy = number("买入确认延后自然日", 1, 0, 30.0)
        sell = number("卖出确认延后自然日", 1, 1, 30.0)
        embedded = st.checkbox(
            "已扣销售服务费的公布净值", True, disabled=not can_gross, key=name + "net"
        )
        rate = number(
            "销售服务年费率 %（仅未扣费序列生效）",
            0.3 if share(name) == "C" else 0.0,
            1,
            10.0,
        )
        return {
            "申购": front / 100,
            "限购": cap,
            "赎回": tiers,
            "买确认": int(buy),
            "卖确认": int(sell),
            "净值内扣": embedded,
            "服务年费": 0 if embedded else rate / 100,
        }


def export(meta, summary, ledger, pred, data):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:

        def csv(name, d):
            z.writestr(name + ".csv", d.to_csv().encode("utf-8-sig"))

        csv("策略对照", summary)
        csv("账本", pd.concat(ledger, names=["策略", "日期"]))
        if pred is not None:
            csv("样本外概率", pred)
        for i, d in enumerate(data.values()):
            csv("输入" + str(i + 1), d)
        js = json.dumps(
            meta, ensure_ascii=False, indent=2, default=str, allow_nan=False
        )
        z.writestr("元信息.json", js)
        z.writestr(
            "报告.html",
            '<meta charset="utf-8"><h1>定投研究所</h1><p>'
            + NOTICE
            + "</p>"
            + summary.to_html()
            + "<pre>"
            + html.escape(js)
            + "</pre>",
        )
    return buf.getvalue()


def research(pool, page):
    ml = page == "模型实验室"
    tips(
        "样本外",
        "最大回撤",
        "夏普比率",
        "XIRR",
        "ROC-AUC",
        "Brier",
        "精准率 / 召回率",
        "RSI",
        "均线乖离",
    )
    if ml:
        keys = [st.selectbox("训练对象", list(pool))]
    else:
        keys = st.multiselect(
            "选择基金（共同净值日成交）", list(pool), default=list(pool)[:1]
        )
    if not keys:
        return
    data = {k: pool[k][0].copy() for k in keys}
    first = max(d.index.min() for d in data.values())
    last = min(d.index.max() for d in data.values())
    if first >= last:
        raise ValueError("没有共同历史")
    a, b = st.columns(2)
    start = pd.Timestamp(
        a.date_input(
            "样本外开始" if ml else "回测开始",
            max(first, last - pd.Timedelta(days=365)),
            min_value=first,
            max_value=last,
        )
    )
    end = pd.Timestamp(
        b.date_input("结束日期（末日清仓）", last, min_value=first, max_value=last)
    )
    if start >= end:
        raise ValueError("开始日期应早于结束日期")
    freq = a.selectbox("定投频率", ["日", "周", "双周", "月"], 1)
    amount = b.number_input("每期计划买入（元）", 1.0, value=200.0)
    budget = a.number_input("期初统一预算（元）", 1.0, value=12000.0)
    target = b.number_input("止盈触发涨幅 %", 1.0, value=10.0) / 100
    lag = st.slider("缺少披露时间时，延后几个有效净值日的18点才可用", 1, 10, 2)
    st.caption(
        "北京时间14点决策。估算模式默认延后两期，第三期下单。需要严格核验时请导入真实逐日披露时间。"
    )
    strict = st.checkbox("只允许带披露时间的输入")
    raw = {}
    fees = {}
    sources = {}
    for k, d in data.items():
        status = pool[k][1]
        sources[k] = status
        if strict and "披露" not in d:
            st.warning("该序列没有逐条披露记录，严格模式已停止。")
            return
        raw[k] = (
            st.number_input(k + " · 相对权重", 0.0, value=1.0) if len(keys) > 1 else 1.0
        )
        fees[k] = fee_form(k, status in ("模拟", "用户提供，未独立核验"))
        gap = (d.价格.pct_change() - d.净值.pct_change()).abs() > 0.0002
        if gap.any():
            with st.expander(
                k + " · 日增长率与净值变化差异超过2个基点（0.02%）", expanded=True
            ):
                table(d.loc[gap])
                basis = st.radio(
                    "请核对分红、折算和异常零值",
                    [
                        "暂不运行",
                        "使用来源日增长率",
                        "使用单位净值（确认期间无分红拆分）",
                    ],
                    key="basis" + k,
                )
                if basis == "暂不运行":
                    return
                if basis.startswith("使用单位"):
                    d["价格"] = d.净值 / d.净值.iloc[0]
                sources[k] += " · " + basis
        data[k] = adjust(d, fees[k]["服务年费"])
        data[k]["可用"] = visible(data[k], lag)
    if not sum(raw.values()):
        raise ValueError("总权重不能为零")
    weights = {k: v / sum(raw.values()) for k, v in raw.items()}
    params = {
        "研究对象": keys,
        "来源": sources,
        "数据模式": st.session_state.mode,
        "时间范围": [str(start), str(end)],
        "权重": weights,
        "输入区间": {
            k: [str(d.index.min()), str(d.index.max())] for k, d in data.items()
        },
        "披露": {
            k: "用户披露时间" if "披露" in d else f"假设延后{lag}期18点"
            for k, d in data.items()
        },
        "费率": fees,
        "频率": freq,
        "每期": amount,
        "预算": budget,
        "止盈": target,
        "种子": SEED,
        "版本": VERSION,
        "输入摘要": {
            k: hashlib.sha256(d.to_csv().encode()).hexdigest() for k, d in data.items()
        },
    }
    with st.expander("模型透明度与局限说明" if ml else "交易假设与局限", expanded=True):
        st.write(
            "预算期初一次到账，现金零收益，末日按净值全部赎回。XIRR 衡量整笔预算，短期年化可能极端。表中比率用小数，0.1 即10%。"
        )
        st.write(
            "均线策略按60期乖离分五档，边界为 −20%、−10%、10%、20%，投入倍数为2、1.5、1、0.75、0.5。历史不足按1倍。止盈卖出一半转现金，后续使用剩余原预算。"
        )
        st.write(
            "随机策略每期等概率投入25%或100%。全仓基准从首日尽快买满，受限购影响逐日重试。其他策略未用余额保留。"
        )
        st.write(
            "按净值日模拟可交易日，按确认自然日偏移计费，未模拟节假日确认、历史限购变化、到账延迟和份额锁定。已内扣费用不再扣减。调整后的价格视为分红再投资，份额沿用原批次。"
        )
        if ml:
            st.write(
                "四折扩展窗口训练，每折隔离20期，再剔除未披露标签。预测未来第1至20期内峰谷跌幅超过5%的概率，达到50%时只投计划的25%。多数类基准输出0或1。另用每折训练期的风险发生率作为概率基准，Brier 越低越好。"
            )
            st.write(
                "特征无全样本标准化。尾部未成熟标签只交易不评分。标签重叠，样本不独立。历史数据可能修订，用户选择基金和反复调整参数都会带来偏差。"
            )
    slot = "last_" + page
    if st.button("用当前最新序列重新训练" if ml else "运行历史回测", type="primary"):
        st.session_state.pop(slot, None)
        with st.spinner("正在核对样本与交易账本"):
            pred, meta = walk(data[keys[0]], lag, start, end) if ml else (None, {})
            summary, ledger = simulate(
                data,
                weights,
                start,
                end,
                freq,
                amount,
                budget,
                fees,
                lag,
                pred["模型"] if ml else None,
                target,
            )
            meta.update(params)
            st.session_state[slot] = (params, meta, pred, summary, ledger)
    result = st.session_state.get(slot)
    if not result or result[0] != params:
        st.caption(
            "参数变化后请重新运行。在线数据请先在侧栏更新，训练按钮仅使用当前序列。"
        )
        return
    _, meta, pred, summary, ledger = result
    if ml:
        st.subheader("样本外验证")
        table(pd.DataFrame(meta["区间"]))
        if meta["样本外得分"]:
            table(pd.DataFrame(meta["样本外得分"]).T)
            st.caption(
                "真阴、误报、漏报、真阳为混淆矩阵。没有预测正例时精准率按0计，单类别时不计算AUC。"
            )
        else:
            st.warning("没有已成熟标签，不能评价预测能力。")
        st.bar_chart(
            pd.Series(meta["平均增益"], name="各折平均分裂增益").sort_values(),
            horizontal=True,
        )
        st.caption("增益衡量模型分裂时用到该特征的程度，不代表因果。")
        diff = summary.loc["模型定投", "收益额"] - summary.loc["固定定投", "收益额"]
        st.info(f"模型相对固定定投期末差额 {diff:+,.2f} 元。仅代表当前输入和区间。")
        with st.expander("逐日信号及披露审计"):
            table(pred)
    st.caption("买入列为累计含费买入额。夏普交叉校验来自 QuantStats，留空表示不可用。")
    table(summary)
    lines(pd.DataFrame({k: d.资产 for k, d in ledger.items()}), "含现金总资产（元）")
    with st.expander("训练与交易元信息"):
        st.json(meta)
    st.download_button(
        "下载回测明细 CSV",
        pd.concat(ledger, names=["策略", "日期"]).to_csv().encode("utf-8-sig"),
        "交易明细.csv",
    )
    st.download_button(
        "下载完整实验（HTML、CSV、JSON）",
        export(meta, summary, ledger, pred, data),
        "FundLab.zip",
    )
