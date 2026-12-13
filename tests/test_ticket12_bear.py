import json
from datetime import date

import numpy as np
import polars as pl
import pytest
import torch

from qsim.esu24_eval import calibration_slope_intercept
from qsim.session import session_open_utc_ns
from qsim.ticket10_seq import tcn_classifier
from scripts.ticket12_censor import FILL5, S_NS, censor_day
from scripts.ticket12_predict import (FROZEN, KEYS, OFI, PROBS, RAW, feature_block,
                                      predict_block, regimes)
from scripts.ticket12_score import FILL, TOX, climatology, evaluate, gates, join_day


def test_two_segments_and_scheduled_open():
    start = session_open_utc_ns(date(2025, 3, 2))
    seam = session_open_utc_ns(date(2025, 3, 9))
    assert seam - start == (7 * 24 - 1) * 3600 * S_NS
    row = {'labels_flushed_bid': 1, 'labels_flushed_ask': 1}
    frame = pl.DataFrame({'timestamp_ns': [start, start + 5*S_NS, start + 6*S_NS,
                                           seam - 7*S_NS, seam - 6*S_NS, seam - S_NS],
                          'side': ['BID', 'ASK', 'BID', 'ASK', 'BID', 'BID'],
                          'since_touch_change_bid_ns': [None, None, 1, 1, 1, 1],
                          'since_touch_change_ask_ns': [1] * 6, FILL5: [0, 1, 0, 1, 0, 0]})
    kept, window = censor_day(frame, row, start, True, seam)
    assert window == 4
    assert kept['timestamp_ns'].to_list() == [start + 6*S_NS, seam - 7*S_NS]
    second = frame.with_columns(timestamp_ns=seam + pl.int_range(0, 6)*S_NS,
                                since_touch_change_bid_ns=pl.lit(1))
    kept, window = censor_day(second, row, seam, True)
    assert window == 5 and kept.is_empty()


def test_climatology_and_gate_boundaries():
    y = np.array([0, 0, 1, 2])
    assert climatology(y) == .625
    assert climatology(y, np.array([1., 0., 0.])) == 1
    for slope in (.8, 1.25):
        assert gates(.4, .5, slope) == (True, True)
    for slope in (.79999, 1.25001):
        assert gates(.5, .5, slope) == (False, False)


def test_slope():
    y = np.tile([1, 0, 0, 0, 1, 1, 1, 0], 100)
    for slope, p in [(1, .25), (2, 1 / (1 + np.sqrt(3)))]:
        pred = np.tile([p]*4 + [1-p]*4, 100)
        assert calibration_slope_intercept(y, pred) == pytest.approx((slope, 0), abs=.002)


def test_regimes_require_prior_days():
    assert regimes([1.] * 5 + [20., 0.], [1., 2.]) == ['unassigned'] * 5 + ['low', 'high']


def test_feature_only_inference_and_scoring(tmp_path):
    features = json.loads((FROZEN / 'manifest.json').read_text())['features']
    maps = json.loads((FROZEN / 'calibration.json').read_text())
    n = 110
    rng = np.random.default_rng(0)
    data = {c: rng.normal(size=2*n) for c in features if c not in OFI}
    for side in ('bid', 'ask'):
        for i in range(10):
            data[f'{side}_px_{i:02d}'] = rng.normal(size=2*n)
    day = pl.DataFrame(data).with_columns(timestamp_ns=np.tile(np.arange(n), 2),
                                          side=np.repeat(['BID', 'ASK'], n),
                                          trading_day=pl.lit(20250218))
    session, pred = tmp_path / 'day.parquet', tmp_path / 'pred.parquet'
    day.write_parquet(session)
    state = {'mean': torch.zeros(115), 'scale': torch.ones(115)}
    model = tcn_classifier().eval()
    parts = []
    for side in ('BID', 'ASK'):
        keys, x = feature_block(session, side, features)
        parts.append(predict_block(keys, x, model, state, 'unassigned', maps))
    predictions = pl.concat(parts)
    assert predictions.columns == KEYS + ['regime'] + PROBS + RAW
    predictions.reverse().write_parquet(pred)
    labels = day.select(KEYS).with_columns(pl.Series(FILL, [0, 1, 1, 1] * 55),
                                           pl.Series(TOX, [None, 0, 1, None] * 55))
    labels.write_parquet(session)
    joined = join_day(session, pred)
    assert joined[:5] == (20250218, 'unassigned', 220, 100, 30)
    result = evaluate([joined], np.ones(3) / 3)
    assert result['counts'] == [30, 30, 30]
    assert result['pooled']['n'] == result['regimes']['unassigned']['n'] == 90
    assert result['regimes']['low'] is None
    json.dumps(result, allow_nan=False)
    predictions.with_columns(timestamp_ns=pl.col('timestamp_ns') + 1).write_parquet(pred)
    with pytest.raises(ValueError, match='Incomplete prediction join'):
        join_day(session, pred)
