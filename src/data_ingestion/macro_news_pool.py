"""Macro news pool: CCTV + Baidu economic news, decoupled from per-stock CSVs.

Files written under `outputs/system/macro_news/`:
- cctv_YYYYMM.csv — month shards, queryable by date
- baidu_snapshot.csv — dedupe-append by url (Baidu API has no date filter)
- .last_error.json — debug breadcrumb on any failure
"""

from __future__ import annotations

import datetime as _dt
import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Optional

import pandas as pd

from src.config.settings import PROJECT_ROOT

LOGGER = logging.getLogger(__name__)

_MACRO_NEWS_ROOT: Path = PROJECT_ROOT / "outputs" / "system" / "macro_news"
_TTL_SECONDS = 24 * 3600
_SCHEMA = ["date", "source", "title", "content", "url"]


def _ensure_root() -> Path:
    _MACRO_NEWS_ROOT.mkdir(parents=True, exist_ok=True)
    return _MACRO_NEWS_ROOT


def _shard_for(year_month: str) -> Path:
    return _MACRO_NEWS_ROOT / f"cctv_{year_month}.csv"


def _baidu_path() -> Path:
    return _MACRO_NEWS_ROOT / "baidu_snapshot.csv"


def _atomic_write_csv(df: pd.DataFrame, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(suffix=".csv", dir=str(dest.parent))
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        df.to_csv(tmp, index=False, encoding="utf-8")
        os.replace(tmp, dest)
    except Exception:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
        raise


def _is_fresh(path: Path) -> bool:
    if not path.exists():
        return False
    age = _dt.datetime.now().timestamp() - path.stat().st_mtime
    return age < _TTL_SECONDS


def _daterange(start: str, end: str):
    s = _dt.date.fromisoformat(start)
    e = _dt.date.fromisoformat(end)
    cur = s
    while cur <= e:
        yield cur
        cur += _dt.timedelta(days=1)


def _normalize_cctv(raw: pd.DataFrame, date: str) -> pd.DataFrame:
    if raw is None or raw.empty:
        return pd.DataFrame(columns=_SCHEMA)
    out = pd.DataFrame(
        {
            "date": [date] * len(raw),
            "source": ["cctv"] * len(raw),
            "title": raw.get("title", pd.Series([""] * len(raw))).fillna("").astype(str),
            "content": raw.get("content", pd.Series([""] * len(raw))).fillna("").astype(str),
            "url": raw.get("url", pd.Series([""] * len(raw))).fillna("").astype(str),
        }
    )
    return out[_SCHEMA]


def _normalize_baidu(raw: pd.DataFrame) -> pd.DataFrame:
    if raw is None or raw.empty:
        return pd.DataFrame(columns=_SCHEMA)
    n = len(raw)
    today = _dt.date.today().isoformat()
    return pd.DataFrame(
        {
            "date": raw.get("date", pd.Series([today] * n)).fillna(today).astype(str),
            "source": ["baidu"] * n,
            "title": raw.get("title", pd.Series([""] * n)).fillna("").astype(str),
            "content": raw.get("content", pd.Series([""] * n)).fillna("").astype(str),
            "url": raw.get("url", pd.Series([""] * n)).fillna("").astype(str),
        }
    )[_SCHEMA]


# --- thin wrappers monkeypatched in tests ---

def _call_cctv(date_yyyymmdd: str) -> pd.DataFrame:  # pragma: no cover - network
    import akshare as ak
    return ak.news_cctv(date=date_yyyymmdd)


def _call_baidu() -> pd.DataFrame:  # pragma: no cover - network
    import akshare as ak
    return ak.news_economic_baidu()


def _record_error(payload: dict) -> None:
    err_path = _MACRO_NEWS_ROOT / ".last_error.json"
    try:
        err_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def refresh_macro_news_pool(start_date: str, end_date: str, *, force: bool = False) -> None:
    """Refresh CCTV (per-day) and Baidu (snapshot) news. Never raises."""
    _ensure_root()
    errors: dict[str, str] = {}

    # CCTV per-day
    try:
        for d in _daterange(start_date, end_date):
            ym = d.strftime("%Y%m")
            shard = _shard_for(ym)
            if not force and _is_fresh(shard):
                continue
            try:
                raw = _call_cctv(d.strftime("%Y%m%d"))
                norm = _normalize_cctv(raw, d.isoformat())
            except Exception as exc:
                errors[f"cctv_{d.isoformat()}"] = repr(exc)
                continue
            if shard.exists():
                try:
                    prior = pd.read_csv(shard)
                except Exception:
                    prior = pd.DataFrame(columns=_SCHEMA)
                merged = pd.concat([prior, norm], ignore_index=True).drop_duplicates(subset=["url", "date"])
            else:
                merged = norm
            _atomic_write_csv(merged, shard)
    except Exception as exc:
        errors["cctv"] = repr(exc)

    # Baidu snapshot
    try:
        baidu_path = _baidu_path()
        if force or not _is_fresh(baidu_path):
            raw = _call_baidu()
            norm = _normalize_baidu(raw)
            if baidu_path.exists():
                try:
                    prior = pd.read_csv(baidu_path)
                except Exception:
                    prior = pd.DataFrame(columns=_SCHEMA)
                merged = pd.concat([prior, norm], ignore_index=True).drop_duplicates(subset=["url"])
            else:
                merged = norm
            _atomic_write_csv(merged, baidu_path)
    except Exception as exc:
        errors["baidu"] = repr(exc)

    if errors:
        _record_error(errors)
        LOGGER.warning("macro_news_pool refresh had errors: %s", errors)


def load_macro_news(start_date: str, end_date: str) -> pd.DataFrame:
    _ensure_root()
    frames: list[pd.DataFrame] = []
    for path in sorted(_MACRO_NEWS_ROOT.glob("cctv_*.csv")):
        try:
            frames.append(pd.read_csv(path))
        except Exception:
            continue
    baidu_path = _baidu_path()
    if baidu_path.exists():
        try:
            frames.append(pd.read_csv(baidu_path))
        except Exception:
            pass
    if not frames:
        return pd.DataFrame(columns=_SCHEMA)
    df = pd.concat(frames, ignore_index=True)
    df["date"] = df["date"].astype(str)
    mask = (df["date"] >= start_date) & (df["date"] <= end_date)
    return df.loc[mask, _SCHEMA].reset_index(drop=True)
