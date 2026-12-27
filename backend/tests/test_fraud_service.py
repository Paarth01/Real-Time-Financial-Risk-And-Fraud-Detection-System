"""Regression tests for the fraud engine's anomaly score.

Run from the repo root:  pip install pytest && python -m pytest backend/tests
"""

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from schemas.transaction import TransactionCreate  # noqa: E402
from services.fraud_service import FraudDetectionService  # noqa: E402


@pytest.fixture(scope="module")
def engine():
    return FraudDetectionService()


@pytest.mark.parametrize("amount", [7, 10, 15, 50, 100, 150, 200, 300])
def test_ordinary_amounts_are_not_flagged(engine, amount):
    # The old scaling turned every score_samples value into a score above 0.8, so
    # every transaction was flagged. $7-$15 also covers the sparse band left by
    # clipping the training data at $5, which the model alone would flag.
    is_fraud, _ = engine.evaluate_transaction(amount, [])
    assert not is_fraud


@pytest.mark.parametrize("amount", [100, 150, 200])
def test_typical_amounts_score_near_one_half(engine, amount):
    _, score = engine.evaluate_transaction(amount, [])
    assert 0.4 < score < 0.55


def test_flag_rate_on_typical_amounts(engine):
    # contamination=0.05 covers both tails of the training data and only the high
    # tail can be flagged, so about 3% of amounts drawn like it are. The old code
    # flagged 100%; a model that never flags would give 0%.
    amounts = np.clip(np.random.default_rng(7).normal(150, 100, 2000), 5, 2000)
    flagged = sum(engine.evaluate_transaction(float(a), [])[0] for a in amounts)
    assert 0.02 < flagged / len(amounts) < 0.10


@pytest.mark.parametrize("amount", [400, 1500, 5000, 9999])
def test_unusual_amounts_below_the_rule_limit_are_flagged_by_the_model(engine, amount):
    is_fraud, _ = engine.evaluate_transaction(amount, [])
    assert is_fraud


def test_ml_flag_uses_the_models_own_threshold_above_the_median(engine):
    # 337/338/340 sit either side of the model's cutoff (a score of about 0.58),
    # so a hard-coded cutoff such as 0.6 fails here.
    for amount in [5, 7, 10, 20, 100, 300, 337, 338, 340, 345, 400, 1000, 9999]:
        is_fraud, _ = engine.evaluate_transaction(amount, [])
        outlier = engine.model.predict(np.array([[amount]]))[0] == -1
        assert is_fraud == (outlier and amount > engine.median_amount), amount


def test_score_is_in_unit_range_and_higher_for_unusual_amounts(engine):
    _, typical = engine.evaluate_transaction(150, [])
    _, unusual = engine.evaluate_transaction(5000, [])
    assert 0.0 < typical < unusual <= 1.0


@pytest.mark.parametrize("amount", [10001, 1e39])
def test_amount_rule_overrides_before_the_model(engine, amount):
    # 1e39 is beyond float32, which the model can't score on scikit-learn 1.3.2.
    assert engine.evaluate_transaction(amount, []) == (True, 1.0)


def test_velocity_rule_still_flags(engine):
    now = datetime.now(timezone.utc)
    recent = [SimpleNamespace(timestamp=now - timedelta(seconds=s)) for s in (5, 10, 20)]
    is_fraud, score = engine.evaluate_transaction(150, recent)
    assert is_fraud
    assert score >= 0.95


@pytest.mark.parametrize("amount", [float("inf"), float("nan")])
def test_request_schema_rejects_non_finite_amounts(amount):
    with pytest.raises(ValidationError):
        TransactionCreate(amount=amount, transaction_type="debit")
