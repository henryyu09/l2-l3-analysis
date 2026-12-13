import numpy as np
import polars as pl

from apps.replay.day import STRIDE, checkpoint_rows, event, restore
from apps.replay.inventory import NS
from apps.replay.sidecar import Bars, outcome
from qsim.l3_recon import ActiveLabel, Book

START = 1741644000 * NS


def test_bars_exclude_later_prints_in_same_second():
    bars = Bars(pl.DataFrame({'ts_event': [0, 1, 2, NS, NS+1], 'price_tq': [4, 12, 2, 8, 20]}))
    assert bars.through(0) == []
    assert bars.through(2) == [[0, 1, 3, 1, 3]]
    assert bars.through(4) == [[0, 1, 3, .5, .5], [1, 2, 2, 2, 2]]


def test_outcomes_wait_for_fill_and_adverse_observation():
    label = ActiveLabel(START, 100)
    assert outcome(label, 1, 1, START, START, False) == 'Open'
    assert outcome(label, 1, 1, START, START, True) == 'Toxic'
    assert outcome(label, 0, None, START+NS, START, False) == 'Open'
    assert outcome(label, 0, None, START+NS+1, START, False) == 'Expired'
    label.fill_time_ns = START + 10
    due = label.fill_time_ns + NS
    assert outcome(label, 1, 1, due, due-1, False) == 'Filled'
    assert outcome(label, 1, 1, due, due, False) == 'Toxic'
    assert outcome(label, 1, None, due, due, False) == 'Unknown'


def test_checkpoint_seek_matches_linear_book_including_priority():
    rows = [('A', 'B', 100, 4, 1), ('A', 'B', 100, 2, 2), ('M', 'B', 100, 5, 1),
            ('C', 'B', 100, 1, 2), ('A', 'A', 103, 4, 3), ('M', 'A', 102, 4, 3)]
    orders = {}
    checkpoint_rows(orders, rows[:4])
    states = {str(STRIDE): np.array([(k, *v) for k, v in orders.items()])}
    offset, resumed = restore(states, STRIDE+2, START, 'ESH5', 5002)
    assert offset == STRIDE
    linear = Book()
    for i, row in enumerate(rows):
        message = event((START+i, *row, 128), 'ESH5', 5002)
        linear.apply(message)
        if i >= 4:
            resumed.apply(message)
    assert resumed.snapshot() == linear.snapshot()
    assert [o.order_id for o in resumed.bids[100]] == [2, 1]
