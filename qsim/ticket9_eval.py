"""Paired three-outcome comparisons on ESU24 spawn rows."""

import numpy as np
import polars as pl
from sklearn.ensemble import HistGradientBoostingClassifier

from qsim.models import LR


OFI = [f"ofi_{level:02d}_{seconds}s" for level in range(10) for seconds in (1, 5)]


def outcomes(fill, toxic):
    """Return -1 for censored fills, else no fill (0), benign (1), toxic (2)."""
    return np.where(fill == 0, 0, np.where(np.isfinite(toxic), 1 + toxic, -1)).astype(np.int8)


def mirror(frame):
    """Reflect prices and exchange book sides, preserving feature order."""
    expressions = []
    for name in frame.columns:
        if 'bid' in name or 'ask' in name:
            source = name.replace('bid', 'ask') if 'bid' in name else name.replace('ask', 'bid')
            value = pl.col(source)
            if '_px_offset_' in name:
                value = -value
        elif name in ('microprice_from_mid_tq', 'imbalance_10') or name.startswith(('midprice_delta_', 'ofi_')):
            value = -pl.col(name)
        elif name in ('spread_tq', 'volatility_5s'):
            value = pl.col(name)
        else:
            raise ValueError(f'No mirror for {name}')
        expressions.append(value.alias(name))
    return frame.select(expressions)


def spawn_ofi(day, levels=10):
    """CKS size contributions on one time-ordered day and side, before stride."""
    ts = day['timestamp_ns'].to_numpy()
    starts = {s: np.searchsorted(ts[1:], ts - s * 10**9, side='right') for s in (1, 5)}
    features = {}
    for level in range(levels):
        flow = np.zeros(len(ts) - 1)
        for side, sign in [('bid', 1), ('ask', -1)]:
            price = day[f'{side}_px_{level:02d}'].to_numpy()
            size = day[f'{side}_sz_{level:02d}'].to_numpy()
            change = sign * np.diff(price)
            flow += sign * (np.where(change >= 0, size[1:], 0) - np.where(change <= 0, size[:-1], 0))
            flow[~np.isfinite(change)] = np.nan
        missing = np.r_[0, np.cumsum(~np.isfinite(flow))]
        total = np.r_[0, np.cumsum(np.nan_to_num(flow))]
        for seconds, lo in starts.items():
            values = total - total[lo]
            values[(missing != missing[lo]) | (lo == np.arange(len(ts)))] = np.nan
            features[f'ofi_{level:02d}_{seconds}s'] = values
    return pl.DataFrame(features)


def fit(form, X, y):
    if form == 'joint':
        model = LR()
        known = y >= 0
        model.fit(X if known.all() else X[known], y[known])
        np.testing.assert_array_equal(model.model.classes_, [0, 1, 2])
        return model.predict_class_proba

    def classifier():
        return HistGradientBoostingClassifier(random_state=42) if form == 'gbt' else LR()

    fill, toxicity = classifier(), classifier()
    fill.fit(X, y != 0)
    filled = y > 0
    toxicity.fit(X[filled], y[filled] == 2)

    def predict(features):
        f, t = fill.predict_proba(features), toxicity.predict_proba(features)
        if form == 'gbt':
            f, t = f[:, 1], t[:, 1]
        return np.column_stack((1 - f, f * (1 - t), f * t))

    return predict


def score_sums(y, probabilities, adverse):
    """Additive validation statistics. Call only on known outcomes."""
    filled = y > 0
    toxic = probabilities[:, 2]
    error = probabilities - np.eye(3)[y]
    return dict(n=len(y), filled=int(filled.sum()), brier=np.square(error).sum(),
                fill_brier=np.square(error[:, 0]).sum(), toxic_fill_brier=np.square(error[:, 2]).sum(),
                markout=(toxic[filled] * adverse[filled]).sum())
