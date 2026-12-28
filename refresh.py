"""仅由维护者和 Actions 执行。按精确简称查目录，不接收访客输入。"""

from pathlib import Path
import sys
import subprocess
import tempfile
import json
import time
import os
from datetime import datetime
from zoneinfo import ZoneInfo
import pandas as pd
from market import clean
from model import walk

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
NAMES = [
    "华夏沪深300ETF联接A",
    "嘉实中证500ETF联接A",
    "华夏纯债债券A",
    "华安黄金ETF联接A",
    "摩根纳斯达克100指数(QDII)人民币A",
    "摩根标普500指数(QDII)人民币A",
    "广发恒生科技ETF联接(QDII)A",
]
NOW = datetime.now(ZoneInfo("Asia/Shanghai"))


def fetch(tmp, kind, code=""):
    path = Path(tmp) / f"{kind}{code}.csv"
    proc = subprocess.run(
        [sys.executable, str(ROOT / "feed.py"), kind, code, str(path)],
        capture_output=True,
        timeout=35,
    )
    if any(
        tag in proc.stderr for tag in (b"429", b"403 Forbidden", b"Too Many Requests")
    ):
        raise SystemExit("数据源拒绝访问，本轮立即停止")
    proc.check_returncode()
    return pd.read_csv(path, dtype={"基金代码": str})


def save(path, content):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(content, encoding="utf-8")
    tmp.replace(path)


def write_json(path, doc):
    save(
        path,
        json.dumps(doc, ensure_ascii=False, indent=2, allow_nan=False, default=str)
        + "\n",
    )


def update():
    DATA.mkdir(exist_ok=True)
    manifest = DATA / "index.json"
    old = json.loads(manifest.read_text())["funds"] if manifest.exists() else {}
    current = {}
    passed = 0
    with tempfile.TemporaryDirectory() as tmp:
        directory = fetch(tmp, "list")
        for name in NAMES:
            try:
                hit = directory.loc[directory["基金简称"] == name, "基金代码"]
                if (
                    len(hit) != 1
                    or not str(hit.iloc[0]).isdigit()
                    or len(hit.iloc[0]) != 6
                ):
                    raise ValueError("目录不唯一")
                code = hit.iloc[0]
                if name in old and code != old[name]["code"]:
                    raise ValueError("代码变动须人工确认")
                time.sleep(3)
                raw = fetch(tmp, "nav", code)[["净值日期", "单位净值", "日增长率"]]
                d = clean(raw)
                file = DATA / f"{code}.csv"
                if len(d) < 300 or d.index[-1].date() > NOW.date():
                    raise ValueError("无效历史")
                if file.exists():
                    prior = clean(pd.read_csv(file))
                    if not prior.index.isin(d.index).all():
                        raise ValueError("缺少历史记录")
                # 仅写入经过校验的数值与日期，禁止写入其他字段。
                safe = pd.DataFrame(
                    {
                        "净值日期": d.index.strftime("%Y-%m-%d"),
                        "单位净值": d.净值.values,
                        "日增长率": pd.to_numeric(
                            raw.sort_values("净值日期")["日增长率"]
                        )
                        .fillna(0)
                        .values,
                    }
                )
                save(file, safe.to_csv(index=False))
                current[name] = {
                    "code": code,
                    "asof": str(d.index[-1].date()),
                    "status": "公开净值",
                    "differences": int(
                        (
                            (d.价格.pct_change() - d.净值.pct_change()).abs() > 0.0002
                        ).sum()
                    ),
                }
                passed += 1
                print(name, current[name], flush=True)
            except Exception as e:
                print("::warning::" + name + " 未更新 " + type(e).__name__, flush=True)
                if name in old:
                    current[name] = {**old[name], "status": "本轮未更新，沿用旧值"}
    if not passed:
        raise RuntimeError("数据源不可用，保留上次快照")
    write_json(manifest, {"checked": NOW.strftime("%Y-%m-%d %H:%M"), "funds": current})
    report = DATA / "model.json"
    if NAMES[0] in current and (
        not report.exists() or "--train" in sys.argv or os.getenv("TRAIN") == "true"
    ):
        try:
            fund = current[NAMES[0]]
            if fund["status"] != "公开净值":
                raise ValueError("过期")
            d = clean(pd.read_csv(DATA / (fund["code"] + ".csv")))
            end = d.index[-1]
            _, meta = walk(d, 2, end - pd.Timedelta(days=365), end)
            meta.update(
                {
                    "基金": NAMES[0],
                    "截至": fund["asof"],
                    "来源": "AKShare 单位净值走势 · 来源日增长率",
                    "差异记录数": fund["differences"],
                    "假设": "滞后两期18点可见，未逐日核实。仅供实验。",
                }
            )
            write_json(report, meta)
        except Exception as exc:
            print("::warning::模型未更新 " + type(exc).__name__)
            (DATA / "training_failed.tmp").touch()
    if passed < len(NAMES):
        (DATA / "partial.tmp").touch()


if __name__ == "__main__":
    update()
