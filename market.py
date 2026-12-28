"""只缓存公开资料。用户导入的文件仅保存在当前会话。"""

import sys
import os
import json
import re
import time
import subprocess
import threading
import unicodedata
from pathlib import Path
from difflib import SequenceMatcher
from tempfile import TemporaryDirectory
import streamlit as st
import numpy as np
import pandas as pd
from config import SEED

ROOT = Path(__file__).resolve().parent
TTL = {"nav": 12, "list": 168, "info": 168, "limit": 4}
DEMO = "离线模拟"
REAL = "AKShare 公开基金"
FILE = "导入净值与披露记录"


def clean(df):
    d = df.copy()
    d.index = pd.to_datetime(d.pop("净值日期"), errors="raise").dt.normalize()
    d = d.sort_index()
    nav = pd.to_numeric(d["单位净值"])
    if (
        d.index.has_duplicates
        or d.index.hasnans
        or len(d) < 2
        or (nav <= 0).any()
        or not np.isfinite(nav).all()
    ):
        raise ValueError("净值日期重复、缺失或净值无效")
    if d.index[-1] > pd.Timestamp.now("Asia/Shanghai").tz_localize(None).normalize():
        raise ValueError("出现未来净值日期")
    # 必须由来源提供含分红口径的日增长率，禁止用缺失值补零。
    r = pd.to_numeric(d["日增长率"]) / 100
    if not np.isfinite(r.iloc[1:]).all() or (r.iloc[1:] <= -1).any():
        raise ValueError("有效日增长率缺失，请检查数据")
    r.iloc[0] = 0
    result = pd.DataFrame({"净值": nav, "价格": (1 + r).cumprod()})
    if "披露时间" in d:
        pub = pd.to_datetime(d["披露时间"], errors="raise")
        if pub.dt.tz is not None or pub.isna().any() or (pub < d.index).any():
            raise ValueError("披露时间请用北京时间，且不能早于净值日")
        result["披露"] = pub
    for field in ["买入确认日", "卖出确认日"]:
        if field in d:
            dates = pd.to_datetime(d[field], errors="raise").dt.normalize()
            if dates.isna().any() or (dates < d.index).any():
                raise ValueError("确认日不得早于下单日")
            result[field] = dates
    return result


@st.cache_resource
def guard():
    return threading.Lock(), {}


def read(kind, code="", refresh=False):
    if kind not in TTL or (code and not re.fullmatch("[0-9]{6}", code)):
        raise ValueError("代码必须为六位数字")
    folder = ROOT / ".cache"
    folder.mkdir(exist_ok=True)
    f = folder / f"{kind}{code}.csv"

    def parse(file):
        d = pd.read_csv(file, dtype={"基金代码": str})
        required = {
            "info": ["基金全称"],
            "list": ["基金代码", "基金简称", "基金类型"],
            "nav": ["净值日期", "单位净值", "日增长率"],
            "limit": ["申购状态", "基金代码", "日累计限定金额"],
        }
        if d.empty or not set(required[kind]) <= set(d):
            raise ValueError("公开数据缺少必要字段")
        if kind == "nav":
            clean(d)
        return d

    lock, state = guard()
    with lock:
        old = None
        if f.exists():
            try:
                old = parse(f)
                if time.time() - f.stat().st_mtime < (
                    60 if refresh else TTL[kind] * 3600
                ):
                    return old, "有效缓存"
            except Exception:
                old = None
        if state.get(kind, 0) < time.time():
            for n in range(2):
                try:
                    time.sleep(max(0, state.get("next", 0) - time.time()))
                    with TemporaryDirectory(dir=folder) as tmp:
                        dest = Path(tmp) / "response.csv"
                        p = subprocess.run(
                            [
                                sys.executable,
                                str(ROOT / "feed.py"),
                                kind,
                                code,
                                str(dest),
                            ],
                            timeout=15,
                            capture_output=True,
                        )
                        if b"429" in p.stderr or b"403 Forbidden" in p.stderr:
                            break
                        p.check_returncode()
                        new = parse(dest)
                        if (
                            old is not None
                            and kind == "nav"
                            and clean(new).index[-1] < clean(old).index[-1]
                        ):
                            raise ValueError("日期倒退")
                        dest.replace(f)
                        return new, "在线获取"
                except Exception:
                    if not n:
                        time.sleep(1)
                finally:
                    state["next"] = time.time() + 1
            state[kind] = time.time() + 180
        if old is not None:
            return old, "已过期，仅供历史研究"
        raise ValueError("数据源不可用，已暂停请求。可选择离线模拟。")


def norm(s):
    s = unicodedata.normalize("NFKC", str(s)).upper()
    for word in [
        "证券投资基金",
        "基金",
        "型",
        "人民币",
        "发起式",
        "QDII",
        "份额",
        "指数",
    ]:
        s = s.replace(word, "")
    return re.sub(r"[^A-Z0-9一-龥]", "", s)


def share(s):
    s = norm(s)
    return (
        s[-1]
        if re.search(r"(?<![A-Z])[ACI]$", s) or s.endswith(("ETFA", "ETFC", "ETFI"))
        else "未知"
    )


def matches(d, q):
    a = norm(q)
    if not a:
        raise ValueError("请填写基金名称")

    def score(s):
        b = norm(s)
        return (
            SequenceMatcher(None, a, b).ratio()
            + int(a in b)
            - int(share(q) != "未知" and share(s) != share(q))
        )

    return d.loc[d["基金简称"].map(score).nlargest(10).index]


def source():
    ss = st.session_state
    choices = [SNAP, FILE, DEMO]
    if os.getenv("FUNDLAB_LOCAL_LIVE") == "1":
        choices.append(REAL)
    mode = st.radio("数据来源", choices, key="mode")
    if mode == SNAP:
        st.caption("只读取公开快照，刷新页面不会访问行情接口。")
        ss["筛选"] = st.text_input("筛选快照中的基金名称或代码")
    ss.setdefault("funds", {})
    ss.setdefault("files", {})
    try:
        if mode == REAL:
            q = st.text_input("基金全称或简称", "摩根纳斯达克100指数(QDII)人民币A")
            if st.button("搜索基金目录"):
                d, status = read("list")
                ss["catalog"] = d
                st.caption(status)
            d = ss.get("catalog")
            pick = ""
            if d is not None:
                choices = matches(d, q)
                labels = {
                    r.基金代码: r.基金代码 + " · " + r.基金简称
                    for r in choices.itertuples()
                }
                selection = st.selectbox("候选基金", ["请选择", *labels.values()])
                pick = selection[:6] if selection != "请选择" else ""
            code = st.text_input("手动更正代码（优先）").strip() or pick
            if st.button("核对全称与份额"):
                if d is None:
                    d, _ = read("list")
                row = d[d.基金代码 == code]
                if row.empty:
                    raise ValueError("未在目录中找到该代码")
                short = row.iloc[0].基金简称
                try:
                    info, _ = read("info", code)
                    full = str(info.iloc[0]["基金全称"])
                    if "基金代码" in info and str(info.iloc[0]["基金代码"]) != code:
                        raise ValueError()
                except Exception:
                    full = "全称未核实，请对照产品文件"
                ss["verified"] = (code, q, short, full)
            if ss.get("verified", ())[:2] == (code, q):
                _, _, short, full = ss["verified"]
                kind = share(short)
                st.write(code, short, full, "目录份额 " + kind)
                if (
                    (
                        kind != "未知"
                        and (
                            share(q) not in ("未知", kind)
                            or share(full) not in ("未知", kind)
                        )
                    )
                    or ("人民币" in q and "美元" in short)
                    or ("美元" in q and "人民币" in short)
                ):
                    st.error("名称和份额可能不一致，请修改关键词或代码。")
                elif kind == "未知" and share(q) != "未知":
                    st.warning("目录无法核实份额，请改用精确简称并核对产品文件。")
                elif st.checkbox(
                    "已人工核对基金、币种和份额", key="ok" + code + q
                ) and st.button("加入或更新研究池"):
                    raw, status = read("nav", code)
                    ss.funds[code + " " + short] = (clean(raw), status)
            if st.button("查询池中基金限购"):
                limit, status = read("limit")
                st.write(status)
                st.dataframe(limit[limit.基金代码.isin([k[:6] for k in ss.funds])])
            if st.button(
                "刷新研究池净值", help="重新请求全部已添加基金，最短刷新间隔60秒"
            ):
                for key in list(ss.funds):
                    raw, status = read("nav", key[:6], True)
                    ss.funds[key] = (clean(raw), status)
            if st.button("清空研究池"):
                ss.funds.clear()
        elif mode == FILE:
            st.caption(
                "北京时间。日增长率按百分点填写，1 代表上涨 1%。披露时间可整列删除。可另加买入确认日、卖出确认日两列覆盖确认延迟参数。"
            )
            st.download_button(
                "净值模板",
                "净值日期,单位净值,日增长率,披露时间\n".encode("utf-8-sig"),
                "净值.csv",
            )
            file = st.file_uploader("单基金 CSV", type="csv")
            if file and st.button("导入序列"):
                ss.files[file.name] = (clean(pd.read_csv(file)), "用户提供，未独立核验")
            if st.button("清空导入"):
                ss.files.clear()
    except Exception as e:
        st.warning(
            str(e) if isinstance(e, ValueError) else "获取失败，仍可使用离线模拟"
        )


ASSETS = [
    "沪深300",
    "中证500",
    "中证A500",
    "纳斯达克100",
    "标普500",
    "恒生科技",
    "黄金",
    "纯债",
    "德国DAX",
    "法国CAC40",
]


@st.cache_data
def demo():
    rng = np.random.default_rng(SEED)
    idx = pd.bdate_range("2019-01-01", "2025-12-31", name="净值日期")
    common = rng.normal(0, 0.006, len(idx))
    data = {}
    for i, name in enumerate(ASSETS):
        r = (common + rng.normal(0.00025, 0.01, len(idx))) * (0.09 if i == 7 else 1)
        v = np.cumprod(1 + r)
        data[name] = (pd.DataFrame({"价格": v, "净值": v}, index=idx), "模拟")
    return data


def pool():
    ss = st.session_state
    funds = ss.funds if ss.mode == REAL else ss.files if ss.mode == FILE else {}
    if ss.mode == SNAP:
        try:
            m = json.loads((ROOT / "data/index.json").read_text(encoding="utf-8"))
            funds = load_snapshot(json.dumps(m, ensure_ascii=False))
            if not funds:
                raise ValueError()
            st.caption(
                "公开快照 · 最近检查 " + m["checked"] + " 北京时间 · 各产品净值日不同"
            )
            q = ss.get("筛选", "").strip()
            if q:
                subset = {k: v for k, v in funds.items() if q.lower() in k.lower()}
                if subset:
                    funds = subset
                else:
                    st.info("快照中没有匹配项，仍显示全部。")
        except Exception:
            st.warning("公开快照不可用，已切换为模拟数据。")
    if not funds:
        st.info(
            "当前为离线模拟，所有行情和模型成绩均为虚拟数据。请在侧栏加入基金切换。"
        )
        funds = demo()
    elif ss.mode == REAL:
        st.caption("仅显示当前研究池。请在侧栏逐只加入基金。")
    with st.expander("各基金最新净值日期与来源", expanded=False):
        st.dataframe(
            pd.DataFrame(
                [
                    [k, str(d.index[-1].date()), d.净值.iloc[-1], s]
                    for k, (d, s) in funds.items()
                ],
                columns=["研究对象", "净值日期", "单位净值", "来源状态"],
            ),
            hide_index=True,
        )
    return funds


SNAP = "公开快照"


@st.cache_data(max_entries=3, show_spinner=False)
def load_snapshot(manifest):
    funds = {}
    for name, item in json.loads(manifest)["funds"].items():
        code = item["code"]
        if not re.fullmatch("[0-9]{6}", code):
            continue
        try:
            d = clean(pd.read_csv(ROOT / "data" / (code + ".csv")))
            status = item["status"]
            if str(d.index[-1].date()) != item["asof"]:
                continue
            funds[code + " " + name] = (d, status)
        except Exception:
            continue
    return funds
