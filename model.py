"""按北京时间14点决策。特征按已披露前缀构造，标签严格排除当天。"""

import platform
from importlib.metadata import version
from datetime import datetime, timezone
import numpy as np
import pandas as pd
from sklearn.dummy import DummyClassifier
from sklearn.metrics import (
    roc_auc_score,
    brier_score_loss,
    confusion_matrix,
    precision_score,
    recall_score,
)
from config import SEED, VERSION

H = 20


def visible(d, lag):
    # 当某期晚报时，不能提前引入依赖该期的后续复合收益。
    day = d.index
    if "披露" in d:
        known = d["披露"].cummax()
    else:
        if lag < 1:
            raise ValueError("至少延迟一个净值观测日")
        known = day.to_series().shift(-lag) + pd.Timedelta(hours=18)
    # 净值日当天不使用当天收盘值，即使输入错误地记录了更早披露。
    earliest = day.to_series() + pd.Timedelta(hours=18)
    return known.where(known.isna() | (known >= earliest), earliest)


def features(d, lag):
    p = d["价格"]
    z = pd.DataFrame(index=p.index)
    for n in (5, 20, 60, 120):
        z[f"{n}日收益"] = p.pct_change(n, fill_method=None)
    for n in (20, 60):
        z[f"{n}日波动"] = p.pct_change(fill_method=None).rolling(n).std()
        z[f"{n}日乖离"] = p / p.rolling(n).mean() - 1
    z["60日分位"] = p.rolling(60).rank(method="max", pct=True)
    z["历史回撤"] = p / p.cummax() - 1
    dx = p.diff()
    total = dx.abs().rolling(14).sum()
    z["RSI"] = dx.clip(lower=0).rolling(14).sum().div(total).mask(total == 0, 0.5) * 100
    z["可见净值日"] = p.index
    z["可用时刻"] = visible(d, lag)
    right = z.dropna(subset=["可用时刻"]).reset_index(drop=True)
    left = pd.DataFrame({"决策": p.index + pd.Timedelta(hours=14)})
    result = pd.merge_asof(
        left,
        right,
        left_on="决策",
        right_on="可用时刻",
        direction="backward",
        allow_exact_matches=False,
    )
    result.index = p.index
    return result.drop(columns=["决策", "可见净值日", "可用时刻"]), result[
        ["可见净值日", "可用时刻"]
    ]


def targets(d, lag):
    # 每一行只有 t+1 到 t+20，窗口内部先高后低才构成回撤。
    p = d["价格"]
    w = pd.concat([p.shift(-j) for j in range(1, H + 1)], axis=1)
    y = ((w / w.cummax(axis=1) - 1).min(axis=1) < -0.05).astype(float)
    return y.where(w.notna().all(axis=1)), visible(d, lag).shift(-H)


def scores(y, probs):
    pred = probs >= 0.5
    tn, fp, fn, tp = confusion_matrix(y, pred, labels=[0, 1]).ravel()
    return {
        "ROC-AUC": float(roc_auc_score(y, probs)) if y.nunique() > 1 else None,
        "Brier": float(brier_score_loss(y, probs, pos_label=1)),
        "精准率": float(precision_score(y, pred, zero_division=0)),
        "召回率": float(recall_score(y, pred, zero_division=0)),
        "真阴": int(tn),
        "误报": int(fp),
        "漏报": int(fn),
        "真阳": int(tp),
    }


def walk(d, lag, start, end):
    try:
        from lightgbm import LGBMClassifier
    except OSError as exc:
        raise ValueError("LightGBM 未加载，请按 README 配置 OpenMP 运行库。") from exc
    X, audit = features(d, lag)
    y, mature = targets(d, lag)
    # 不用标签是否存在来决定交易区间。尾部仍能产生信号，评价时再排除。
    X = X.loc[:end].dropna()
    n = len(X.loc[start:])
    if n < 12 or len(X) - n < 100 + H:
        raise ValueError(
            "测试期至少12期，开始前需约250期历史，请缩短测试区间或增加历史"
        )
    folds = []
    logs = []
    importance = []
    # 首折长度允许余数，覆盖用户选择的整个样本外区间。
    chunks = np.array_split(np.arange(len(X) - n, len(X)), 4)
    for test in chunks:
        first = X.index[test[0]]
        train = X.iloc[: test[0] - H]
        train = train.loc[mature.reindex(train.index) < first + pd.Timedelta(hours=14)]
        labels = y.loc[train.index].astype(int)
        if len(train) < 80 or labels.nunique() < 2:
            raise ValueError("训练期样本不足或只有一个类别，无法进行可靠对照")
        model = LGBMClassifier(
            n_estimators=80,
            num_leaves=7,
            learning_rate=0.04,
            min_child_samples=20,
            random_state=SEED,
            n_jobs=1,
            deterministic=True,
            force_col_wise=True,
            verbosity=-1,
            importance_type="gain",
        )
        dummy = DummyClassifier(strategy="most_frequent")
        tx = X.iloc[test]
        out = audit.loc[tx.index].copy()
        for name, clf in [("模型", model), ("多数类", dummy)]:
            clf.fit(train, labels)
            out[name] = clf.predict_proba(tx)[:, 1]
        out["训练期发生率"] = float(labels.mean())
        out["实际"] = y.loc[tx.index].where(
            mature.loc[tx.index]
            <= pd.Timestamp(end) + pd.Timedelta(hours=23, minutes=59)
        )
        logs.append(out)
        importance.append(model.feature_importances_)
        folds.append(
            {
                "训练起": str(train.index[0].date()),
                "训练止": str(train.index[-1].date()),
                "最后标签可用": str(mature.loc[train.index].max()),
                "测试起": str(first.date()),
                "测试止": str(tx.index[-1].date()),
                "训练数": len(train),
                "测试数": len(tx),
            }
        )
    pred = pd.concat(logs)
    valid = pred.dropna(subset=["实际"])
    evals = (
        {k: scores(valid.实际, valid[k]) for k in ["模型", "多数类", "训练期发生率"]}
        if len(valid)
        else {}
    )
    meta = {
        "版本": VERSION,
        "种子": SEED,
        "完成时间UTC": datetime.now(timezone.utc).isoformat(),
        "Python": platform.python_version(),
        "库版本": {
            k: version(k)
            for k in [
                "pandas",
                "numpy",
                "scikit-learn",
                "lightgbm",
                "akshare",
                "scipy",
                "streamlit",
                "quantstats",
            ]
        },
        "特征": list(X.columns),
        "区间": folds,
        "样本外得分": evals,
        "已成熟样本": len(valid),
        "参数": model.get_params(),
        "规则": "未来第1至20期窗口内部最大回撤超过5%，概率阈值0.5",
        "平均增益": dict(zip(X.columns, np.mean(importance, axis=0).tolist())),
    }
    return pred, meta
