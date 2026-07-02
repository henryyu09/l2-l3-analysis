"""Test to validate the Book class against real data."""
from qsim.pipeline import load_day_mbo
from qsim.l3_recon import Book
from qsim.l2_features import extract_features
import polars as pl

events = load_day_mbo("data/GLBX-20260615-X8CTJLESUP/20260607.parquet")
print(f"Loaded {len(events)} events")

book = Book()
snapshot_count = 0
crossed_count = 0
records = []

for event in events:
    book.apply(event)
    
    if event.flags & 128: # to check for F_LAST
        snap = book.snapshot(levels=10, timestamp_ns=event.timestamp_ns)
        
        # check if best bid < best ask
        bid_px = snap["bid_px_00"]
        ask_px = snap["ask_px_00"]
        if bid_px is not None and ask_px is not None and bid_px >= ask_px:
            # print(f"Crossed book at {event.timestamp_ns}: bid={bid_px}/ask={ask_px}")
            crossed_count += 1
        assert bid_px > 0 and ask_px > 0
        
        # # BBO should be non-decreasing on ask
        # if prev_ask is not None and ask_px is not None:
        #     assert ask_px >= prev_ask, f"Ask improved without trade at {event.timestamp_ns}"
        # prev_ask = ask_px
        
        # # BBO should be non-increasing on bid
        # if prev_bid is not None and bid_px is not None:
        #     assert bid_px <= prev_bid, f"Bid improved without trade at {event.timestamp_ns}"
        # prev_bid = bid_px
        
        snapshot_count += 1

# final state summary
print(f"Snapshots taken: {snapshot_count}")
print(f"Crossed books: {crossed_count}")
print(f"Active orders: {len(book.orders_by_id)}")
final_bid = book.snapshot(1)
print(f"Final BBO: bid={final_bid['bid_px_00']}x{final_bid['bid_sz_00']}\n ask={final_bid['ask_px_00']}x{final_bid['ask_sz_00']}")

snapshots_df = pl.concat(records)
print(f"Snapshot Dataframe: {snapshots_df.shape[0]} rows x {snapshots_df.shape[1]} cols")

features = extract_features(snapshots_df, horizons_ns=[100_100_100]).collect()
print(f"Feature matrix: {features.shape[0]} rows x {features.shape[1]} cols")
print(f"Feature columns: {[c for c in features.columns if not c.startswith('bid_') and not c.startswith('ask_')]}")
print(f"First 5 feature rows:")
print(features.head(5))

# spread should be positive
spread = features.filter(pl.col("spread_tq") > 0)
print(f"Rows with positive spread: {spread.shape[0]} / {features.shape[0]}")
if spread.shape[0] > 0:
    print(f"Mean spread: {spread['spread_tq'].mean():.1f}tick_quarters")
    print(f"Mean microprice: {spread['microprice_tq'].mean():.2f}")
    print(f"Mean imbalance: {spread['imbalance_10'].mean():3f}")

# every order in orders_by_id must exist in the SortedDict
for oid, state in book.orders_by_id.items():
    levels = book.bids if state.side == "BID" else book.asks
    queue = levels.get(state.price_tq)
    assert queue is not None, f"Order {oid} at missing level {state.price_tq}"
    assert any(o.order_id == oid for o in queue), f"Order {oid} not found in level queue"
print("Consistency check passed")

# no negative quantities
for oid, state in book.orders_by_id.items():
    assert state.quantity >= 0, f"Order {oid} has negative quantity {state.quantity}"
print("No negative quantities found")