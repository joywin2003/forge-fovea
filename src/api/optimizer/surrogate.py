r"""Regression surface over the kNN parameter space: recall and latency from knobs.

Two regressors are fitted from measured points, one per objective, and both report an
uncertainty band rather than a bare point estimate. The optimizer needs the band: a
configuration predicted at 0.97 +/- 0.05 recall is a worse bet than one predicted at
0.95 +/- 0.005, and an optimizer that only sees means reliably picks the point where
the model is most wrong.

Two model families, because the right one depends on how much data has accumulated:

**Gaussian process** (default under ~60 points). A Matern 5/2 kernel plus a white-noise
term. It interpolates a smooth surface from a dozen points and returns a real posterior
standard deviation, which is what makes the design-then-verify loop work. Its noise term
is estimated from the data, so repeat timings on a loaded workstation widen the band
instead of being mistaken for signal.

**Monotonic gradient boosting** (once enough points exist, or on request). Every knob is
constrained to be non-decreasing in both recall and latency -- which is a fact about how
ANN search works, not a guess -- so extrapolation past the measured region stays sane
where a GP drifts back toward its prior mean. Bounds come from quantile regression.

Latency is modelled as ``log1p(took_ms)``: it keeps predictions positive and makes the
noise roughly multiplicative, which matches how search latency actually varies.
"""

import warnings

import numpy as np
from sklearn.base import clone
from sklearn.exceptions import ConvergenceWarning
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.gaussian_process import GaussianProcessRegressor
from sklearn.gaussian_process.kernels import ConstantKernel, Matern, WhiteKernel
from sklearn.metrics import mean_absolute_error, r2_score
from sklearn.preprocessing import StandardScaler

from .engine import TuneError
from .space import encode

# 1.2816 = the 90% one-sided normal quantile. Constraints use a 10th-percentile recall
# and a 90th-percentile latency, so a recommendation is "probably at least this good"
# rather than "good on average".
Z_90 = 1.2816
GP_MAX_POINTS = 60
MIN_POINTS = 4


class _GaussianSurface:
    """Gaussian-process fit with a posterior standard deviation per prediction."""

    name = "gaussian_process"

    def __init__(self, dims, seed):
        kernel = ConstantKernel(1.0, (1e-3, 1e3)) * Matern(
            length_scale=np.ones(dims), length_scale_bounds=(1e-2, 1e4), nu=2.5
        ) + WhiteKernel(1e-3, (1e-10, 1e1))
        self.model = GaussianProcessRegressor(
            kernel=kernel, normalize_y=True, n_restarts_optimizer=2, random_state=seed
        )

    def fit(self, X, y):
        # Hyperparameters landing on a bound is the expected outcome here, not a problem
        # to report: a length scale at the ceiling means that knob barely moves this
        # objective, and a noise level at the floor means the replicates agreed. Neither
        # is actionable by the caller, and a dozen warnings per fit would bury the
        # progress log that is.
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", ConvergenceWarning)
            self.model.fit(X, y)
        return self

    def predict(self, X):
        mean, std = self.model.predict(X, return_std=True)
        return mean, std

    def clone(self):
        copy = _GaussianSurface.__new__(_GaussianSurface)
        copy.model = clone(self.model)
        return copy


class _BoostedSurface:
    """Monotonic gradient boosting; bounds from 10th/90th-percentile quantile fits."""

    name = "monotonic_gbt"

    def __init__(self, dims, seed):
        self.dims = dims
        self.seed = seed
        self.mean_model = self._estimator("squared_error", None)
        self.low_model = self._estimator("quantile", 0.10)
        self.high_model = self._estimator("quantile", 0.90)

    def _estimator(self, loss, quantile):
        return HistGradientBoostingRegressor(
            loss=loss,
            quantile=quantile,
            monotonic_cst=[1] * self.dims,
            max_iter=300,
            learning_rate=0.08,
            min_samples_leaf=5,
            l2_regularization=1.0,
            early_stopping=False,
            random_state=self.seed,
        )

    def fit(self, X, y):
        for model in (self.mean_model, self.low_model, self.high_model):
            model.fit(X, y)
        return self

    def predict(self, X):
        mean = self.mean_model.predict(X)
        low = self.low_model.predict(X)
        high = self.high_model.predict(X)
        # One symmetric spread keeps the interface identical to the GP's std. Halving
        # the interquantile range is the normal-equivalent sigma to within ~30%.
        return mean, np.maximum((high - low) / 2.0, 1e-9)

    def clone(self):
        return _BoostedSurface(self.dims, self.seed)


def _resolve(kind, n_points, dims, seed=0):
    if kind not in ("auto", "gp", "gbt"):
        raise TuneError("[model] must be one of auto, gp, gbt")
    if kind == "auto":
        kind = "gp" if n_points <= GP_MAX_POINTS else "gbt"
    return _GaussianSurface(dims, seed) if kind == "gp" else _BoostedSurface(dims, seed)


def _cross_validated(surface, X, y, seed=0, inverse=None):
    """Held-out error, so the caller can see whether the surface is worth trusting.

    Hand-rolled K-fold rather than ``cross_val_predict``: the surfaces are not
    scikit-learn estimators, and wrapping them in one to satisfy the CV protocol buys
    nothing over twelve lines of index arithmetic.
    """
    if len(y) < MIN_POINTS:
        return {"folds": 0, "note": f"needs at least {MIN_POINTS} measured points"}
    folds = min(5, len(y))
    order = np.random.default_rng(seed).permutation(len(y))
    predicted = np.empty_like(y, dtype=float)
    for fold in range(folds):
        held_out = order[fold::folds]
        train = np.setdiff1d(order, held_out)
        predicted[held_out] = surface.clone().fit(X[train], y[train]).predict(X[held_out])[0]
    actual, estimate = (inverse(y), inverse(predicted)) if inverse else (y, predicted)
    return {
        "folds": folds,
        "mae": round(float(mean_absolute_error(actual, estimate)), 4),
        "r2": round(float(r2_score(actual, estimate)), 4),
    }


class Surrogate:
    """Fitted recall and latency surfaces over one index's active knobs."""

    def __init__(self, knobs, kind="auto", seed=42):
        self.knobs = knobs
        self.kind = kind
        self.seed = seed
        self.rows = []
        self.diagnostics = {}

    def fit(self, rows):
        if len(rows) < 3:
            raise TuneError("at least 3 measured configurations are needed to fit a model")
        self.rows = list(rows)
        X = np.array([encode(row["config"], self.knobs) for row in rows], dtype=float)
        recall = np.array([row["recall_mean"] for row in rows], dtype=float)
        latency = np.log1p(np.array([row["took_mean_ms"] for row in rows], dtype=float))

        self.scaler = StandardScaler().fit(X)
        scaled = self.scaler.transform(X)
        self.recall_surface = _resolve(self.kind, len(rows), X.shape[1], self.seed).fit(scaled, recall)
        self.latency_surface = _resolve(self.kind, len(rows), X.shape[1], self.seed).fit(scaled, latency)
        self.resolved_kind = self.recall_surface.name

        self.diagnostics = {
            "model": self.resolved_kind,
            "training_points": len(rows),
            "features": [knob.name for knob in self.knobs],
            "recall": _cross_validated(self.recall_surface, scaled, recall),
            # Reported in milliseconds, not log-milliseconds, so the MAE is readable.
            "latency_ms": _cross_validated(self.latency_surface, scaled, latency, inverse=np.expm1),
            "recall_range_measured": [round(float(recall.min()), 4), round(float(recall.max()), 4)],
            "latency_range_measured_ms": [
                round(float(np.expm1(latency).min()), 3),
                round(float(np.expm1(latency).max()), 3),
            ],
        }
        return self

    def predict(self, configs):
        """Predicted recall and latency with one-sided 90% bounds, per configuration."""
        X = self.scaler.transform(np.array([encode(config, self.knobs) for config in configs], dtype=float))
        recall, recall_sigma = self.recall_surface.predict(X)
        log_latency, latency_sigma = self.latency_surface.predict(X)
        return {
            "recall": np.clip(recall, 0.0, 1.0),
            # Conservative: the optimizer must clear the target on the low end of the band.
            "recall_low": np.clip(recall - Z_90 * recall_sigma, 0.0, 1.0),
            "recall_sigma": recall_sigma,
            "latency_ms": np.maximum(np.expm1(log_latency), 0.0),
            "latency_high_ms": np.maximum(np.expm1(log_latency + Z_90 * latency_sigma), 0.0),
            "latency_sigma_ms": np.maximum(np.expm1(log_latency + latency_sigma) - np.expm1(log_latency), 0.0),
        }

    def predict_one(self, config):
        prediction = self.predict([config])
        return {key: round(float(value[0]), 5) for key, value in prediction.items()}

    def trust(self):
        """A short, honest verdict on the fit, for the response body."""
        recall = self.diagnostics.get("recall", {})
        mae = recall.get("mae")
        if mae is None:
            return "unvalidated: too few points for cross-validation"
        if mae <= 0.02:
            return f"recall predictions held out to {mae:.3f} MAE: usable for ranking configurations"
        if mae <= 0.05:
            return f"recall predictions held out to {mae:.3f} MAE: directional only, trust the measured points"
        return f"recall predictions held out to {mae:.3f} MAE: the surface is unreliable, raise design_points"
