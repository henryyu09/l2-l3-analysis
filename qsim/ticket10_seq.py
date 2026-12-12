"""Day-local ESU24 windows and sequence classifiers."""

import numpy as np

STEPS = 50


def endpoints(y, stride):
    """Require 50 prior spawns, even though the last window row is the endpoint."""
    idx = np.arange(0, len(y), stride)
    short = int(np.searchsorted(idx, STEPS))
    idx = idx[short:]
    known = y[idx] >= 0
    return idx[known], short, int((~known).sum())


def windows(x, idx):
    """Index a single day-side. Do not materialize all overlapping windows."""
    if np.any(idx < STEPS):
        raise ValueError('insufficient same-day history')
    view = np.lib.stride_tricks.sliding_window_view(x, STEPS, axis=0)
    return view.swapaxes(1, 2)[idx - STEPS + 1]


class EchoState:
    """Fixed ReservoirPy dynamics, batched over independent windows."""

    def __init__(self, features):
        from reservoirpy.nodes import Reservoir
        from sklearn.linear_model import LogisticRegression

        self.node = Reservoir(units=32, lr=0.5, sr=0.8, input_scaling=0.1,
                              input_connectivity=1., rc_connectivity=1.,
                              seed=42, dtype=np.float32)
        self.node.initialize(np.zeros((STEPS, features), np.float32))
        self.readout = LogisticRegression(max_iter=500)

    def states(self, x, idx):
        # Win is shared: project each spawn once, not once per overlapping window.
        r = self.node
        projected = x @ r.Win.T
        states = np.empty((len(idx), r.units), np.float32)
        for start in range(0, len(idx), 8192):
            end = idx[start:start + 8192]
            h = np.zeros((len(end), r.units), np.float32)
            # Steps 1-10 warm the zero initial state. Only step 50 reaches the readout.
            for lag in reversed(range(STEPS)):
                h = (1 - r.lr) * h + r.lr * r.activation(h @ r.W.T + projected[end - lag] + r.bias)
            states[start:start + len(end)] = h
        return states


def save_checkpoint(path, state):
    import torch

    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix('.tmp')
    torch.save(state, temp)
    temp.replace(path)


def load_checkpoint(path):
    import torch

    return torch.load(path, map_location='cpu', weights_only=True)


def gru_classifier():
    from torch import nn

    class GRU(nn.Module):
        def __init__(self):
            super().__init__()
            self.gru = nn.GRU(115, 32, batch_first=True)
            self.head = nn.Linear(32, 3)

        def forward(self, x):
            _, last = self.gru(x)
            return self.head(last[0])

    return GRU()


def tcn_classifier():
    import torch.nn.functional as F
    from torch import nn

    class TCN(nn.Module):
        def __init__(self):
            super().__init__()
            self.project = nn.Linear(115, 24)
            self.layers = nn.ModuleList(nn.Linear(48, 24) for _ in range(6))
            self.head = nn.Linear(24, 3)

        def forward(self, x):
            # Only the final causal output is needed. For a width-2 kernel
            # at dilations 1, 2, ..., 32 its ancestors are disjoint pairs.
            # Applying one shared linear map per pair skips all unused outputs.
            h = F.pad(self.project(x), (0, 0, 64 - STEPS, 0))
            for layer in self.layers:
                h = h[:, 1::2] + F.gelu(layer(h.reshape(len(x), -1, 48)))
            return self.head(h[:, -1])

    return TCN()
