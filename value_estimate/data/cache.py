"""本地缓存层（design 决策 8：自然失效、无手动刷新）。

按数据性质设不同失效口径：
- trade_day   行情/PE-PB/利率 → 同一自然日内命中，跨日重拉
- report_period 财报 → TTL 1 天（财报按报告期更新，日内不变；每日重核成本极低）
- static      行业等 → TTL 7 天
"""

from __future__ import annotations

import datetime
import hashlib
import pickle
from typing import Callable

from value_estimate.config import CACHE_DIR

_TTL_SECONDS = {"report_period": 86_400, "static": 7 * 86_400}


def _path(key: str):
    digest = hashlib.md5(key.encode("utf-8")).hexdigest()
    return CACHE_DIR / f"{digest}.pkl"


def cached(key: str, kind: str, fetch: Callable[[], object]) -> object:
    """带失效策略的取数：命中返回缓存，否则调用 fetch 并写缓存。

    fetch 抛错时不写缓存、直接向上抛（失败即报错，design 决策 7）。
    """
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = _path(key)
    now = datetime.datetime.now()

    if path.exists():
        try:
            entry = pickle.loads(path.read_bytes())
            stamp: datetime.datetime = entry["stamp"]
            if kind == "trade_day":
                fresh = stamp.date() == now.date()
            else:
                fresh = (now - stamp).total_seconds() < _TTL_SECONDS.get(kind, 86_400)
            if fresh:
                return entry["data"]
        except Exception:
            pass  # 缓存损坏 → 重新拉取

    data = fetch()
    try:
        path.write_bytes(pickle.dumps({"stamp": now, "data": data}))
    except Exception:
        pass  # 写缓存失败不影响主流程
    return data
