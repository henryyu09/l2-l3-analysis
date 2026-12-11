"""Data loading and streaming interface for L3/L2 datasets.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import polars as pl


@dataclass(frozen=True)
class L3Event:
    """Normalized Level-3 (MBO) event.

    Attributes:
        timestamp_ns: Nanoseconds since the Unix epoch (from ``ts_event``).
        symbol: Underlying contract symbol, e.g. ``'ESM6'``.
        side: Normalized side - ``'BID'``, ``'ASK'``, or ``'NONE'``.
        price_tq: Price in quarter-tick units. The source may be integer
            nanodollars (DBN raw, 1 unit = 1e-9 dollars) or float dollars
            (parquet export). Both are normalized to integer tick_quarters.
        order_id: String representation of the original order id.
        action: Normalized action - ``'ADD'``, ``'MODIFY'``, ``'CANCEL'``,
            ``'CLEAR_BOOK'``, ``'TRADE'``, ``'FILL'``, or ``'NONE'``.
        quantity: Remaining quantity after this action. For ``ADD``/``MODIFY``
            this equals ``size``; for cancellations/clears/trades/fills it is 0.
        fill_qty: Quantity filled in this event; non-zero only for ``TRADE`` and ``'FILL'``.
        cancel_qty: Quantity cancelled by this event, from the source
            ``size`` on a ``CANCEL`` row (or an explicit ``cancel_qty``
            column). 0 means the source provided no cancel size, in which
            case a cancel removes the full order (legacy behavior).
        instrument_id: Source instrument identifier, or None when the
            source row provides no ``instrument_id`` column/value.
        flags: Databento flags bitfield. ``F_LAST`` (1) marks the last message
            in an event sequence — used as a snapshot boundary signal.
    """

    timestamp_ns: int
    symbol: str
    side: str
    price_tq: int
    order_id: str
    action: str
    quantity: int
    fill_qty: int
    flags: int = 0
    cancel_qty: int = 0
    instrument_id: Optional[int] = None


def _normalize_mbo(path: str) -> "pl.DataFrame":
    """Load and normalize MBO data into a prepared Polars DataFrame.

    Shared by ``load_day_mbo`` and ``stream_day_mbo``.  All column
    transformations are applied once here

    Returns a DataFrame with columns:
        timestamp_ns, norm_side, price_tq, order_id_str,
        norm_action, quantity, fill_qty, flags, cancel_qty, instrument_id
    sorted by (timestamp_ns, _row_idx).
    """
    p = Path(path)
    if p.suffix.lower() == ".csv":
        df = pl.read_csv(path)
    else:
        df = pl.read_parquet(path)

    df = df.with_row_index("_row_idx")

    if "ts_event" in df.columns:
        if df["ts_event"].dtype == pl.Datetime:
            df = df.with_columns(pl.col("ts_event").dt.timestamp("ns").alias("timestamp_ns"))
        elif df["ts_event"].dtype == pl.Utf8:
            df = df.with_columns(
                pl.col("ts_event")
                .str.to_datetime(time_unit="ns", time_zone="UTC")
                .dt.timestamp("ns")
                .alias("timestamp_ns")
            )
        else:
            df = df.with_columns(pl.col("ts_event").cast(pl.Int64).alias("timestamp_ns"))
    elif "timestamp_ns" in df.columns:
        df = df.with_columns(pl.col("timestamp_ns").cast(pl.Int64).alias("timestamp_ns"))
    else:
        raise ValueError("Input must contain 'ts_event' or 'timestamp_ns' column")

    action_map = {
        "A": "ADD",
        "M": "MODIFY",
        "C": "CANCEL",
        "R": "CLEAR_BOOK",
        "T": "TRADE",
        "F": "FILL",
        "N": "NONE",
    }
    action_expr = pl.col("action")
    for code, name in action_map.items():
        action_expr = action_expr.replace(code, name)
    df = df.with_columns(action_expr.alias("norm_action"))
    df = df.with_columns(pl.col("norm_action").alias("source_action"))

    side_map = {"B": "BID", "A": "ASK", "N": "NONE"}
    side_expr = pl.col("side")
    for code, name in side_map.items():
        side_expr = side_expr.replace(code, name)
    df = df.with_columns(side_expr.alias("norm_side"))

    if "price" in df.columns:
        price_col = pl.col("price")
        if df["price"].dtype.is_integer():
            price_expr = (price_col / 1_000_000_000 * 4).round().cast(pl.Int64)
        else:
            price_expr = (price_col * 4).round().cast(pl.Int64)

        df = df.with_columns(
            pl.when(price_col.is_null())
            .then(0)
            .otherwise(price_expr)
            .alias("price_tq")
        )
    elif "price_tq" in df.columns:
        df = df.with_columns(pl.col("price_tq").cast(pl.Int64).alias("price_tq"))
    else:
        raise ValueError("Input must contain 'price' or 'price_tq' column")

    df = df.with_columns(pl.col("order_id").cast(pl.Utf8).alias("order_id_str"))

    if "flags" in df.columns:
        df = df.with_columns(pl.col("flags").cast(pl.Int64).alias("flags"))
    else:
        df = df.with_columns(pl.lit(0, dtype=pl.Int64).alias("flags"))

    if "instrument_id" in df.columns:
        df = df.with_columns(pl.col("instrument_id").cast(pl.Int64).alias("instrument_id"))
    else:
        df = df.with_columns(pl.lit(None, dtype=pl.Int64).alias("instrument_id"))

    has_size = "size" in df.columns
    has_fill_qty = "fill_qty" in df.columns

    if has_size:
        df = df.with_columns(
            pl.when(pl.col("norm_action").is_in(["ADD", "MODIFY"]))
            .then(pl.col("size"))
            .otherwise(0)
            .alias("quantity")
        )

        df = df.with_columns(
            pl.when(
                (pl.col("norm_action") == "MODIFY") & (pl.col("size") == 0)
            )
            .then(pl.lit("CANCEL"))
            .otherwise(pl.col("norm_action"))
            .alias("norm_action")
        )
        df = df.with_columns(
            pl.when(pl.col("norm_action") == "CANCEL")
            .then(0)
            .otherwise(pl.col("quantity"))
            .alias("quantity")
        )

        if has_fill_qty:
            df = df.with_columns(pl.col("fill_qty").fill_null(0).cast(pl.Int64).alias("fill_qty"))
        else:
            df = df.with_columns(
                pl.when(pl.col("norm_action").is_in(["TRADE", "FILL"]))
                .then(pl.col("size"))
                .otherwise(0)
                .alias("fill_qty")
            )
    else:
        df = df.with_columns(pl.col("quantity").cast(pl.Int64).alias("quantity"))
        if has_fill_qty:
            df = df.with_columns(pl.col("fill_qty").fill_null(0).cast(pl.Int64).alias("fill_qty"))
        else:
            df = df.with_columns(
                pl.when(pl.col("norm_action").is_in(["TRADE", "FILL"]))
                .then(pl.col("quantity"))
                .otherwise(0)
                .alias("fill_qty")
            )

    if "cancel_qty" in df.columns:
        explicit_cancel_qty = pl.col("cancel_qty").cast(pl.Int64, strict=False).fill_null(0)
        if has_size:
            size_expr = pl.col("size").cast(pl.Int64, strict=False).fill_null(0)
            df = df.with_columns(
                pl.when(pl.col("source_action") == "CANCEL")
                .then(
                    pl.when(explicit_cancel_qty > 0)
                    .then(explicit_cancel_qty)
                    .when(size_expr > 0)
                    .then(size_expr)
                    .otherwise(0)
                )
                .otherwise(0)
                .alias("cancel_qty")
            )
        else:
            df = df.with_columns(
                pl.when(
                    (pl.col("source_action") == "CANCEL") & (explicit_cancel_qty > 0)
                )
                .then(explicit_cancel_qty)
                .otherwise(0)
                .alias("cancel_qty")
            )
    elif has_size:
        df = df.with_columns(
            pl.when((pl.col("source_action") == "CANCEL") & (pl.col("size").fill_null(0) > 0))
            .then(pl.col("size").cast(pl.Int64))
            .otherwise(0)
            .alias("cancel_qty")
        )
    else:
        df = df.with_columns(pl.lit(0, dtype=pl.Int64).alias("cancel_qty"))

    df = df.sort(["timestamp_ns", "_row_idx"])

    return df.select(
        ["timestamp_ns", "norm_side", "price_tq", "order_id_str",
         "norm_action", "quantity", "fill_qty", "flags", "cancel_qty",
         "instrument_id"]
    )


def stream_day_mbo(path: str, symbol: str = "ESM6"):
    """Stream MBO events one-at-a-time via a generator.

    Uses ``_normalize_mbo`` for column transformation then yields
    ``L3Event`` objects lazily via ``df.iter_rows()``

    Output:
        L3Event: One normalized MBO event per row.
    """
    df = _normalize_mbo(path)
    for row in df.iter_rows():
        yield L3Event(
            timestamp_ns=int(row[0]),
            symbol=symbol,
            side=row[1],
            price_tq=int(row[2]),
            order_id=str(row[3]),
            action=row[4],
            quantity=int(row[5]),
            fill_qty=int(row[6]),
            flags=int(row[7]),
            cancel_qty=int(row[8]) if row[8] is not None else 0,
            instrument_id=int(row[9]) if row[9] is not None else None,
        )


def load_day_mbo(path: str, symbol: str = "ESM6") -> list[L3Event]:
    return list(stream_day_mbo(path, symbol=symbol))