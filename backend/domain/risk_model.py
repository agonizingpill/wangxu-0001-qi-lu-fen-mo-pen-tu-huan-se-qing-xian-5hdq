"""Fit an interpretable color-transition model from calibration coupons."""
from hashlib import sha256
import json

from sklearn.compose import ColumnTransformer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from core.errors import DomainError
from domain.grade_policy import MIN_TRAINING_COUNT

FEATURES = ("previous_color", "target_color", "purge_seconds", "specks", "color_delta", "residue_mg")


def vector(row):
    return [row[key] for key in FEATURES]


def fit(history):
    """Fit the calibration model once so one coupon can be scored at several deltas."""
    labels = [row["contaminated"] for row in history]
    if len(history) < MIN_TRAINING_COUNT or len(set(labels)) < 2:
        raise DomainError(409, "Insufficient labelled calibration coupons")
    transform = ColumnTransformer([
        ("color_pairs", OneHotEncoder(handle_unknown="error"), [0, 1]),
        ("measurements", StandardScaler(), [2, 3, 4, 5]),
    ])
    model = make_pipeline(transform, LogisticRegression(C=1.0, max_iter=250, random_state=19))
    model.fit([vector(row) for row in history], labels)
    digest = sha256(json.dumps(history, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return model, digest


def predict(model, coupon, color_delta):
    row = {**coupon, "color_delta": color_delta}
    return float(model.predict_proba([vector(row)])[0][1])


def check_corpus(history, coupon):
    categories = [{row[key] for row in history} for key in FEATURES[:2]]
    if any(coupon[key] not in values for key, values in zip(FEATURES[:2], categories, strict=True)):
        raise DomainError(409, "Color outside the calibration corpus")


def score_bounds(history, coupon, color_delta_error, reading=None):
    """Score the same coupon at both ends of the colorimeter's uncertainty interval.

    ``reading`` lets a second instrument re-read the original coupon; the remaining
    coupon features stay as first measured.
    """
    check_corpus(history, coupon)
    model, digest = fit(history)
    reading = coupon["color_delta"] if reading is None else reading
    delta_low = max(0.0, reading - color_delta_error)
    delta_high = reading + color_delta_error
    measured = {**coupon, "color_delta": reading}
    return {
        "probability": predict(model, measured, reading),
        "probability_low": predict(model, measured, delta_low),
        "probability_high": predict(model, measured, delta_high),
        "delta_low": delta_low,
        "delta_high": delta_high,
        "training_digest": digest,
    }
