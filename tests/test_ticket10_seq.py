"""Integration checks for day-local ESU24 sequence fits."""

import numpy as np
import polars as pl
import pytest

from qsim.ticket10_seq import EchoState, endpoints, load_checkpoint, save_checkpoint, windows
from qsim.ticket9_eval import outcomes
from scripts.ticket9_evaluate import DMID, FILL, TOX, read_day


def test_day_side_windows_and_joint_labels(tmp_path):
    i = np.arange(64)
    fill, toxic = i % 2, (i % 4 >= 2).astype(float)
    toxic[51] = np.nan
    for day in (0, 1000):
        path = tmp_path / f'{day}.parquet'
        pl.DataFrame({'timestamp_ns': i, 'side': 'ASK', 'is_sunday_evening': 0,
                      'bid_sz_00': i + day, 'ask_sz_00': i + day + 100, 'imbalance_10': i,
                      FILL: fill, TOX: toxic, DMID: i}).write_parquet(path)
        x, y, _ = read_day(path, 'ASK', ['bid_sz_00', 'ask_sz_00', 'imbalance_10'], True, False)
        np.testing.assert_array_equal(y, outcomes(fill, toxic))
        idx, short, censored = endpoints(y, 1)
        assert (short, censored, len(idx)) == (50, 1, 13)
        assert list(idx[:2]) == [50, 52]
        assert endpoints(y, 20)[0].tolist() == [60]
        assert endpoints(y, 20)[1] == 3
        seq = windows(x, idx)
        assert seq.shape == (13, 50, 3)
        np.testing.assert_array_equal(seq[0], np.column_stack((i+day+100, i+day, -i))[1:51])
        np.testing.assert_array_equal(seq[:, -1], x[idx])
        with pytest.raises(ValueError):
            windows(x, np.array([49]))


def test_esn_batched_readout_matches_reservoirpy():
    pytest.importorskip('reservoirpy')
    x = np.random.default_rng(0).normal(size=(90, 4)).astype(np.float32)
    idx = np.arange(50, 90)
    model = EchoState(4)
    states = model.states(x, idx)
    assert states.shape == (40, 32)
    np.testing.assert_array_equal(states, EchoState(4).states(x, idx))
    np.testing.assert_allclose(states[-1], model.node.run(x[-50:])[-1], atol=1e-6)
    p = model.readout.fit(states, idx % 3).predict_proba(states)
    assert p.shape == (40, 3)
    np.testing.assert_allclose(p.sum(axis=1), 1, atol=1e-6)


def test_checkpoint_restores_next_optimizer_step(tmp_path):
    torch = pytest.importorskip('torch')
    model = torch.nn.Linear(2, 3)
    opt = torch.optim.AdamW(model.parameters())

    def step():
        opt.zero_grad()
        model(torch.ones(2)).square().sum().backward()
        opt.step()
        return model.weight.detach().clone()

    step()
    path = tmp_path / 'checkpoints' / 'fold.pt'
    save_checkpoint(path, dict(epoch=1, model=model.state_dict(), optimizer=opt.state_dict()))
    expected = step()
    state = load_checkpoint(path)
    assert state['epoch'] == 1
    model.load_state_dict(state['model'])
    opt.load_state_dict(state['optimizer'])
    assert torch.equal(expected, step())


def test_tcn_endpoint_matches_full_dilated_convolution():
    torch = pytest.importorskip('torch')
    import torch.nn.functional as F
    from qsim.ticket10_seq import tcn_classifier

    model = tcn_classifier()
    x = torch.randn(3, 50, 115)
    h = F.pad(model.project(x).transpose(1, 2), (14, 0))
    for i, layer in enumerate(model.layers):
        kernel = layer.weight.reshape(24, 2, 24).transpose(1, 2)
        dilation = 2 ** i
        h = h + F.gelu(F.conv1d(F.pad(h, (dilation, 0)), kernel, layer.bias, dilation=dilation))
    torch.testing.assert_close(model(x), model.head(h[:, :, -1]))
