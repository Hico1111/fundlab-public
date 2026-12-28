"""七页共享的图表、术语及下载组件。"""

import streamlit as st
import plotly.express as px
from config import GLOSS


def tips(*keys):
    with st.expander("看不懂指标？点这里看大白话"):
        for key in keys or GLOSS:
            st.markdown(f"**{key}**　{GLOSS[key]}")


def table(df):
    st.dataframe(df, hide_index=False, width="stretch")


def download(df, name):
    st.download_button(
        "下载 " + name, df.to_csv(index=True).encode("utf-8-sig"), name, "text/csv"
    )


def lines(df, title):
    fig = px.line(
        df, title=title, labels={"value": "数值", "variable": "系列", "index": "日期"}
    )
    fig.update_layout(
        legend_orientation="h", hovermode="x unified", margin=dict(l=8, r=8)
    )
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})


def heat(prices):
    if prices.shape[1] < 2:
        st.info("至少需要两条独立净值序列才能计算相关性。")
        return
    corr = prices.pct_change(fill_method=None).corr(min_periods=30)
    st.plotly_chart(
        px.imshow(
            corr,
            zmin=-1,
            zmax=1,
            color_continuous_scale="RdBu_r",
            text_auto=".2f",
            title="日收益相关性 · 至少30条共同记录",
        )
    )
