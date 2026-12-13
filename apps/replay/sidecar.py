"""One local clock, one authenticated consumer. Run with python -m apps.replay.sidecar."""
from collections import deque
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from threading import Condition, Lock, Thread
from time import monotonic

import numpy as np
import polars as pl

from qsim.frozen_model import load_manifest
from qsim.l3_recon import RollingEventTracker, spawn_label
from .day import CACHE, STRIDE, checkpoints, event, events, predictions, restore
from .inventory import DATASETS, FROZEN, NS, discover, inventory

FPS = 30
HISTORY = 24
LARGE_TRADE = 50


def navigation(labels, tape, probs):
    # Exports carry horizon flags, not fill timestamps. Index decision instants.
    fill = pl.col('filled_1000000000ns') == 1
    toxic = pl.col('toxic_1000000000ns') == 1
    regimes = probs.select('timestamp_ns', 'regime').sort('timestamp_ns')
    changes = regimes.filter(pl.col('regime') != pl.col('regime').shift())
    return {
        'Fill': np.unique(labels.filter(fill)['timestamp_ns'].to_numpy()),
        'Toxic': np.unique(labels.filter(fill & toxic)['timestamp_ns'].to_numpy()),
        'Large Trade': np.unique(tape.filter(pl.col('size') >= LARGE_TRADE)['ts_event'].to_numpy()),
        'Regime Change': np.unique(changes['timestamp_ns'].to_numpy()),
    }


def neighbors(times, now, bounds, start):
    before = int(times.searchsorted(now)) - 1
    after = int(times.searchsorted(now, side='right'))
    return [(int(times[i])-start)/NS if 0 <= i < len(times) and bounds[0] <= times[i] <= bounds[1] else None
            for i in (before, after)]


class Bars:
    def __init__(self, tape):
        self.px = tape['price_tq'].to_numpy() / 4
        seconds = tape['ts_event'].to_numpy() // NS
        self.times, self.first = np.unique(seconds, return_index=True)
        self.high = np.maximum.reduceat(self.px, self.first)
        self.low = np.minimum.reduceat(self.px, self.first)

    def through(self, count, limit=150):
        if not count:
            return []
        last = int(self.first.searchsorted(count)) - 1
        rows = [[int(self.times[i]), self.px[self.first[i]], self.high[i], self.low[i],
                 self.px[self.first[i+1]-1]] for i in range(max(0, last-limit+1), last)]
        partial = self.px[self.first[last]:count]
        return rows + [[int(self.times[last]), partial[0], partial.max(), partial.min(), partial[-1]]]


def outcome(label, filled, toxic, now, last_event, reveal):
    if not reveal:
        if label.fill_time_ns < 0:
            if now <= label.timestamp_ns + NS:
                return 'Open'
            if filled:
                return 'Unknown'
        elif last_event < label.fill_time_ns + NS:
            return 'Filled'
    if not filled:
        return 'Expired' if filled == 0 else 'Unknown'
    return 'Unknown' if toxic is None else ('Toxic' if toxic else 'Benign')


class Replay:
    def __init__(self, session, progress):
        self.start, self.end = session.start, session.end
        _, self.symbol, self.instrument = DATASETS[session.dataset]
        progress('Verifying frozen model')
        start = monotonic()
        CACHE.mkdir(exist_ok=True)
        manifest = load_manifest(FROZEN / 'manifest.json')
        probs = predictions(manifest, session.days, progress)
        progress('Matching outcomes')
        self.regime = probs['regime'][0]
        labels = pl.read_parquet(session.days[-1], columns=[
            'timestamp_ns', 'side', 'filled_1000000000ns', 'toxic_1000000000ns'])
        joined = labels.join(probs, on=['timestamp_ns', 'side'], how='left').sort('timestamp_ns')
        self.sides = {s: joined.filter(pl.col('side') == s) for s in ('BID', 'ASK')}
        self.spawns = self.sides['BID']['timestamp_ns'].to_numpy()
        if not np.array_equal(self.spawns, self.sides['ASK']['timestamp_ns'].to_numpy()):
            raise ValueError('Expected paired spawns')
        progress('Reading tick data')
        self.data = events(session)
        progress('Loading order book')
        self.states = checkpoints(self.data, session, progress)
        progress('Indexing spawns and trades')
        self.ts = self.data['ts_event'].to_numpy()
        last = np.flatnonzero(self.data['flags'].to_numpy() & 128)
        self.boundaries = last[np.searchsorted(self.ts[last], self.spawns)]
        if not np.array_equal(self.ts[self.boundaries], self.spawns):
            raise ValueError('Missing F_LAST boundary')
        self.trades = np.flatnonzero((self.data['action'] == 'T').to_numpy())
        self.tape = self.data[self.trades].select('ts_event', 'side', 'price_tq', 'size')
        self.bars = Bars(self.tape)
        progress('Indexing navigation')
        then = monotonic()
        self.navigation = navigation(labels, self.tape, probs)
        print(f'Navigation index: {monotonic()-then:.3f}s')
        self.coverage = session.coverage
        self.stream = int(self.ts[0]), int(self.ts[-1])
        self.bounds = self.stream
        self.limit = len(self.ts)
        self.session_only = self.playing = self.reveal = False
        self.speed = 1
        self.index = -1
        midnight = self.end - self.end % (86400 * NS)
        self.seek(self.clamp(midnight + 14 * 3600 * NS))
        print(f'Day loaded: {monotonic()-start:.3f}s, {len(self.ts)} events')

    def seek(self, now, stop=None):
        if stop is None:
            stop = int(self.ts.searchsorted(now, side='right'))
        past = int(self.boundaries.searchsorted(stop))
        first = max(0, past - HISTORY)
        warm = min(stop, int(self.boundaries[first]))
        if stop < self.index or warm // STRIDE * STRIDE > self.index:
            self.index, self.book = restore(self.states, warm, self.start, self.symbol, self.instrument)
            self.labels = deque(maxlen=HISTORY * 2)
            self.next_spawn = first
        elif first >= self.next_spawn:
            # A forward jump need not track queues that will leave the frame.
            self.labels.clear()
            self.next_spawn = first
        for i, row in enumerate(self.data.slice(self.index, stop-self.index).iter_rows(), self.index):
            e = event(row, self.symbol, self.instrument)
            if i % STRIDE == 0:
                # Book records rolling statistics that the replay never queries or prunes.
                self.book._events = RollingEventTracker()
            if e.action not in ('ADD', 'NONE'):
                for _, label, _, _, trace in reversed(self.labels):
                    if e.timestamp_ns > label.timestamp_ns + NS:
                        break
                    label.on_event(e, self.book)
                    if e.action in ('CANCEL', 'MODIFY', 'FILL') and trace[-1][1] != label.remaining_ahead:
                        trace.append([(e.timestamp_ns - label.timestamp_ns) // 1000000, label.remaining_ahead])
            self.book.apply(e)
            if self.next_spawn < past and i == self.boundaries[self.next_spawn]:
                for side, rows in self.sides.items():
                    label = spawn_label(self.book, e.timestamp_ns, side)
                    self.labels.append((side, label, rows['filled_1000000000ns'][self.next_spawn],
                                        rows['toxic_1000000000ns'][self.next_spawn],
                                        [[0, label.total_queue_depth_ahead]]))
                self.next_spawn += 1
        self.index, self.now = stop, now
        if now >= self.bounds[1] and stop >= self.limit:
            self.playing = False

    def clamp(self, now):
        return min(self.bounds[1], max(self.bounds[0], now))

    def advance_max(self, deadline):
        # Spend the frame budget on consecutive MBO rows, not simulated seconds.
        while self.index < self.limit:
            stop = min(self.limit, self.index + 256)
            self.seek(int(self.ts[stop-1]), stop)
            if monotonic() >= deadline:
                break

    def command(self, action, value=None):
        if action == 'play':
            self.playing = bool(value) and self.index < self.limit
        elif action == 'speed' and value in (0.1, 0.25, 0.5, 1, 2, 5, 10, 'max'):
            self.speed = value
        elif action == 'reveal':
            self.reveal = bool(value)
        elif action == 'session':
            self.session_only = bool(value)
            self.bounds = self.coverage if self.session_only else self.stream
            self.limit = int(self.ts.searchsorted(self.bounds[1], side='right'))
            target = self.clamp(self.now)
            if target != self.now or self.index >= self.limit:
                self.seek(target)
        elif action == 'seek' and 0 <= value <= 86400:
            self.seek(self.clamp(self.start + round(value * NS)))
        elif action in ('event', 'spawn'):
            self.playing = False
            back = value == -1
            i = self.index
            between = i > 0 and self.ts[i-1] < self.now
            if action == 'spawn':
                j = self.next_spawn
                if back:
                    j = int(self.boundaries.searchsorted(i if between else i-1)) - 1
                i = int(self.boundaries[j]) if 0 <= j < len(self.spawns) else (-1 if back else self.limit)
            elif back:
                i -= 1 if between else 2
            if i < 0 or (i < self.limit and self.ts[i] < self.bounds[0]):
                if self.now > self.bounds[0]:
                    self.seek(self.bounds[0])
            elif i >= self.limit:
                self.seek(self.bounds[1])
            else:
                self.seek(int(self.ts[i]), i+1)
        else:
            raise ValueError('Invalid command')

    def frame(self):
        snap = self.book.snapshot()
        depth = {s: [[snap[f'{s}_px_{i:02}'], snap[f'{s}_sz_{i:02}'], snap[f'{s}_ct_{i:02}']]
                     for i in range(10)] for s in ('bid', 'ask')}
        n = int(self.trades.searchsorted(self.index))
        tape = [[ts // 1000000, side, px, size] for ts, side, px, size in
                self.tape.slice(max(0, n-24), min(n, 24)).iter_rows()]
        last_event = int(self.ts[self.index-1]) if self.index else self.start
        queue = [[side, label.timestamp_ns // 1000000, label.price_tq, label.total_queue_depth_ahead,
                  label.remaining_ahead, outcome(label, fill, toxic, self.now, last_event, self.reveal),
                  trace, min(1000, (self.now-label.timestamp_ns)//1000000)]
                 for side, label, fill, toxic, trace in reversed(self.labels)]
        first = int(self.spawns.searchsorted(self.now - 30 * NS))
        curves = {}
        for side, rows in self.sides.items():
            curves[side] = [[(ts-self.now)/NS, round(1-p, 5), round(t, 5)] for ts, p, t in
                            rows.slice(first, self.next_spawn-first).select('timestamp_ns', 'p_no_fill',
                                                                          'p_toxic').iter_rows() if p is not None]
        return dict(time=(self.now-self.start)/NS, ms=self.now//1000000, index=self.index,
                    playing=self.playing, reveal=self.reveal, speed=self.speed, regime=self.regime,
                    sessionOnly=self.session_only, largeTrade=LARGE_TRADE,
                    coverage=[(t-self.start)/NS for t in self.coverage],
                    stream=[(t-self.start)/NS for t in self.stream],
                    jumps={k: neighbors(v, self.now, self.bounds, self.start) for k, v in self.navigation.items()},
                    bars=self.bars.through(n), tape=tape, queue=queue, curves=curves, **depth)


class Clock:
    def __init__(self, replay):
        self.day = replay
        self.changed = Condition()
        self.version = 0
        self.anchor = monotonic()

    def control(self, command):
        with self.changed:
            self.day.command(**command)
            self.anchor = monotonic()
            self.version += 1
            self.changed.notify_all()

    def stream(self):
        seen = -1
        deadline = monotonic()
        while True:
            with self.changed:
                if seen == self.version:
                    timeout = max(0, deadline - monotonic()) if self.day.playing else 5
                    self.changed.wait_for(lambda: seen != self.version, timeout)
                if seen != self.version or self.day.playing:
                    if self.day.playing:
                        now = monotonic()
                        deadline = (now if seen != self.version or now-deadline > 1/FPS else deadline) + 1/FPS
                        if seen == self.version:
                            if self.day.speed == 'max':
                                self.day.advance_max(now + 0.8/FPS)
                            else:
                                delta = int((now-self.anchor)*NS*self.day.speed)
                                self.day.seek(self.day.clamp(self.day.now+delta))
                        self.anchor = now
                    seen = self.version
                    frame = dict(version=seen, **self.day.frame())
                    data = b'data: ' + json.dumps(frame, separators=(',', ':')).encode() + b'\n\n'
                else:
                    data = b': heartbeat\n\n'
            yield data


class Loader:
    def __init__(self):
        self.lock = Lock()
        self.clock = self.current = self.loading = self.progress = self.error = None
        self.cancelled = False

    def status(self):
        with self.lock:
            return dict(current=self.current, loading=self.loading, error=self.error,
                        progress='Cancelling' if self.cancelled else self.progress)

    def start(self, day):
        with self.lock:
            if self.loading or not isinstance(day, str) or not day:
                raise ValueError('Invalid load')
            self.loading, self.progress, self.error = day, 'Checking coverage', None
            Thread(target=self.load, args=(day,), daemon=True).start()

    def update(self, progress):
        with self.lock:
            if self.cancelled:
                raise InterruptedError
            self.progress = progress

    def load(self, day):
        clock = error = None
        try:
            session = next((s for s in discover() if s.describe()['id'] == day), None)
            if not session or not session.describe()['replay']:
                raise ValueError('Tick replay unavailable for this session')
            clock = Clock(Replay(session, self.update))
        except InterruptedError:
            pass
        except Exception as exc:
            error = str(exc) or type(exc).__name__
        with self.lock:
            if not self.cancelled:
                self.error = error
                if clock:
                    self.clock, self.current = clock, day
            self.loading = self.progress = None
            self.cancelled = False


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def authorized(self):
        if hmac.compare_digest(self.headers.get('X-Replay-Key', ''), self.server.secret):
            return True
        self.send_error(403)
        return False

    def respond(self, value):
        data = json.dumps(value).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if not self.authorized():
            return
        if self.path == '/health':
            self.respond(self.server.loader.status())
        elif self.path == '/inventory':
            self.respond(inventory())
        elif self.path == '/frames' and self.server.loader.clock:
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream')
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            try:
                for data in self.server.loader.clock.stream():
                    self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass
        else:
            self.send_error(404)

    def do_POST(self):
        if not self.authorized():
            return
        loader = self.server.loader
        if self.path == '/cancel':
            with loader.lock:
                if loader.loading:
                    loader.cancelled = True
            return self.respond(loader.status())
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 256:
                raise ValueError
            command = json.loads(self.rfile.read(size))
            if self.path == '/load':
                loader.start(command)
                return self.respond(loader.status())
            if self.path != '/control' or not loader.clock:
                return self.send_error(404)
            loader.clock.control(command)
        except (ValueError, TypeError):
            return self.send_error(400)
        self.send_response(204)
        self.end_headers()


if __name__ == '__main__':
    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        server.secret = os.environ['REPLAY_KEY']
        server.loader = Loader()
        print(f'PORT {server.server_port}', flush=True)
        server.serve_forever()
