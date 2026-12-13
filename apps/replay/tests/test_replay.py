import numpy as np

from apps.replay.day import STRIDE, checkpoint_rows, event, restore
from apps.replay.inventory import NS
from apps.replay.sidecar import Bars, auction_instants, outcome, print_archive
from qsim.l3_recon import ActiveLabel, Book

START = 1741644000 * NS


def test_bars_exclude_later_prints_in_same_second():
    bars = Bars(np.array([0, 1, 2, NS, NS+1]), np.array([1, 3, .5, 2, 5]), 1000)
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


def test_auction_instants_mark_side_less_trade_prints_once():
    # A side-less trade execution is the auction print. Regular trades carry a
    # side, FILL rows carry the price but not the print, and a repeated instant
    # collapses to one marker.
    stamps = np.array([START, START, START + NS, START + 2 * NS, START + 3 * NS])
    actions = np.array(['T', 'F', 'T', 'T', 'F'])
    sides = np.array(['N', 'N', 'N', 'B', 'N'])
    assert auction_instants(stamps, actions, sides, START) == [0.0, 1.0]
    assert auction_instants(stamps, np.array(['A'] * 5), sides, START) == []


def test_print_archive_packs_session_offsets_in_execution_order():
    # The overlay fetch carries milliseconds from the open, tick quarters, size
    # and the nanoseconds inside that millisecond, so a sample at one exact
    # instant cannot read a print from later in it and the renderer still
    # applies its own playhead without the tape.
    archive = print_archive(np.array([START + 507, START + 5_000_507]), np.array([8000, 8004]),
                            np.array([3, 5]), START)
    assert len(archive) == 32
    assert np.frombuffer(archive, dtype='<i4').reshape(-1, 4).tolist() == [[0, 8000, 3, 507],
                                                                          [5, 8004, 5, 507]]


def test_bar_boundaries_use_integer_ns_at_every_interval():
    for interval in (100, 1000, 5000, 15000, 60000):
        width = interval * 1000000
        timestamps = np.array([START, START+width-1, START+width, START+width+1])
        bars = Bars(timestamps, np.array([1, 2, 3, 4]), interval)
        assert bars.through(3) == [[START/NS, 1, 2, 1, 2], [(START+width)/NS, 3, 3, 3, 3]]
        assert bars.through(4, 1) == [[(START+width)/NS, 3, 4, 3, 4]]
