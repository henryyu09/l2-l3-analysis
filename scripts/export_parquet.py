from pathlib import Path
from databento import DBNStore
import polars as pl

DIR = Path("data/GLBX-20260615-X8CTJLESUP")
date_str = "20260607"

dbn_path = DIR / f"glbx-mdp3-{date_str}.mbo.dbn.zst"
output_path = DIR / f"{date_str}.parquet"

file = DBNStore.from_file(dbn_path)
file.to_parquet(output_path, price_type="float", pretty_ts=False)

df = pl.read_parquet(output_path)
df = df.select([
    "ts_event",
    "action",
    "side",
    "price",
    "size",
    "order_id",
    "flags",
    "symbol",
])
df = df.filter(pl.col("symbol")=="ESM6") # june 2026 contract
df.write_parquet(output_path)
print(f"Wrote to {output_path}")