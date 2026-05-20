"""End-to-end tests for SHAP-based DQN interpretability."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
import torch

from src.evaluation.interpretability import (
    ShapResult,
    attach_dates,
    build_state_matrix,
    compute_shap_attributions,
    global_feature_importance,
    infer_state_dim_from_checkpoint,
    load_qnetwork,
    per_trade_attribution,
    render_waterfall,
)
from src.rl.dqn_agent import QNetwork


FEATURES = ["price", "MA50", "MA200", "RSI", "MACD", "position", "cash", "sentiment_score"]


@pytest.fixture
def trained_dqn(tmp_path):
    """Build a deterministic tiny QNetwork and save it as a checkpoint."""

    torch.manual_seed(0)
    model = QNetwork(state_dim=len(FEATURES), action_dim=3, hidden_layer_sizes=(16, 16))
    # Drive Buy more strongly when sentiment is positive; Sell when negative.
    with torch.no_grad():
        for layer in model.net:
            if hasattr(layer, "weight"):
                torch.nn.init.uniform_(layer.weight, -0.1, 0.1)
            if hasattr(layer, "bias"):
                layer.bias.zero_()
    path = tmp_path / "tiny_dqn_model.pt"
    torch.save(model.state_dict(), path)
    return path


@pytest.fixture
def synthetic_dataset():
    """A synthetic 60-day feature frame and trading log."""

    dates = pd.bdate_range("2024-01-01", periods=60)
    rng = np.random.default_rng(42)
    features = pd.DataFrame(
        {
            "date": dates,
            "price": rng.uniform(20, 30, size=60),
            "MA50": rng.uniform(20, 30, size=60),
            "MA200": rng.uniform(20, 30, size=60),
            "RSI": rng.uniform(20, 80, size=60),
            "MACD": rng.uniform(-0.5, 0.5, size=60),
            "sentiment_score": rng.uniform(-1, 1, size=60),
        }
    )
    trading_log = pd.DataFrame(
        {
            "date": dates,
            "action": rng.choice(["Hold", "Buy", "Sell"], size=60, p=[0.7, 0.15, 0.15]),
            "position": rng.choice([0.0, 1000.0], size=60),
            "cash": rng.uniform(50_000, 1_000_000, size=60),
            "price": features["price"],
        }
    )
    return features, trading_log


def test_infer_state_dim_from_checkpoint(trained_dqn):
    assert infer_state_dim_from_checkpoint(trained_dqn) == len(FEATURES)


def test_load_qnetwork_roundtrip(trained_dqn):
    model = load_qnetwork(trained_dqn, state_dim=len(FEATURES), hidden_layer_sizes=(16, 16))
    out = model(torch.zeros(1, len(FEATURES)))
    assert out.shape == (1, 3)


def test_build_state_matrix_overlay(synthetic_dataset):
    features, log = synthetic_dataset
    matrix, actions, dates = build_state_matrix(features, log, state_columns=FEATURES)
    assert matrix.shape == (60, len(FEATURES))
    assert actions.shape == (60,)
    assert len(dates) == 60
    # Position and cash must come from the trading log overlay, not the feature frame.
    pos_idx = FEATURES.index("position")
    cash_idx = FEATURES.index("cash")
    np.testing.assert_allclose(matrix[:, pos_idx], log["position"].to_numpy(), atol=1e-5)
    np.testing.assert_allclose(matrix[:, cash_idx], log["cash"].to_numpy(), atol=1e-5)


def test_compute_shap_attributions_shape(trained_dqn, synthetic_dataset):
    features, log = synthetic_dataset
    model = load_qnetwork(trained_dqn, state_dim=len(FEATURES), hidden_layer_sizes=(16, 16))
    matrix, _, dates = build_state_matrix(features, log, state_columns=FEATURES)

    result = compute_shap_attributions(model, matrix, feature_names=FEATURES, background_size=20, seed=0)
    result = attach_dates(result, dates)

    assert result.shap_values.shape == (60, len(FEATURES), 3)
    assert result.q_values.shape == (60, 3)
    assert result.base_values.shape == (3,)
    assert result.explainer in {"deep", "gradient"}
    # Argmax(Q) must match chosen_actions cache.
    np.testing.assert_array_equal(result.chosen_actions, np.argmax(result.q_values, axis=1))


def test_shap_efficiency_property(trained_dqn, synthetic_dataset):
    """SHAP guarantees: sum(shap_values) + base_value ≈ model output."""

    features, log = synthetic_dataset
    model = load_qnetwork(trained_dqn, state_dim=len(FEATURES), hidden_layer_sizes=(16, 16))
    matrix, _, dates = build_state_matrix(features, log, state_columns=FEATURES)
    result = compute_shap_attributions(model, matrix, feature_names=FEATURES, background_size=20)
    result = attach_dates(result, dates)

    # For each sample and each action, base + sum(shap) ≈ Q(s,a)
    reconstructed = result.base_values[None, :] + result.shap_values.sum(axis=1)
    np.testing.assert_allclose(reconstructed, result.q_values, atol=5e-4)


def test_per_trade_attribution_table(trained_dqn, synthetic_dataset):
    features, log = synthetic_dataset
    model = load_qnetwork(trained_dqn, state_dim=len(FEATURES), hidden_layer_sizes=(16, 16))
    matrix, _, dates = build_state_matrix(features, log, state_columns=FEATURES)
    result = attach_dates(
        compute_shap_attributions(model, matrix, feature_names=FEATURES, background_size=20),
        dates,
    )

    table = per_trade_attribution(result, dates[5])
    assert set(table.columns) >= {"feature", "feature_value", "shap_Hold", "shap_Buy", "shap_Sell"}
    assert table.attrs["chosen_action"] in {"Hold", "Buy", "Sell"}
    assert set(table.attrs["q_values"].keys()) == {"Hold", "Buy", "Sell"}


def test_global_feature_importance_ranking(trained_dqn, synthetic_dataset):
    features, log = synthetic_dataset
    model = load_qnetwork(trained_dqn, state_dim=len(FEATURES), hidden_layer_sizes=(16, 16))
    matrix, _, dates = build_state_matrix(features, log, state_columns=FEATURES)
    result = attach_dates(
        compute_shap_attributions(model, matrix, feature_names=FEATURES, background_size=20),
        dates,
    )

    ranking = global_feature_importance(result)
    assert list(ranking.columns)[:2] == ["feature", "mean_abs_shap_overall"]
    assert len(ranking) == len(FEATURES)
    # Sorted descending.
    assert ranking["mean_abs_shap_overall"].is_monotonic_decreasing


def test_render_waterfall_returns_figure(trained_dqn, synthetic_dataset):
    import matplotlib

    matplotlib.use("Agg")  # headless

    features, log = synthetic_dataset
    model = load_qnetwork(trained_dqn, state_dim=len(FEATURES), hidden_layer_sizes=(16, 16))
    matrix, _, dates = build_state_matrix(features, log, state_columns=FEATURES)
    result = attach_dates(
        compute_shap_attributions(model, matrix, feature_names=FEATURES, background_size=20),
        dates,
    )

    fig = render_waterfall(result, dates[10])
    assert fig is not None
    assert len(fig.axes) == 1
    assert fig.axes[0].get_xlabel().startswith("SHAP")
