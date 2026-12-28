"""对待发布数据实行白名单检查，失败时阻止自动提交。"""

import json
import re
import subprocess
from pathlib import Path
import pandas as pd
from refresh import NAMES, DATA
from market import clean


def check():
    info = json.loads((DATA / "index.json").read_text(encoding="utf-8"))
    assert set(info) == {"checked", "funds"} and info["funds"]
    allowed = {"data/model.json", "data/index.json"}
    for name, item in info["funds"].items():
        assert name in NAMES and set(item) == {"code", "asof", "status", "differences"}
        assert re.fullmatch(r"[0-9]{6}", item["code"])
        assert item["status"] in ("公开净值", "本轮未更新，沿用旧值")
        file = DATA / (item["code"] + ".csv")
        allowed.add("data/" + file.name)
        raw = pd.read_csv(file)
        assert list(raw) == ["净值日期", "单位净值", "日增长率"]
        assert raw["净值日期"].str.fullmatch(r"\d{4}-\d{2}-\d{2}").all()
        assert str(clean(raw).index[-1].date()) == item["asof"]
    report = json.loads((DATA / "model.json").read_text(encoding="utf-8"))
    assert report["基金"] == NAMES[0] and "样本外得分" in report
    files = subprocess.check_output(["git", "ls-files", "-z"]).decode().split("\0")
    for name in set(files) | allowed:
        if not name:
            continue
        path = Path(name)
        if name.startswith("data/"):
            assert name in allowed, name
        assert not path.is_symlink() and path.is_file(), name
        content = path.read_text(encoding="utf-8")
        if re.search(
            r"gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[a-zA-Z0-9_]{30,}|-----BEGIN [A-Z ]*PRIVATE KEY-----|/U[s]ers/[^/]+/|[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}",
            content.replace(
                "41898282+github-actions[bot]@users.noreply.github.com", ""
            ),
        ):
            raise ValueError("疑似隐私或凭据，请核对 " + name)
    print("公开数据格式和已跟踪文件检查通过")


if __name__ == "__main__":
    check()
