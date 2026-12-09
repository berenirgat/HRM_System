"""Training, evaluation and explanation of the attrition model (3.2.3), built on scikit-learn.

Evaluation is out-of-time: the model is trained on older snapshots and tested on the two most recent ones, the
way it will be used (predicting a future it has not seen). Three algorithms are compared on the same split:
logistic regression, random forest and gradient boosting. Logistic regression is the deployed model: in our
evaluation it is the most stable across datasets and close to the best in accuracy, and it is directly
explainable, so every score comes with the factors behind it. HR needs that to review a prediction instead
of trusting a number (human oversight).
"""

from __future__ import annotations

import pickle
from dataclasses import dataclass
from typing import Any

import numpy as np
import sklearn
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from services.analytics.domain.attrition_features import CATEGORICAL_FEATURES, NUMERIC_FEATURES
from services.analytics.domain.errors import DomainError


COLUMNS = list(NUMERIC_FEATURES) + list(CATEGORICAL_FEATURES)
DEPLOYED_ALGORITHM = "logistic_regression"
MIN_POSITIVES = 10
SELECTION_RATIONALE = (
    "Logistic regression is deployed. Across six simulated companies it matched random forest on average "
    "out-of-time ROC AUC (0.76 vs 0.76) with far less spread (0.73-0.78 vs 0.59-0.86), and its weights explain "
    "every individual score, which human review of a prediction requires. The benchmark above is this dataset's run."
)
TEST_SNAPSHOTS = 2


def _candidates() -> dict[str, Any]:
    return {
        "logistic_regression": LogisticRegression(C=0.1, max_iter=2000),  # strong L2: few exits, avoid fitting noise
        "random_forest": RandomForestClassifier(n_estimators=300, min_samples_leaf=5, random_state=0),
        "gradient_boosting": HistGradientBoostingClassifier(max_depth=3, learning_rate=0.05, max_iter=150, random_state=0),
    }


def make_pipeline(classifier: Any) -> Pipeline:
    numeric = list(range(len(NUMERIC_FEATURES)))
    categorical = list(range(len(NUMERIC_FEATURES), len(COLUMNS)))
    pre = ColumnTransformer([
        ("num", StandardScaler(), numeric),
        ("cat", OneHotEncoder(handle_unknown="ignore", sparse_output=False), categorical),
    ])
    return Pipeline([("pre", pre), ("clf", classifier)])


def to_matrix(rows: list[dict[str, Any]]) -> np.ndarray:
    return np.array([[row[c] for c in COLUMNS] for row in rows], dtype=object)


def _metrics(y: np.ndarray, p: np.ndarray) -> dict[str, float | None]:
    if len(set(y.tolist())) < 2:
        return {"roc_auc": None, "average_precision": None, "brier": None, "recall_top_20pct": None, "lift_top_20pct": None}
    top = np.argsort(-p)[: max(1, int(round(len(p) * 0.2)))]
    recall_top = y[top].sum() / y.sum()
    return {
        "roc_auc": round(float(roc_auc_score(y, p)), 3),
        "average_precision": round(float(average_precision_score(y, p)), 3),
        "brier": round(float(brier_score_loss(y, p)), 4),
        "recall_top_20pct": round(float(recall_top), 3),  # share of real leavers in the riskiest fifth
        "lift_top_20pct": round(float(recall_top / 0.2), 2),
    }


@dataclass
class TrainingResult:
    pipeline: Pipeline
    metrics: dict[str, Any]
    coefficients: list[dict[str, Any]]
    base_rate: float
    rows: int
    positives: int


def train(rows: list[dict[str, Any]]) -> TrainingResult:
    y_all = np.array([r["label"] for r in rows])
    snapshots = sorted({r["snapshot"] for r in rows})
    if len(snapshots) < TEST_SNAPSHOTS + 2 or y_all.sum() < MIN_POSITIVES:
        raise DomainError(
            f"Not enough history to train: {len(snapshots)} snapshots and {int(y_all.sum())} voluntary exits "
            f"(need {TEST_SNAPSHOTS + 2} and {MIN_POSITIVES}).",
            status_code=422,
        )
    X_all = to_matrix(rows)
    is_test = np.isin(np.array([r["snapshot"] for r in rows]), snapshots[-TEST_SNAPSHOTS:])
    benchmark = {}
    for name, classifier in _candidates().items():
        model = make_pipeline(classifier).fit(X_all[~is_test], y_all[~is_test])
        benchmark[name] = _metrics(y_all[is_test], model.predict_proba(X_all[is_test])[:, 1])

    deployed = make_pipeline(_candidates()[DEPLOYED_ALGORITHM]).fit(X_all, y_all)
    metrics = {
        "deployed_algorithm": DEPLOYED_ALGORITHM,
        "evaluation": {
            "method": "out-of-time: trained on older snapshots, tested on the most recent ones",
            "train_snapshots": snapshots[:-TEST_SNAPSHOTS],
            "test_snapshots": snapshots[-TEST_SNAPSHOTS:],
            "test_rows": int(is_test.sum()),
            "test_positives": int(y_all[is_test].sum()),
            "test_base_rate": round(float(y_all[is_test].mean()), 4),
        },
        "benchmark": benchmark,
        "selection_rationale": SELECTION_RATIONALE,
        "sklearn_version": sklearn.__version__,
    }
    return TrainingResult(
        pipeline=deployed,
        metrics=metrics,
        coefficients=coefficients(deployed),
        base_rate=float(y_all.mean()),
        rows=len(rows),
        positives=int(y_all.sum()),
    )


# --------------------------------------------------------------------------- explanation
def _column_origins(pipeline: Pipeline) -> list[tuple[str, str | None]]:
    """For every transformed column: (original feature, category or None)."""
    origins: list[tuple[str, str | None]] = [(name, None) for name in NUMERIC_FEATURES]
    encoder = pipeline.named_steps["pre"].named_transformers_["cat"]
    for feature, categories in zip(CATEGORICAL_FEATURES, encoder.categories_):
        origins.extend((feature, str(c)) for c in categories)
    return origins


def coefficients(pipeline: Pipeline) -> list[dict[str, Any]]:
    coef = pipeline.named_steps["clf"].coef_[0]
    return [
        {"feature": feature, "category": category, "weight": round(float(w), 4)}
        for (feature, category), w in zip(_column_origins(pipeline), coef)
    ]


def contributions(pipeline: Pipeline, rows: list[dict[str, Any]]) -> list[dict[str, float]]:
    """Per row and per original feature: its push on the log-odds relative to an average employee.

    Numeric features are standardised, so weight x value is already relative to the mean. For a category the
    effect is its weight minus the average weight of that feature's categories.
    """
    transformed = pipeline.named_steps["pre"].transform(to_matrix(rows))
    coef = pipeline.named_steps["clf"].coef_[0]
    origins = _column_origins(pipeline)
    category_mean: dict[str, float] = {}
    for feature in CATEGORICAL_FEATURES:
        weights = [w for (f, c), w in zip(origins, coef) if f == feature]
        category_mean[feature] = float(np.mean(weights)) if weights else 0.0
    result = []
    for x in transformed:
        effect: dict[str, float] = {}
        for (feature, category), value, w in zip(origins, x, coef):
            if category is None:
                effect[feature] = effect.get(feature, 0.0) + float(value * w)
            elif value:
                effect[feature] = effect.get(feature, 0.0) + float(w) - category_mean[feature]
        result.append(effect)
    return result


def dumps(pipeline: Pipeline) -> bytes:
    return pickle.dumps(pipeline)


def loads(blob: bytes) -> Pipeline:
    """Only ever loads a model this service trained and stored in its own database."""
    return pickle.loads(blob)  # noqa: S301
