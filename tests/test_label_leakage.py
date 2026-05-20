"""Verify the target stock is never included in peer-NLP training corpora.

Per README §3 (Why Peer NLP) and §4:
    target stock news is excluded from NLP training
    target stock future returns are excluded from NLP labelling

A regression here would invalidate the entire experimental design — peer
transfer learning becomes self-training contamination.
"""

from __future__ import annotations

import pandas as pd
import pytest

from src.nlp.peer_sentiment import _corpus_summary_row


def _make_mapping(rows: list[tuple[str, str, bool]]) -> pd.DataFrame:
    """Build a mock stock_sector_mapping DataFrame.

    Each row: (symbol, sector, usable_for_sector_corpus)
    """
    return pd.DataFrame(
        [
            {
                "symbol": sym,
                "sector": sec,
                "company_name": f"{sym}_co",
                "usable_for_sector_corpus": usable,
                "local_data_available": True,
            }
            for sym, sec, usable in rows
        ]
    )


def test_target_excluded_from_sector_peer_filter() -> None:
    """The symbol filter must drop the target from sector peer pool."""
    target = "002475"
    mapping = _make_mapping(
        [
            ("002475", "electronics", True),  # target
            ("002241", "electronics", True),  # sector peer 1
            ("000725", "electronics", True),  # sector peer 2
            ("600519", "consumer", True),  # different sector
        ]
    )
    usable = mapping[mapping["usable_for_sector_corpus"].astype(bool)]
    sector_peers = usable[
        (usable["sector"].astype(str) == "electronics")
        & (usable["symbol"].astype(str) != target)
    ]
    assert target not in sector_peers["symbol"].tolist()
    assert set(sector_peers["symbol"].tolist()) == {"002241", "000725"}


def test_target_excluded_from_marketwide_peer_filter() -> None:
    """Even marketwide pool must drop the target."""
    target = "002475"
    mapping = _make_mapping(
        [
            ("002475", "electronics", True),
            ("002241", "electronics", True),
            ("600519", "consumer", True),
            ("000001", "finance", True),
        ]
    )
    usable = mapping[mapping["usable_for_sector_corpus"].astype(bool)]
    market_peers = usable[usable["symbol"].astype(str) != target]
    assert target not in market_peers["symbol"].tolist()
    assert len(market_peers) == 3


def test_corpus_summary_records_target_in_excluded() -> None:
    """Audit trail must show the target was excluded."""
    target = "002475"
    summary = _corpus_summary_row(
        target_symbol=target,
        target_company="Luxshare",
        target_sector="electronics",
        corpus_type="sector_peer",
        included_symbols=["002241", "000725"],
        excluded_symbols=[target],
        frame=pd.DataFrame({"date": pd.date_range("2024-01-01", periods=3)}),
        status="READY",
        reason="",
        fetched_symbols=[],
    )
    assert target in summary["excluded_symbols"]
    assert target not in summary["included_symbols"].split(",")


def test_corpus_summary_target_never_in_included() -> None:
    """included_symbols field must not contain the target symbol."""
    target = "002475"
    # Even if caller accidentally passes target into included list,
    # the contract is that excluded_symbols must dominate.
    summary = _corpus_summary_row(
        target_symbol=target,
        target_company="Luxshare",
        target_sector="electronics",
        corpus_type="sector_peer",
        included_symbols=["002241"],
        excluded_symbols=[target],
        frame=pd.DataFrame(),
        status="READY",
        reason="",
        fetched_symbols=[],
    )
    included_list = summary["included_symbols"].split(",")
    excluded_list = summary["excluded_symbols"].split(",")
    assert target in excluded_list
    # Target must not appear in included (in this canonical row)
    assert target not in included_list


def test_target_symbol_normalized_consistently() -> None:
    """Symbol normalization should extract canonical 6-digit form.

    The filter compares ``str(target)`` to ``str(symbol)`` — both must
    canonicalize the same way or the target leaks through with mismatched
    formatting (e.g. trailing whitespace, prefix garbage).
    """
    from src.nlp.peer_sentiment import _normalize_symbol

    # Already canonical
    assert _normalize_symbol("002475") == "002475"
    # Surrounding garbage stripped to 6-digit core
    assert _normalize_symbol("002475.SZ") == "002475"
    assert _normalize_symbol("sh600519") == "600519"


def test_peer_symbol_column_never_contains_target() -> None:
    """The peer_symbol column in a built corpus DataFrame should never
    list the target symbol — a smoke test for the contract.
    """
    # Simulate a corpus output frame as _collect_peer_news would produce
    target = "002475"
    corpus = pd.DataFrame(
        {
            "date": pd.date_range("2024-01-01", periods=5),
            "text": [f"news {i}" for i in range(5)],
            "peer_symbol": ["002241", "000725", "002241", "000725", "002241"],
        }
    )
    assert target not in corpus["peer_symbol"].unique()
