"""Shared OHLCV-summary event generator used by yahoo/tencent/akshare scrapers."""

from __future__ import annotations

from typing import Any, Dict, List, Optional


DAILY_CONTEXT_PUBLISHER = "程序生成行情文本摘要"


def _safe_float(value: Any) -> Optional[float]:
    try:
        if value is None or value == "":
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _format_number(value: Any) -> str:
    f = _safe_float(value)
    if f is None:
        return "—"
    if abs(f) >= 1000:
        return f"{f:,.0f}"
    return f"{f:g}"


def _daily_return_pct(row: Dict[str, Any]) -> Optional[float]:
    o = _safe_float(row.get("open"))
    c = _safe_float(row.get("close"))
    if o in {None, 0} or c is None:
        return None
    return (c - o) / o * 100


def generate_ohlcv_summary_events(
    price_rows: List[Dict[str, Any]],
    company_name: str,
    symbol: str,
    missing_dates: List[str],
) -> List[Dict[str, Any]]:
    """Generate one synthetic 'event' row per missing_date using OHLCV from price_rows.

    The output schema matches what `scraper.build_daily_market_context_events` historically
    produced so that downstream `combine_rows` is byte-compatible.
    """
    price_by_date = {row["date"]: row for row in price_rows}
    events: List[Dict[str, Any]] = []

    for date in missing_dates:
        row = price_by_date.get(date)
        if not row:
            continue
        return_pct = _daily_return_pct(row)
        if return_pct is None:
            move_text = "当日涨跌幅无法由开盘价和收盘价计算"
        else:
            direction = "上涨" if return_pct > 0 else "下跌" if return_pct < 0 else "平收"
            move_text = f"按开盘价计算当日{direction}{abs(return_pct):.2f}%"

        title_name = company_name or symbol or row.get("symbol") or "A股标的"
        title = f"{title_name} {date} 日行情文本摘要"
        summary_parts = [
            f"{date}，{title_name}A股交易日行情记录",
            f"开盘价{_format_number(row.get('open'))}",
            f"最高价{_format_number(row.get('high'))}",
            f"最低价{_format_number(row.get('low'))}",
            f"收盘价{_format_number(row.get('close'))}",
            f"成交量{_format_number(row.get('volume'))}",
            move_text,
            "该条为程序根据当日OHLCV行情生成的文本补充，用于保证每日行情数据均有对应文本字段；不代表外部新闻报道。",
        ]
        events.append(
            {
                "date": date,
                "title": title,
                "summary": "；".join(part for part in summary_parts if part),
                "publisher": DAILY_CONTEXT_PUBLISHER,
                "link": "",
                "published_utc": date,
                "source_type": "generated_ohlcv_summary",
            }
        )

    return events
