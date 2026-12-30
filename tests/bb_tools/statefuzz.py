"""
State sequence fuzzing of the AX.25 link layer (TESTWACHE R83, test tool only).

Two real AX25Conn state machines (tests/test_ax25_l2_two_station_sim.py: SimConn, Channel, Sim with the virtual
clock - the same pieces tests/test_ax25_fbb_live_2212.py _Link stands on) get a random but reproducible sequence of
actions from a seed:

    connect            a new outgoing link object A (MD1AAA -> MD2BBB); B comes from the first frame
    send_a n / send_b n   n bytes of the side's data stream (only while the link stands)
    rnr_a / unrnr_a / rnr_b / unrnr_b   own busy (set_RNR / unset_RNR)
    disc_a / disc_b    conn_disco()
    port_off / port_on the channel drops everything / delivers again
    loss p             share of frames lost on the channel (seeded random)
    param_a / param_b (name, value)   PacLen or MaxFrame changed on the running link
    run n              n ticks of the simulation (every other action runs one tick after it)

After every step the invariants are checked:
    * state index one of the state table (0..16), V(S)/V(R) < modulo, at most 7 unacknowledged frames (modulo 8), unACK keys < modulo
    * data: within one link that never saw SABM/DISC/DM/FRMR after it came up and started with empty queues (no
      carry-over of an earlier link), what B got is a prefix of what A sent (and the other way) - complete, in
      order, nothing doubled
At the end (finish): port on, no loss, busy off, run until settled: an untouched link has delivered everything;
then disc on both, run: no link object stays in the table (closed) - "no corpse after DISC + timeout".

A failure gives the seed, the step number and a shrunk sequence (steps left out while the same failure stays).
Each sequence runs in a child process with RLIMIT_AS and a time limit (tests.bb_tools.fuzz child setup).
"""
import random
import sys
import time
import traceback

from tests.bb_tools.fuzz import child_setup, _context

CONNECTED_FROM = 5             # 5 BEREIT and every state above it (REJ, busy, waiting for final) is a standing link


def state_indices():
    """ every stat_index of the state table (ax25_L3_StateTab: 0..16 in R83), read from the code, not assumed """
    from ax25.ax25_l3 import ax25_L3_StateTab as tab
    return frozenset(v.stat_index for v in vars(tab).values()
                     if isinstance(v, type) and isinstance(getattr(v, 'stat_index', None), int))
RESET_FLAGS = ('SABM', 'DISC', 'DM', 'FRMR')
SETTLE_TICKS = 4000     # ticks (0.1 s) without any progress = not delivered (TICK of test_ax25_l2_two_station_sim)
SETTLE_MAX_TICKS = 60000  # at most 6000 virtual s in all: paclen 32 / maxframe 1 needs ~3.3 s a frame (seed 8833)
END_TICKS = 6000

ACTIONS = ('connect', 'send_a', 'send_b', 'rnr_a', 'unrnr_a', 'rnr_b', 'unrnr_b', 'disc_a', 'disc_b',
           'port_off', 'port_on', 'loss', 'param_a', 'param_b', 'run')
WEIGHTS = (3, 8, 6, 2, 3, 2, 3, 1, 1, 1, 2, 2, 1, 1, 12)


class InvariantError(AssertionError):
    pass


def generate(seed, steps):
    """ the action sequence of a seed: [(name, arg)], always the same for the same seed """
    rng = random.Random('seq:%d' % int(seed))
    out = [('connect', None)]
    for _ in range(int(steps) - 1):
        name = rng.choices(ACTIONS, WEIGHTS)[0]
        if name in ('send_a', 'send_b'):
            arg = rng.choice((1, 10, 127, 128, 129, 300, 1000))
        elif name == 'loss':
            arg = rng.choice((0.0, 0.0, 0.1, 0.3, 0.6))
        elif name in ('param_a', 'param_b'):
            arg = rng.choice((('paclen', 32), ('paclen', 128), ('paclen', 256), ('maxframe', 1), ('maxframe', 3),
                              ('maxframe', 7)))
        elif name == 'run':
            arg = rng.choice((1, 5, 20, 60, 200))
        else:
            arg = None
        out.append((name, arg))
    return out


def _stream(side, start, n):
    """ the data stream of a side: byte i is a function of i (and the side), nothing repeats within 251 bytes """
    k = 7 if side == 'a' else 11
    return bytes(((start + i) * k + (start + i) // 251) % 251 for i in range(n))


class _Pair:
    """ one link A<->B from the moment both are connected """

    def __init__(self, a, b):
        self.a, self.b = a, b
        self.tainted = ''
        self.sent = {'a': bytearray(), 'b': bytearray()}
        self.rx0 = {'a': len(a.rx_data), 'b': len(b.rx_data)}


class Ax25World:
    """ the two stations. conn_cls: the station class (SimConn or a broken stub for the counter check) """

    def __init__(self, seed, conn_cls=None, n2=6):
        from tests import test_ax25_l2_two_station_sim as tss
        self._tss = tss
        self.valid_states = state_indices()
        self.conn_cls = conn_cls or tss.SimConn
        self.rng = random.Random('chan:%d' % int(seed))
        self.loss = 0.0
        self.port_on = True
        self.n2 = n2
        self.sim = tss.Sim(drop=self._drop, renew_b=True, n2=n2)
        self.sim.a = None
        self.objects = []               # every link object ever made (the "connection table")
        self.pair = None
        self.pairs = []
        self.step_no = 0
        self._orig_send = self.sim.chan.send
        self.sim.chan.send = self._send
        self._entered = False

    # --- context
    def __enter__(self):
        self._patch_b()
        self.sim.__enter__()
        self._entered = True
        return self

    def __exit__(self, *exc):
        if self._entered:
            self.sim.__exit__(*exc)
            self._unpatch_b()
        return False

    def _patch_b(self):
        """ Sim creates B as SimConn: create it with conn_cls (the same constructor arguments) """
        tss = self._tss
        world = self
        self._old_simconn = tss.SimConn
        cls = self.conn_cls

        def factory(*args, **kw):
            obj = cls(*args, **kw)
            world.objects.append(obj)
            return obj
        tss.SimConn = factory

    def _unpatch_b(self):
        self._tss.SimConn = self._old_simconn

    # --- channel
    def _drop(self, src, conf, n):
        if not self.port_on:
            return True
        return self.loss > 0 and self.rng.random() < self.loss

    def _send(self, tick, src, dst, frame):
        self._orig_send(tick, src, dst, frame)
        mon = self.sim.chan.log[-1][2]
        if self.pair is not None and not self.pair.tainted:
            for flag in RESET_FLAGS:
                if mon.startswith(flag):
                    self.pair.tainted = '%s from %s at tick %d' % (mon, src, tick)

    # --- helpers
    def _live(self, conn):
        return conn is not None and not conn.closed

    def _connected(self, conn):
        return self._live(conn) and conn.l3_state_id >= CONNECTED_FROM

    def _track_pair(self):
        a, b = self.sim.a, self.sim.b
        if self.pair is not None and (self.pair.a is not a or self.pair.b is not b):
            self.pair = None
        if self.pair is None and self._connected(a) and self._connected(b):
            self.pair = _Pair(a, b)
            self.pairs.append(self.pair)
            # carry-over: a side that still holds data of an earlier link (the peer reset the link by SABM while
            # this side was up: its queue goes on over the new link, AX25Conn keeps tx_raw) - no data check there
            for label, conn in (('A', a), ('B', b)):
                if conn.tx_raw or conn.tx_buf_unACK or conn.tx_buf_2send:
                    self.pair.tainted = 'carry-over: %s had %d bytes queued from an earlier link' % (label,
                                                                                                    len(conn.tx_raw))

    def tick(self, n=1):
        for _ in range(int(n)):
            self.sim.step()
            self._track_pair()

    # --- actions
    def apply(self, action):
        name, arg = action
        sim = self.sim
        a, b = sim.a, sim.b
        if name == 'connect':
            if not self._live(a):
                sim.a = self.conn_cls('MD1AAA', 'MD2BBB', incoming=False, n2=self.n2)
                self.objects.append(sim.a)
        elif name in ('send_a', 'send_b'):
            side = name[-1]
            pair = self.pair
            if pair is not None and not pair.tainted and self._connected(a) and self._connected(b):
                conn = a if side == 'a' else b
                data = _stream(side, len(pair.sent[side]), int(arg))
                pair.sent[side] += data
                conn.tx_raw += data
        elif name in ('rnr_a', 'unrnr_a', 'rnr_b', 'unrnr_b'):
            conn = a if name.endswith('a') else b
            if self._connected(conn):
                conn.set_RNR() if name.startswith('rnr') else conn.unset_RNR()
        elif name in ('disc_a', 'disc_b'):
            conn = a if name.endswith('a') else b
            if self._live(conn):
                conn.conn_disco()
        elif name == 'port_off':
            self.port_on = False
        elif name == 'port_on':
            self.port_on = True
        elif name == 'loss':
            self.loss = float(arg)
        elif name in ('param_a', 'param_b'):
            conn = a if name.endswith('a') else b
            if self._live(conn):
                what, value = arg
                if what == 'paclen':
                    conn.parm_PacLen = int(value)
                else:
                    conn.parm_MaxFrame = int(value)
        elif name == 'run':
            self.tick(arg)
            return
        else:
            raise ValueError('unknown action %r' % (name,))
        self.tick(1)

    # --- invariants
    def invariants(self):
        errors = []
        for label, conn in (('A', self.sim.a), ('B', self.sim.b)):
            if not self._live(conn):
                continue
            st = conn.l3_state_id
            if st not in self.valid_states:
                errors.append('%s: state %r unknown' % (label, st))
            modulo = 128 if getattr(conn, 'modulo', 8) == 128 else 8
            if not (0 <= conn.vs < modulo and 0 <= conn.vr < modulo):
                errors.append('%s: V(S) %r / V(R) %r out of modulo %d' % (label, conn.vs, conn.vr, modulo))
            if modulo == 8 and len(conn.tx_buf_unACK) > 7:
                errors.append('%s: %d unacknowledged frames (modulo 8: at most 7)' % (label, len(conn.tx_buf_unACK)))
            bad = [k for k in conn.tx_buf_unACK if not (isinstance(k, int) and 0 <= k < modulo)]
            if bad:
                errors.append('%s: unACK keys %r out of modulo' % (label, bad[:4]))
        for pair in self.pairs:
            if pair.tainted:
                continue
            for rx_side, tx_side in (('b', 'a'), ('a', 'b')):
                conn = pair.b if rx_side == 'b' else pair.a
                got = bytes(conn.rx_data[pair.rx0[rx_side]:])
                want = bytes(pair.sent[tx_side])
                if want[:len(got)] != got:
                    common = min(len(got), len(want))
                    i = next((j for j in range(common) if got[j] != want[j]), common)
                    errors.append('data %s->%s: %d bytes received, %d sent, first difference at byte %d'
                                  % (tx_side.upper(), rx_side.upper(), len(got), len(want), i))
        return errors

    def finish(self):
        """ errors of the end check: settle, everything delivered on an untouched link, then no corpse """
        errors = []
        self.port_on, self.loss = True, 0.0
        for conn in (self.sim.a, self.sim.b):
            if self._connected(conn):
                conn.unset_RNR()

        def settled():
            pair = self.pair
            if pair is None or pair.tainted:
                return True
            if not (self._connected(pair.a) and self._connected(pair.b)):
                return True
            done_b = len(pair.b.rx_data) - pair.rx0['b'] >= len(pair.sent['a'])
            done_a = len(pair.a.rx_data) - pair.rx0['a'] >= len(pair.sent['b'])
            return done_a and done_b and not pair.a.tx_buf_unACK and not pair.b.tx_buf_unACK
        def progress():
            pair = self.pair
            if pair is None:
                return None
            return (len(pair.b.rx_data), len(pair.a.rx_data), len(pair.a.tx_buf_unACK), len(pair.b.tx_buf_unACK),
                    pair.a.vs, pair.b.vs)
        # lang1 30.12. (seed 8833): a slow link (paclen 32, maxframe 1) delivers, only slowly - a failure is a link
        # that makes NO progress for SETTLE_TICKS, or one not done within SETTLE_MAX_TICKS
        idle, last, ticks = 0, progress(), 0
        while not settled() and idle < SETTLE_TICKS and ticks < SETTLE_MAX_TICKS:
            self.tick(1)
            ticks += 1
            errors.extend(self.invariants())
            if errors:
                return errors
            now = progress()
            idle = 0 if now != last else idle + 1
            last = now
        if not settled():
            pair = self.pair
            errors.append('not delivered after %d ticks on an untouched link: A->B %d/%d, B->A %d/%d, states %s/%s'
                          % (ticks, len(pair.b.rx_data) - pair.rx0['b'], len(pair.sent['a']),
                             len(pair.a.rx_data) - pair.rx0['a'], len(pair.sent['b']),
                             pair.a.l3_state_id, pair.b.l3_state_id))
            return errors
        for conn in (self.sim.a, self.sim.b):
            if self._live(conn):
                conn.conn_disco()
        for _ in range(END_TICKS):
            if not any(self._live(o) for o in (self.sim.a, self.sim.b)):
                break
            self.tick(1)
        left = ['%s state %s' % (o.my_call_str, o.l3_state_id) for o in (self.sim.a, self.sim.b) if self._live(o)]
        # older link objects (a B the simulation replaced): never closed and not in state 0 = still in the table
        left += ['old %s state %s' % (o.my_call_str, o.l3_state_id) for o in self.objects
                 if o is not self.sim.a and o is not self.sim.b and self._live(o) and o.l3_state_id != 0]
        if left:
            errors.append('corpse after DISC + %d ticks: %s' % (END_TICKS, ', '.join(left)))
        return errors


# ======================================================================================================== run / shrink
def run_sequence(seed, actions, world_factory=None, finish=True):
    """ -> None, or dict(step, error) of the first failed step (step len(actions) = the end check) """
    factory = world_factory or Ax25World
    world = factory(seed)
    with world:
        for i, action in enumerate(actions):
            try:
                world.apply(action)
                errors = world.invariants()
            except Exception as ex:      # noqa: BLE001 - an exception of the state machine is a failure, too
                errors = ['exception %s: %s [%s]' % (type(ex).__name__, ex,
                                                     traceback.format_exc().strip().splitlines()[-3].strip())]
            if errors:
                return dict(step=i, error=errors[0])
        if finish:
            try:
                errors = world.finish()
            except Exception as ex:      # noqa: BLE001
                errors = ['exception %s in the end check: %s' % (type(ex).__name__, ex)]
            if errors:
                return dict(step=len(actions), error=errors[0])
    return None


def _same(fail, other):
    """ the same failure: the same kind of message (text before the first ':' and its first word after) """
    if other is None:
        return False
    return fail['error'].split(':')[0] == other['error'].split(':')[0]


def shrink(seed, actions, fail, world_factory=None, max_tries=400, deadline_s=60.0):
    """ leave steps out (chunks, then single steps) while the same failure stays -> (actions, fail) """
    t0 = time.monotonic()
    in_steps = fail['step'] < len(actions)          # a failure of a step: the end check is not needed to see it
    cur = list(actions[:fail['step'] + 1]) if in_steps else list(actions)

    def trial_run(trial):
        return run_sequence(seed, trial, world_factory, finish=not in_steps)
    cur_fail = trial_run(cur) or fail
    tries = 0
    chunk = max(1, len(cur) // 2)
    while chunk >= 1 and tries < max_tries and time.monotonic() - t0 < deadline_s:
        i = 0
        changed = False
        while i < len(cur) and tries < max_tries and time.monotonic() - t0 < deadline_s:
            trial = cur[:i] + cur[i + chunk:]
            tries += 1
            got = trial_run(trial) if trial else None
            if _same(fail, got):
                cur, cur_fail, changed = trial, got, True
            else:
                i += chunk
        if not changed:
            chunk //= 2
    return cur, cur_fail


# ======================================================================================================== child
def _seq_child(conn, seed, steps, world_ref, mem_mb, quiet, do_shrink):
    child_setup(mem_mb, quiet)
    try:
        import cli  # noqa: F401  (import order of PoPT)
        factory = _resolve_world(world_ref)
        actions = generate(seed, steps)
        fail = run_sequence(seed, actions, factory)
        small = None
        if fail is not None and do_shrink:
            small, small_fail = shrink(seed, actions, fail, factory)
            small = (small, small_fail)
        conn.send(('ok', fail, small))
    except BaseException as ex:          # noqa: BLE001
        conn.send(('error', '%s: %s' % (type(ex).__name__, ex), traceback.format_exc()[-800:]))
    conn.close()


def preload(world_ref=None):
    """ fork: the imports (PoPT's AX.25 stack, seconds on a loaded host) once in the parent, every child has them """
    import cli  # noqa: F401  (import order of PoPT)
    from tests import test_ax25_l2_two_station_sim  # noqa: F401
    factory = _resolve_world(world_ref) or Ax25World
    import logging
    old = logging.root.manager.disable
    try:
        world = factory(0)
        with world:
            world.apply(('connect', None))
    finally:
        logging.disable(old)


def _resolve_world(ref):
    if ref is None:
        return None
    if callable(ref):
        return ref
    import importlib
    mod, _, attr = str(ref).partition(':')
    return getattr(importlib.import_module(mod), attr)


def run_campaign(seed, sequences, steps=40, world_ref=None, timeout_s=60.0, mem_mb=512, quiet=True,
                 do_shrink=True, max_fails=3, deadline_s=None, on_fail=None):
    """ sequences with the seeds seed, seed+1, ... each in its own child (RLIMIT_AS, timeout_s).
    -> list of dict(seed, step, error, actions, small, small_error) for every failure (kind 'fail'/'timeout'/
    'crash'/'error'). deadline_s: no new sequence after so many seconds; on_fail(rec) at once for each failure;
    the number of sequences run is in run_campaign.last_count """
    t0 = time.monotonic()
    run_campaign.last_count = 0
    ctx = _context()
    if ctx.get_start_method() == 'fork':
        preload(world_ref)
    out = []
    for k in range(int(sequences)):
        if deadline_s is not None and time.monotonic() - t0 > deadline_s:
            break
        run_campaign.last_count = k + 1
        s = int(seed) + k
        parent, child = ctx.Pipe(duplex=False)
        proc = ctx.Process(target=_seq_child, args=(child, s, steps, world_ref, mem_mb, quiet, do_shrink),
                           daemon=True)
        proc.start()
        child.close()
        rec = None
        try:
            if not parent.poll(timeout_s):
                rec = dict(kind='timeout', seed=s, step=None, error='no result in %.0f s' % timeout_s)
            else:
                try:
                    msg = parent.recv()
                except EOFError:
                    proc.join(5)
                    msg = ('crash', 'child died, exit code %s' % (proc.exitcode,), '')
                if msg[0] == 'ok':
                    fail, small = msg[1], msg[2]
                    if fail is not None:
                        rec = dict(kind='fail', seed=s, step=fail['step'], error=fail['error'],
                                   actions=generate(s, steps))
                        if small is not None:
                            rec['small'] = small[0]
                            rec['small_error'] = small[1]['error']
                else:
                    rec = dict(kind=msg[0], seed=s, step=None, error=msg[1], tb=msg[2])
        finally:
            parent.close()
            if proc.is_alive():
                proc.kill() if hasattr(proc, 'kill') else proc.terminate()
            proc.join(5)
        if rec is not None:
            out.append(rec)
            if on_fail is not None:
                on_fail(rec)
            if len(out) >= max_fails:
                break
    return out


run_campaign.last_count = 0


def describe(rec):
    lines = ['%s seed %s step %s: %s' % (rec['kind'], rec['seed'], rec.get('step'), rec['error'])]
    if 'small' in rec:
        lines.append('  shrunk to %d steps: %s' % (len(rec['small']), rec['small']))
        lines.append('  shrunk failure: %s' % rec['small_error'])
    lines.append('  repro: statefuzz.run_sequence(%s, statefuzz.generate(%s, %d))'
                 % (rec['seed'], rec['seed'], len(rec.get('actions') or ())))
    return '\n'.join(lines)


if __name__ == '__main__':      # python3 -m tests.bb_tools.statefuzz <seed> <sequences> [steps]
    args = [int(x) for x in sys.argv[1:]] or [83, 10]
    for r in run_campaign(args[0], args[1], *(args[2:3] or [40])):
        print(describe(r))
