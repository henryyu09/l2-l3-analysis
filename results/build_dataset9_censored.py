# Install censored day files into results/dataset9 (replacing symlinks to results/new) and rebuild splits.
# Run results/censor_dataset9.py first. qsim.dataset.build_dataset fits its scaler on the censored train rows.
import os, shutil, sys
sys.path.insert(0, '/Users/home/Desktop/work/l2_simulator')
os.chdir('/Users/home/Desktop/work/l2_simulator')
from pathlib import Path
import polars as pl
from qsim.dataset import build_dataset, DatasetConfig, model_feature_columns

stage = Path('results/dataset9_censored_stage')
out = Path('results/dataset9')
for i in range(1, 10):
    dst = out / f'day_{i}.parquet'
    src = stage / f'day_{i}.parquet'
    if dst.exists() or dst.is_symlink():
        dst.unlink()
    shutil.copyfile(src, dst)
    print('installed censored day', i, pl.read_parquet(dst, columns=['timestamp_ns']).height)
# accounting.parquet in dataset9 already holds the first 9 merged accounting rows (keys for build_dataset).
# It stays unchanged. Pre-censor counts in it refer to results/new, not to the censored files.
data = build_dataset(DatasetConfig(data_dir=str(out)))
for k, v in data.items():
    v.write_parquet(out / f'{k}.parquet')
    print(k, v.shape)
print('feature cols', len(model_feature_columns(pl.read_parquet(out / 'day_1.parquet').columns)))
print('split total', sum(v.height for v in data.values()))
