"""SHAP-based interpretability for trained DQN agents.

Answers the question: *"Why did the agent take this action on this date?"*

Given a trained `QNetwork` (saved as a `.pt` state_dict) and a feature frame
(state vectors per trading day), we compute SHAP values that attribute each
input feature's contribution to the Q-value of the chosen action.

Public API
----------
- :func:`load_qnetwork` — reconstruct a QNetwork from a saved state_dict.
- :func:`build_state_matrix` — turn a feature frame + trading log into
  per-date state vectors aligned with each executed action.
- :func:`compute_shap_attributions` — run SHAP on the Q-network and return
  per-(date, action, feature) attribution tensor.
- :func:`global_feature_importance` — aggregate to global mean |SHAP|.
- :func:`per_trade_attribution` — pull the (feature → contribution) row for a
  single trade date.
- :func:`render_waterfall` — matplotlib waterfall figure for one decision.

Implementation notes
--------------------
For our small MLP (state_dim ≤ 12, 2 hidden layers), `shap.DeepExplainer`
is fast and accurate. `shap.GradientExplainer` is used as a fallback when
DeepExplainer rejects the model (e.g. on torch versions where the hook
order changes). Both return *per-output* SHAP values — we keep all three
action heads so the dashboard can show "why Buy vs. Hold vs. Sell" side
by side.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Sequence

import numpy as np
import pandas as pd
import torch

from src.features.technical_indicators import STATE_COLUMNS, WITHOUT_NLP_STATE_COLUMNS
from src.rl.dqn_agent import QNetwork
from src.rl.trading_env import ACTION_NAMES

LOGGER = logging.getLogger(__name__)

DEFAULT_ACTION_NAMES: tuple[str, ...] = (ACTION_NAMES[0], ACTION_NAMES[1], ACTION_NAMES[2])


@dataclass
class ShapResult:
    """Container for SHAP attributions over a batch of decisions."""

    dates: pd.DatetimeIndex
    feature_names: list[str]
    action_names: list[str]
    state_matrix: np.ndarray                # (n_decisions, n_features)
    chosen_actions: np.ndarray              # (n_decisions,) int
    q_values: np.ndarray                    # (n_decisions, n_actions)
    shap_values: np.ndarray                 # (n_decisions, n_features, n_actions)
    base_values: np.ndarray                 # (n_actions,)
    background_size: int
    explainer: str                          # "deep" or "gradient"
    extras: dict = field(default_factory=dict)

    def as_long_frame(self) -> pd.DataFrame:
        """Flatten to a long-format DataFrame for tables and CSV export."""

        records = []
        for i, date in enumerate(self.dates):
            for a_idx, action in enumerate(self.action_names):
                for f_idx, feature in enumerate(self.feature_names):
                    records.append(
                        {
                            "date": date,
                            "action": action,
                            "feature": feature,
                            "feature_value": float(self.state_matrix[i, f_idx]),
                            "shap_value": float(self.shap_values[i, f_idx, a_idx]),
                            "q_value": float(self.q_values[i, a_idx]),
                            "chosen_action": self.action_names[int(self.chosen_actions[i])],
                        }
                    )
        return pd.DataFrame.from_records(records)


def load_qnetwork(
    model_path: Path | str,
    state_dim: int,
    action_dim: int = 3,
    hidden_layer_sizes: Sequence[int] = (64, 64),
    device: str = "cpu",
) -> QNetwork:
    """Reconstruct a `QNetwork` and load the saved weights."""

    model = QNetwork(state_dim=state_dim, action_dim=action_dim, hidden_layer_sizes=tuple(hidden_layer_sizes))
    state_dict = torch.load(Path(model_path), map_location=device)
    model.load_state_dict(state_dict)
    model.to(device)
    model.eval()
    return model


def infer_state_dim_from_checkpoint(model_path: Path | str) -> int:
    """Peek at a saved state_dict to find the input layer's `in_features`."""

    state_dict = torch.load(Path(model_path), map_location="cpu")
    for key, tensor in state_dict.items():
        if key.endswith("net.0.weight"):
            return int(tensor.shape[1])
    raise ValueError(f"Could not infer state_dim from checkpoint: {model_path}")


def build_state_matrix(
    feature_frame: pd.DataFrame,
    trading_log: pd.DataFrame,
    state_columns: Sequence[str],
) -> tuple[np.ndarray, np.ndarray, pd.DatetimeIndex]:
    """Align the feature frame with executed trades and emit one state per trade.

    `feature_frame` should already have RL state columns produced by
    :func:`src.features.technical_indicators.add_trading_features`. We
    overlay the *actual* position and cash from the trading log so the
    state matches what the agent observed at decision time.

    Returns
    -------
    state_matrix : ndarray (n_trades, n_features)
    chosen_actions : ndarray (n_trades,) — Hold=0, Buy=1, Sell=2
    dates : DatetimeIndex
    """

    log = trading_log.copy()
    log["date"] = pd.to_datetime(log["date"])
    features = feature_frame.copy()
    features["date"] = pd.to_datetime(features["date"])

    inverse_action_map = {name: idx for idx, name in ACTION_NAMES.items()}
    log["action_idx"] = log["action"].map(inverse_action_map).fillna(0).astype(int)

    merged = log[["date", "action_idx", "position", "cash"]].merge(
        features[["date", *[c for c in state_columns if c not in {"position", "cash"}]]],
        on="date",
        how="inner",
    )

    if merged.empty:
        raise ValueError(
            "No overlap between trading log dates and feature frame dates. "
            "Check that the feature frame covers the same window as the log."
        )

    matrix = pd.DataFrame()
    for column in state_columns:
        matrix[column] = pd.to_numeric(merged[column], errors="coerce").fillna(0.0)

    return (
        matrix.to_numpy(dtype=np.float32),
        merged["action_idx"].to_numpy(dtype=np.int64),
        pd.DatetimeIndex(merged["date"]),
    )


def compute_shap_attributions(
    model: QNetwork,
    state_matrix: np.ndarray,
    feature_names: Sequence[str],
    background_size: int = 100,
    action_names: Sequence[str] = DEFAULT_ACTION_NAMES,
    seed: int = 0,
) -> ShapResult:
    """Run SHAP on the Q-network and return a packaged result.

    A random subset of `background_size` rows from `state_matrix` is used
    as the background distribution. SHAP values are computed for *all*
    rows in `state_matrix`.
    """

    import shap  # local import; heavy dependency

    if state_matrix.ndim != 2 or state_matrix.shape[1] != len(feature_names):
        raise ValueError(
            f"state_matrix shape {state_matrix.shape} does not match "
            f"{len(feature_names)} feature names."
        )

    rng = np.random.default_rng(seed)
    n_rows = state_matrix.shape[0]
    bg_idx = rng.choice(n_rows, size=min(background_size, n_rows), replace=False)
    background = torch.tensor(state_matrix[bg_idx], dtype=torch.float32)
    queries = torch.tensor(state_matrix, dtype=torch.float32)

    explainer_kind = "deep"
    try:
        explainer = shap.DeepExplainer(model, background)
        raw_shap = explainer.shap_values(queries)
        base_values = np.asarray(explainer.expected_value, dtype=np.float32)
    except Exception as exc:  # pragma: no cover - fallback path
        LOGGER.warning("DeepExplainer failed (%s); falling back to GradientExplainer.", exc)
        explainer_kind = "gradient"
        explainer = shap.GradientExplainer(model, background)
        raw_shap = explainer.shap_values(queries)
        with torch.no_grad():
            base_q = model(background).mean(dim=0).cpu().numpy()
        base_values = np.asarray(base_q, dtype=np.float32)

    shap_arr = _stack_shap_values(raw_shap, n_actions=len(action_names))

    with torch.no_grad():
        q_values = model(queries).cpu().numpy()
    chosen_actions = np.argmax(q_values, axis=1).astype(np.int64)

    return ShapResult(
        dates=pd.DatetimeIndex([]),  # filled in by caller
        feature_names=list(feature_names),
        action_names=list(action_names),
        state_matrix=state_matrix,
        chosen_actions=chosen_actions,
        q_values=q_values,
        shap_values=shap_arr,
        base_values=base_values,
        background_size=int(len(bg_idx)),
        explainer=explainer_kind,
    )


def _stack_shap_values(raw_shap, n_actions: int) -> np.ndarray:
    """Normalise SHAP output across `shap` library versions.

    Older versions returned a list of arrays (one per output); newer
    versions return a single ndarray with the output axis last. We always
    return shape ``(n_samples, n_features, n_actions)``.
    """

    if isinstance(raw_shap, list):
        stacked = np.stack(raw_shap, axis=-1)
    else:
        stacked = np.asarray(raw_shap)
    if stacked.ndim == 2:
        # Single-output edge case — broadcast across actions for compatibility.
        stacked = np.repeat(stacked[..., None], n_actions, axis=-1)
    if stacked.shape[-1] != n_actions:
        # Some versions emit (n_actions, n_samples, n_features) instead.
        if stacked.shape[0] == n_actions:
            stacked = np.transpose(stacked, (1, 2, 0))
    return stacked.astype(np.float32, copy=False)


def attach_dates(result: ShapResult, dates: pd.DatetimeIndex) -> ShapResult:
    """Return a new result with `dates` populated (immutable-friendly)."""

    if len(dates) != result.state_matrix.shape[0]:
        raise ValueError("dates length must match state_matrix rows")
    result.dates = pd.DatetimeIndex(dates)
    return result


def per_trade_attribution(result: ShapResult, date: pd.Timestamp | str) -> pd.DataFrame:
    """Return a per-feature x per-action attribution table for one date."""

    target_date = pd.Timestamp(date)
    if target_date not in result.dates:
        nearest_idx = int(np.argmin(np.abs(result.dates.asi8 - target_date.asm8.astype("int64"))))
    else:
        nearest_idx = int(result.dates.get_loc(target_date))

    feature_values = result.state_matrix[nearest_idx]
    shap_slice = result.shap_values[nearest_idx]  # (n_features, n_actions)
    rows = []
    for f_idx, feature in enumerate(result.feature_names):
        row = {"feature": feature, "feature_value": float(feature_values[f_idx])}
        for a_idx, action in enumerate(result.action_names):
            row[f"shap_{action}"] = float(shap_slice[f_idx, a_idx])
        rows.append(row)
    table = pd.DataFrame(rows)
    chosen = result.action_names[int(result.chosen_actions[nearest_idx])]
    table.attrs["chosen_action"] = chosen
    table.attrs["q_values"] = {a: float(q) for a, q in zip(result.action_names, result.q_values[nearest_idx])}
    table.attrs["base_values"] = {a: float(b) for a, b in zip(result.action_names, result.base_values)}
    table.attrs["date"] = result.dates[nearest_idx]
    return table


def global_feature_importance(result: ShapResult) -> pd.DataFrame:
    """Mean |SHAP| per feature across all decisions and actions."""

    abs_shap = np.abs(result.shap_values)                 # (n, f, a)
    mean_per_feature = abs_shap.mean(axis=(0, 2))         # (f,)
    per_action = abs_shap.mean(axis=0)                    # (f, a)
    rows = []
    for f_idx, feature in enumerate(result.feature_names):
        row = {"feature": feature, "mean_abs_shap_overall": float(mean_per_feature[f_idx])}
        for a_idx, action in enumerate(result.action_names):
            row[f"mean_abs_shap_{action}"] = float(per_action[f_idx, a_idx])
        rows.append(row)
    return pd.DataFrame(rows).sort_values("mean_abs_shap_overall", ascending=False).reset_index(drop=True)


def render_waterfall(
    result: ShapResult,
    date: pd.Timestamp | str,
    action: str | None = None,
    save_to: Path | str | None = None,
):
    """Generate a matplotlib waterfall chart for one decision.

    If `action` is None, the chosen action (argmax Q) is used.
    """

    import matplotlib.pyplot as plt

    table = per_trade_attribution(result, date)
    chosen = action or table.attrs["chosen_action"]
    if chosen not in result.action_names:
        raise ValueError(f"action must be one of {result.action_names}")
    shap_col = f"shap_{chosen}"
    sorted_table = table.assign(_abs=table[shap_col].abs()).sort_values("_abs", ascending=True)

    base = table.attrs["base_values"][chosen]
    cumulative = base
    bars = []
    for _, row in sorted_table.iterrows():
        bars.append((row["feature"], float(row[shap_col]), row["feature_value"]))

    fig, ax = plt.subplots(figsize=(8, max(3, 0.45 * len(bars))))
    positions = np.arange(len(bars))
    colors = ["#3a9b58" if b[1] >= 0 else "#c0395a" for b in bars]
    ax.barh(positions, [b[1] for b in bars], color=colors, alpha=0.85)
    ax.set_yticks(positions)
    ax.set_yticklabels([f"{b[0]} = {b[2]:.4g}" for b in bars])
    ax.axvline(0, color="#333", linewidth=0.6)
    final_q = base + sum(b[1] for b in bars)
    ax.set_title(
        f"Why action = '{chosen}' on {pd.Timestamp(table.attrs['date']).date()}\n"
        f"E[Q]={base:+.3f}  →  Q={final_q:+.3f}",
        fontsize=11,
    )
    ax.set_xlabel("SHAP value (contribution to Q-value)")
    ax.grid(axis="x", linestyle="--", alpha=0.3)
    fig.tight_layout()
    if save_to is not None:
        fig.savefig(Path(save_to), dpi=120, bbox_inches="tight")
    return fig


def default_state_columns(has_nlp: bool) -> list[str]:
    """Convenience: pick the canonical state column set."""

    return list(STATE_COLUMNS if has_nlp else WITHOUT_NLP_STATE_COLUMNS)


def list_available_models(symbol_root: Path | str) -> list[dict]:
    """Scan an `outputs/stocks/<symbol>/models/` directory for saved DQNs."""

    root = Path(symbol_root)
    out = []
    if not root.exists():
        return out
    for path in sorted(root.glob("*_dqn_model.pt")):
        experiment = path.stem.replace("_dqn_model", "")
        try:
            state_dim = infer_state_dim_from_checkpoint(path)
        except Exception:
            state_dim = -1
        out.append({"experiment": experiment, "path": path, "state_dim": state_dim})
    return out
