"""
Deliberately broken fuzz targets: the counter checks (GEGENPROBE) of the fuzz runner (tests/test_tw_bb_tools_r83.py).
Each one has one fault the runner must find and report with seed and case:
    INDEX7    IndexError for an input of length 7 (ValueError is allowed: a clean refusal, never a fund)
    HANG_C0   endless loop when the input starts with 0xC0        -> timeout
    EAT_DB    allocates 2 GiB when the input starts with 0xDB     -> memory (RLIMIT_AS) / crash
    DIE_FF    os._exit(3) when the input starts with 0xFF         -> crash
    LEAK      keeps 4 MiB per case in a module list               -> rss
    CLEAN     never fails (only ValueError, allowed)              -> no fund
"""
import os

from tests.bb_tools.fuzz import FuzzTarget

_SEEDS = [b'\x00\x01\x02\x03\x04\x05', b'ABCDEFGH', b'\x10\x20\x30']
_KEEP = []


def _allowed():
    return (ValueError,)


def index7(data):
    if len(data) == 7:
        return data[len(data) + 3]
    if len(data) > 40:
        raise ValueError('too long (allowed)')


def hang_c0(data):
    if data[:1] == b'\xc0':
        while True:
            pass


def eat_db(data):
    if data[:1] == b'\xdb':
        block = bytearray(2 * 1024 * 1024 * 1024)
        block[-1] = 1


def die_ff(data):
    if data[:1] == b'\xff':
        os._exit(3)


def leak(data):
    _KEEP.append(bytearray(os.urandom(16)) * (256 * 1024))


def clean(data):
    if len(data) % 2:
        raise ValueError('odd (allowed)')


def _seeds_with(first):
    return lambda: _SEEDS + [first + b'tail']


INDEX7 = FuzzTarget('broken_index7', index7, lambda: list(_SEEDS), _allowed)
HANG_C0 = FuzzTarget('broken_hang_c0', hang_c0, _seeds_with(b'\xc0'), _allowed)
EAT_DB = FuzzTarget('broken_eat_db', eat_db, _seeds_with(b'\xdb'), _allowed)
DIE_FF = FuzzTarget('broken_die_ff', die_ff, _seeds_with(b'\xff'), _allowed)
LEAK = FuzzTarget('broken_leak', leak, lambda: list(_SEEDS), _allowed)
CLEAN = FuzzTarget('broken_clean', clean, lambda: list(_SEEDS), _allowed)


# ======================================================================================================== statefuzz
_BROKEN_CONN = []


def _dup_after_busy_cls():
    """ a station stub with one fault: once the world marked it (after the action unrnr_b, see broken_world),
    every received I frame is delivered with its first byte doubled - the data invariant of statefuzz must catch
    it, and the shrunk sequence must keep unrnr_b and a send_a """
    if not _BROKEN_CONN:
        from tests.test_ax25_l2_two_station_sim import SimConn

        class DupAfterBusy(SimConn):
            fault = False

            def _process_recv_data(self, data):
                if self.fault and data:
                    data = bytearray(data[:1]) + bytearray(data)
                return SimConn._process_recv_data(self, data)
        _BROKEN_CONN.append(DupAfterBusy)
    return _BROKEN_CONN[0]


def broken_world(seed):
    from tests.bb_tools.statefuzz import Ax25World

    class MarkingWorld(Ax25World):
        def apply(self, action):
            if action[0] == 'unrnr_b' and self._connected(self.sim.b):
                self.sim.b.fault = True
            return Ax25World.apply(self, action)
    return MarkingWorld(seed, conn_cls=_dup_after_busy_cls())


def bad_invariant_world(seed):
    """ a broken invariant: 'A never sends more than 200 bytes' (wrong on purpose) """
    from tests.bb_tools.statefuzz import Ax25World

    class BadInvariant(Ax25World):
        def invariants(self):
            errors = Ax25World.invariants(self)
            sent = sum(len(p.sent['a']) for p in self.pairs)
            if sent > 200:
                errors.append('bad invariant: A sent %d bytes' % sent)
            return errors
    return BadInvariant(seed)


def frozen_world(seed):
    """ a link that makes no progress at the end check (the channel stands still once finish() starts): it must
        stay red as 'not delivered' after SETTLE_TICKS idle ticks, not wait for SETTLE_MAX_TICKS """
    from tests.bb_tools.statefuzz import Ax25World

    class Frozen(Ax25World):
        frozen = False

        def finish(self):
            self.frozen = True
            return Ax25World.finish(self)

        def tick(self, n=1):
            if not self.frozen:
                Ax25World.tick(self, n)
    return Frozen(seed)

