"""
Fuzz frame for the parsers of PoPT (TESTWACHE R83, test tools only - no product code here).

    from tests.bb_tools.fuzz import Mutator, FuzzTarget, run_fuzz
    m = Mutator(seed=4711, seeds=[b'...'])
    data = m.case(17)                       # case 17 of seed 4711: the same bytes on every machine
    funds = run_fuzz('tests.bb_tools.fuzz_targets:AX25_FRAME', seed=4711, cases=200)

Mutator: per (seed, case number) its own random.Random('<seed>:<n>') - one case can be made again alone
(Mutator(seed, seeds).case(n)), without running the cases before it. Operations: bit flip, byte replace, cut
off, length +1/-1 (a byte +-1: length fields; one byte more / less at the end), field doubled (a slice of
1/2/7/21 bytes or any), control bytes / 0xFF / 0xC0 / 0xDB inserted, random bytes, splice of two seeds.

Runner: the cases run in a child process (fork on Linux, spawn elsewhere), many cases per child. In the child:
resource.setrlimit(RLIMIT_AS) (Linux/Mac; without 'resource' - Windows - skipped), logging off, stdout/stderr to
the null device. The child reports the start of every case to the parent; the parent waits at most timeout_s
per case. A fund is:
    crash      the child died (signal, os._exit, segfault) in that case        -> new child from the next case
    timeout    no answer within timeout_s                                       -> child killed, new child
    memory     MemoryError (RLIMIT_AS hit) - never on the allowed list
    rss        the resident size grew more than rss_grow_mb over the child's start (a leak across cases)
    exception  an exception that is not on the target's allowed list (with the core of the traceback)
Every fund carries target, seed, case, kind, the input (hex, cut) and a repro line.
"""
import importlib
import multiprocessing
import os
import random
import sys
import time
import traceback

ENV_SEEDS = 'POPT_FUNK_BB_SEEDS'
ENV_LONG = 'POPT_FUNK_BB_LONG'

SPECIAL = (0x00, 0x01, 0x03, 0x07, 0x08, 0x0A, 0x0D, 0x1B, 0x7F, 0x80, 0x9B, 0xC0, 0xC2, 0xDB, 0xDC, 0xDD, 0xFE,
           0xFF)
FIELD_LENS = (1, 2, 7, 21)
MAX_LEN = 8192
HEX_CUT = 96            # bytes of the input shown in a fund
SEED_FILE_MAX = 64 * 1024
SEED_FILES_MAX = 2000

KINDS = ('crash', 'timeout', 'memory', 'rss', 'exception')


# ======================================================================================================== mutator
class Mutator:
    OPS = ('bitflip', 'replace', 'truncate', 'len_plus', 'len_minus', 'grow', 'shrink', 'dup_field',
           'insert_special', 'random_bytes', 'splice')

    def __init__(self, seed, seeds, max_len=MAX_LEN, max_ops=4):
        self.seed = int(seed)
        self.seeds = [bytes(s) for s in (seeds or ())] or [b'']
        self.max_len = int(max_len)
        self.max_ops = max(1, int(max_ops))

    def rng(self, n):
        return random.Random('%d:%d' % (self.seed, int(n)))

    def case(self, n) -> bytes:
        """ the input of case n; case n < len(seeds) is seed n unchanged (the seeds themselves are run first) """
        return self.case_ops(n)[0]

    def case_ops(self, n):
        """ (bytes, [operation names]) of case n """
        n = int(n)
        if n < len(self.seeds):
            return self.seeds[n], ['seed']
        rng = self.rng(n)
        data = bytearray(rng.choice(self.seeds))
        ops = []
        for _ in range(rng.randint(1, self.max_ops)):
            op = rng.choice(self.OPS)
            data = self.apply(op, data, rng)
            ops.append(op)
        return bytes(data[:self.max_len]), ops

    def apply(self, op, data, rng):
        data = bytearray(data)
        size = len(data)
        if op == 'bitflip':
            if size:
                i = rng.randrange(size)
                data[i] ^= 1 << rng.randrange(8)
        elif op == 'replace':
            if size:
                data[rng.randrange(size)] = rng.choice((rng.randrange(256),) + SPECIAL)
        elif op == 'truncate':
            if size:
                del data[rng.randrange(size):]
        elif op == 'len_plus':
            if size:
                i = rng.randrange(size)
                data[i] = (data[i] + 1) & 0xFF
        elif op == 'len_minus':
            if size:
                i = rng.randrange(size)
                data[i] = (data[i] - 1) & 0xFF
        elif op == 'grow':
            data.append(rng.randrange(256))
        elif op == 'shrink':
            if size:
                del data[-1]
        elif op == 'dup_field':
            if size:
                ln = min(size, rng.choice(FIELD_LENS + (rng.randint(1, max(1, size)),)))
                i = rng.randrange(size - ln + 1)
                times = rng.choice((1, 1, 1, 2, 8))
                data[i:i] = data[i:i + ln] * times
        elif op == 'insert_special':
            i = rng.randrange(size + 1)
            data[i:i] = bytes(rng.choice(SPECIAL) for _ in range(rng.randint(1, 3)))
        elif op == 'random_bytes':
            i = rng.randrange(size + 1)
            ln = rng.randint(1, 32)
            if rng.random() < 0.5 and size:
                data[i:i + ln] = bytes(rng.randrange(256) for _ in range(ln))
            else:
                data[i:i] = bytes(rng.randrange(256) for _ in range(ln))
        elif op == 'splice':
            other = rng.choice(self.seeds)
            if other:
                cut = rng.randrange(size + 1)
                start = rng.randrange(len(other))
                data = data[:cut] + bytearray(other[start:])
        else:
            raise ValueError('unknown mutation %r' % (op,))
        return data


# ======================================================================================================== seeds
def seeds_from_env(target_name, env=None):
    """ seed frames of a target from the folder in POPT_FUNK_BB_SEEDS (never from the repo): files in
    <dir>/<target>/ or files <dir>/<target>*; '.hex' files are hex text (one frame per line). [] without the
    variable or without matching files. Corpus and captures stay outside the repo. """
    env = os.environ if env is None else env
    folder = env.get(ENV_SEEDS, '')
    if not folder or not os.path.isdir(folder):
        return []
    paths = []
    sub = os.path.join(folder, target_name)
    if os.path.isdir(sub):
        paths = [os.path.join(sub, f) for f in sorted(os.listdir(sub))]
    else:
        paths = [os.path.join(folder, f) for f in sorted(os.listdir(folder)) if f.startswith(target_name)]
    out = []
    for path in paths[:SEED_FILES_MAX]:
        if not os.path.isfile(path) or os.path.getsize(path) > SEED_FILE_MAX:
            continue
        with open(path, 'rb') as f:
            raw = f.read()
        if path.endswith('.hex'):
            for line in raw.decode('ascii', 'ignore').splitlines():
                line = ''.join(line.split())
                if line:
                    try:
                        out.append(bytes.fromhex(line))
                    except ValueError:
                        pass
        else:
            out.append(raw)
    return out


# ======================================================================================================== targets
class FuzzTarget:
    """ func(bytes) -> None. allowed: callable -> tuple of exception classes that count as a clean refusal
    (resolved in the child: the import of the product module happens there). seeds: callable -> [bytes].
    skip: callable -> '' or the reason why the target cannot run here (missing library). why: the reason of
    the allowed list (from the callers in the product code). """

    def __init__(self, name, func, seeds, allowed=None, skip=None, why=''):
        self.name = name
        self.func = func
        self._seeds = seeds
        self._allowed = allowed or (lambda: ())
        self._skip = skip or (lambda: '')
        self.why = why

    def allowed(self):
        return tuple(self._allowed())

    def seeds(self, env=None):
        return list(self._seeds()) + seeds_from_env(self.name, env)

    def skip_reason(self):
        try:
            return self._skip() or ''
        except Exception as ex:          # noqa: BLE001 - a broken probe is a reason, too
            return '%s: %s' % (type(ex).__name__, ex)

    def __repr__(self):
        return 'FuzzTarget(%s)' % self.name


def resolve(ref):
    """ 'module:ATTR' -> the FuzzTarget (or a FuzzTarget itself) """
    if isinstance(ref, FuzzTarget):
        return ref
    mod, _, attr = str(ref).partition(':')
    return getattr(importlib.import_module(mod), attr)


# ======================================================================================================== funds
class Fund(dict):
    """ one finding: target, seed, case, kind, input_hex, input_len, detail, tb (core of the traceback), repro """

    def __str__(self):
        return ('%(kind)s in %(target)s seed %(seed)s case %(case)s: %(detail)s | len %(input_len)s hex %(input_hex)s'
                % self)


def _hex(data):
    data = bytes(data)
    text = data[:HEX_CUT].hex()
    return text + ('...' if len(data) > HEX_CUT else '')


def make_fund(target, seed, case, kind, data, detail='', tb=''):
    return Fund(target=target, seed=seed, case=case, kind=kind, input_hex=_hex(data), input_len=len(data),
                detail=str(detail)[:300], tb=tb,
                repro="Mutator(%d, %s.seeds()).case(%d)" % (seed, target, case))


def tb_core(exc_tb, limit=4):
    """ the last frames of a traceback as 'file:line func' (product paths relative) """
    frames = traceback.extract_tb(exc_tb)[-limit:]
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    out = []
    for fr in frames:
        path = fr.filename
        if path.startswith(root):
            path = os.path.relpath(path, root)
        out.append('%s:%d %s' % (path, fr.lineno, fr.name))
    return ' <- '.join(reversed(out))


def signature(fund):
    """ for de-duplication: kind + exception type + innermost frame """
    return (fund['target'], fund['kind'], fund['detail'].split(':')[0], fund['tb'].split(' <- ')[0])


# ======================================================================================================== child
def _vm_bytes():
    try:
        with open('/proc/self/status') as f:
            for line in f:
                if line.startswith('VmSize:'):
                    return int(line.split()[1]) * 1024
    except OSError:
        pass
    return 0


def rss_bytes():
    """ current resident size (Linux /proc), else the peak (getrusage), else 0 """
    try:
        with open('/proc/self/statm') as f:
            return int(f.read().split()[1]) * os.sysconf('SC_PAGE_SIZE')
    except (OSError, ValueError, AttributeError, IndexError):
        pass
    try:
        import resource
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return peak if sys.platform == 'darwin' else peak * 1024
    except (ImportError, OSError, ValueError):
        return 0


def limit_memory(mem_mb):
    """ RLIMIT_AS = what the child has now + mem_mb. -> True if the limit is set (False: Windows, or the system
    refuses it - then only the RSS check guards) """
    if not mem_mb:
        return False
    try:
        import resource
    except ImportError:
        return False
    base = _vm_bytes()
    if not base:                        # macOS: no /proc; RLIMIT_AS is often not enforced there anyway
        return False
    want = base + int(mem_mb) * 1024 * 1024
    try:
        soft, hard = resource.getrlimit(resource.RLIMIT_AS)
        if hard != resource.RLIM_INFINITY:
            want = min(want, hard)
        resource.setrlimit(resource.RLIMIT_AS, (want, hard))
        return True
    except (ValueError, OSError):
        return False


def child_setup(mem_mb, quiet=True):
    import logging
    logging.disable(logging.CRITICAL)
    if quiet:
        try:
            null = os.open(os.devnull, os.O_WRONLY)
            os.dup2(null, 1)
            os.dup2(null, 2)
        except OSError:
            pass
    return limit_memory(mem_mb)


def _worker(conn, ref, seed, start, stop, mem_mb, rss_grow_mb, quiet, env_seeds):
    rlimit = child_setup(mem_mb, quiet)
    try:
        target = resolve(ref)
        allowed = target.allowed()
        seeds = target.seeds(env_seeds)
        mut = Mutator(seed, seeds)
        warmup(target, seeds)
    except BaseException as ex:          # noqa: BLE001 - the parent says what went wrong
        conn.send(('setup', '%s: %s' % (type(ex).__name__, ex), tb_core(sys.exc_info()[2], 6)))
        conn.close()
        return
    conn.send(('ready', rlimit))
    base = rss_bytes()
    grow = int(rss_grow_mb or 0) * 1024 * 1024
    for n in range(start, stop):
        data = mut.case(n)
        conn.send(('start', n))
        try:
            target.func(data)
        except allowed:
            pass
        except MemoryError:
            conn.send(('fund', n, 'memory', 'MemoryError', tb_core(sys.exc_info()[2])))
        except BaseException as ex:      # noqa: BLE001 - everything not allowed is a fund (also SystemExit)
            conn.send(('fund', n, 'exception', '%s: %s' % (type(ex).__name__, str(ex)[:200]),
                       tb_core(sys.exc_info()[2])))
        if grow:
            now = rss_bytes()
            if now - base > grow:
                conn.send(('fund', n, 'rss', 'RSS grew %d MB (limit %d MB)' % ((now - base) >> 20, rss_grow_mb), ''))
                conn.send(('stop', n))
                conn.close()
                return
    conn.send(('done', stop))
    conn.close()


def warmup(target, seeds):
    """ the first call imports the product modules (seconds on a loaded host): before the clock of the cases runs """
    try:
        target.func(seeds[0] if seeds else b'')
    except BaseException:                # noqa: BLE001 - the case itself runs again later and counts there
        pass


def _preload(target, env_seeds):
    """ fork: import and warm up in the parent once, every child inherits it """
    import logging
    old = logging.root.manager.disable
    logging.disable(logging.CRITICAL)
    try:
        warmup(target, target.seeds(env_seeds))
    finally:
        logging.disable(old)


def _context():
    method = 'fork' if sys.platform.startswith('linux') else 'spawn'
    return multiprocessing.get_context(method)


# ======================================================================================================== runner
class FuzzResult(object):
    def __init__(self, target, seed, cases):
        self.target, self.seed, self.cases = target, seed, cases
        self.funds = []
        self.seen = {}              # signature -> count
        self.children = 0
        self.rlimit = None
        self.elapsed = 0.0
        self.done = 0
        self.skipped = ''

    def add(self, fund, max_same):
        sig = signature(fund)
        self.seen[sig] = self.seen.get(sig, 0) + 1
        if self.seen[sig] <= max_same:
            self.funds.append(fund)

    def hits(self):
        return sum(self.seen.values())

    def hits_reached(self, max_hits):
        return max_hits is not None and self.hits() >= max_hits

    def summary(self):
        if self.skipped:
            return '%s: skipped (%s)' % (self.target, self.skipped)
        kinds = {}
        for f in self.funds:
            kinds[f['kind']] = kinds.get(f['kind'], 0) + 1
        return ('%s: %d cases, seed %d, %.2f s, %d children, rlimit %s, funds %d %s' %
                (self.target, self.done, self.seed, self.elapsed, self.children, self.rlimit,
                 len(self.funds), kinds or ''))


def run_fuzz(ref, seed, cases, start=0, timeout_s=2.0, mem_mb=256, rss_grow_mb=200, group=None,
             max_same=3, max_funds=50, quiet=True, deadline_s=None, env=None, max_hits=None,
             preload=True):
    """ run the cases [start, start+cases) of target ref (a FuzzTarget or 'module:ATTR') in child processes.
    group: cases per child (None: all; after crash/timeout/rss a new child goes on with the next case).
    max_same: funds of the same signature kept (the rest only counted in result.seen); max_hits: stop after so many
    funds in all (counted ones too); deadline_s: stop starting new children after so many seconds. -> FuzzResult """
    target = resolve(ref)
    res = FuzzResult(target.name, int(seed), int(cases))
    reason = target.skip_reason()
    if reason:
        res.skipped = reason
        return res
    env_seeds = dict(os.environ if env is None else env)
    env_seeds = {ENV_SEEDS: env_seeds.get(ENV_SEEDS, '')}
    ctx = _context()
    if preload and ctx.get_start_method() == 'fork':
        _preload(target, env_seeds)
    t0 = time.monotonic()
    stop_at = start + int(cases)
    n = start
    mut = None
    while n < stop_at and len(res.funds) < max_funds and not res.hits_reached(max_hits):
        if deadline_s is not None and time.monotonic() - t0 > deadline_s:
            break
        end = stop_at if not group else min(stop_at, n + int(group))
        parent, child = ctx.Pipe(duplex=False)
        proc = ctx.Process(target=_worker, args=(child, ref if isinstance(ref, str) else ref,
                                                 res.seed, n, end, mem_mb, rss_grow_mb, quiet, env_seeds),
                           daemon=True)
        proc.start()
        child.close()
        res.children += 1
        current = None
        ready_wait = max(30.0, timeout_s)
        try:
            if not parent.poll(ready_wait):
                raise RuntimeError('fuzz child of %s not ready in %.0f s' % (target.name, ready_wait))
            try:
                msg = parent.recv()
            except EOFError:
                raise RuntimeError('fuzz child of %s died before it was ready (exit %s)'
                                   % (target.name, proc.exitcode))
            if msg[0] == 'setup':
                raise RuntimeError('fuzz target %s cannot start: %s [%s]' % (target.name, msg[1], msg[2]))
            res.rlimit = msg[1]
            while True:
                if not parent.poll(timeout_s):
                    if current is None:
                        current = n
                    if mut is None:
                        mut = Mutator(res.seed, target.seeds(env_seeds))
                    res.add(make_fund(target.name, res.seed, current, 'timeout', mut.case(current),
                                      'no answer in %.2f s' % timeout_s), max_same)
                    n = current + 1
                    break
                try:
                    msg = parent.recv()
                except EOFError:
                    if current is None:
                        n = end
                        break
                    if mut is None:
                        mut = Mutator(res.seed, target.seeds(env_seeds))
                    proc.join(5)
                    res.add(make_fund(target.name, res.seed, current, 'crash', mut.case(current),
                                      'child died, exit code %s' % (proc.exitcode,)), max_same)
                    n = current + 1
                    break
                kind = msg[0]
                if kind == 'start':
                    current = msg[1]
                    res.done += 1
                elif kind == 'fund':
                    if mut is None:
                        mut = Mutator(res.seed, target.seeds(env_seeds))
                    res.add(make_fund(target.name, res.seed, msg[1], msg[2], mut.case(msg[1]), msg[3], msg[4]),
                            max_same)
                    if res.hits_reached(max_hits):
                        n = stop_at
                        break
                elif kind == 'stop':
                    n = msg[1] + 1
                    break
                elif kind == 'done':
                    n = msg[1]
                    break
        finally:
            parent.close()
            if proc.is_alive():
                proc.kill() if hasattr(proc, 'kill') else proc.terminate()
            proc.join(5)
    res.elapsed = time.monotonic() - t0
    return res


def long_run():
    return os.environ.get(ENV_LONG, '') == '1'
