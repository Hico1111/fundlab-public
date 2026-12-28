"""执行 streamlit run app.py 启动。"""

import streamlit as st
from config import NOTICE, GLOSS
import market
import pages
import labs
from pathlib import Path
import json

st.set_page_config(page_title="定投研究所", page_icon="📐", layout="wide")
routes = {
    "每日行情": pages.dashboard,
    "持仓体检": pages.holdings,
    "费率助手": pages.fees,
    "定投回测": labs.research,
    "模型实验室": labs.research,
    "新手学院": pages.school,
    "组合优化": pages.optimize,
}
st.html("""<style>
.stMainBlockContainer{max-width:1200px;padding-top:3.9rem}
[data-testid="stDataFrame"],[data-testid="stDataEditor"],[data-testid="stPlotlyChart"]{max-width:100%;min-width:0;overflow-x:auto}
[data-testid="stVerticalBlock"],[data-testid="stColumn"]{min-width:0}
@media(max-width:680px){
.stMainBlockContainer{padding:3.6rem 1rem 2rem}
.stMain h1{font-size:1.65rem}.stMain h2,.stMain h3{font-size:1.22rem}
.stMain p,.stMain label{overflow-wrap:anywhere}
.stMain button{min-height:44px}
.stMain input{font-size:16px!important}
.stMain [data-testid="stColumn"]{flex:1 1 100%!important;width:100%!important}
}
</style>""")
st.caption("定投研究所   /   FUNDLAB")
page = st.selectbox("研究工具", list(routes), label_visibility="collapsed")
with st.sidebar:
    st.title("研究设置")
    market.source()

st.title(page)
st.warning(NOTICE)
st.caption(GLOSS["QDII"])
try:
    pool = market.pool()
    if page == "模型实验室" and st.session_state.mode == market.SNAP:
        file = Path(__file__).parent / "data/model.json"
        if file.exists():
            report = json.loads(file.read_text(encoding="utf-8"))
            with st.expander(
                "预训练周报 · " + report["基金"] + " · 截至 " + report["截至"],
                expanded=True,
            ):
                st.caption(
                    "固定研究对象，与下方自选实验分开。"
                    + report["假设"]
                    + " 收益口径差异记录 "
                    + str(report["差异记录数"])
                    + " 条。"
                )
                st.dataframe(report["样本外得分"], width="stretch")
                with st.expander("周报训练记录"):
                    st.json(report)
    routes[page](pool, page)
except Exception as exc:
    st.error("本次分析未完成，未产生新结论。请检查数据和参数。")
    if isinstance(exc, ValueError):
        st.info(str(exc)[:250])
    else:
        st.caption("错误类型 " + type(exc).__name__)
