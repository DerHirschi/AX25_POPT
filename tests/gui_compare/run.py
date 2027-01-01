"""
Starts the two processes of PRIO 176 (station.py, then remote.py once the station's port is there) in fresh work
folders and waits for both. run_pair(keys, mode) -> (base, out, rc_station, rc_remote); out holds the takes,
station.log and remote.log; base is the temporary folder (the caller removes it).
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(HERE)
RUN_S = 900
PORT_S = 120


def _link(src: str, dst: str):
    """ a symlink; where the system refuses one (Windows without the right: WinError 1314) a plain copy instead -
        never a junction or hard link, so removing the work folder cannot reach outside it (KOORDINATION 31.12.) """
    try:
        os.symlink(src, dst)
    except OSError:
        if os.path.isdir(src):
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns('__pycache__'))
        else:
            shutil.copy2(src, dst)


def _work_dir(base: str, name: str) -> str:
    """ a fresh PoPT folder: the code by link (or copy, _link), data/ new with help, image and sound only (no real
        data) """
    work = os.path.join(base, name)
    os.makedirs(os.path.join(work, 'data'))
    for entry in os.listdir(ROOT):
        if entry not in ('data', '.git') and not entry.startswith('.'):
            _link(os.path.join(ROOT, entry), os.path.join(work, entry))
    for sub in ('help', 'image', 'sound'):
        if os.path.isdir(os.path.join(ROOT, 'data', sub)):
            _link(os.path.join(ROOT, 'data', sub), os.path.join(work, 'data', sub))
    return work



class Pair:
    """ both processes in serve mode for a whole test class (KOORDINATION>TESTWACHE-132): ask(key) opens one
    window on both sides and returns (local take, remote take, seconds); stop() ends both """

    def __init__(self, line_s: float = 0.0, role: str = '', open_query: str = '', env: dict = None):
        self.base = tempfile.mkdtemp(prefix='gc176_')
        self.out = os.environ.get('GC_OUT') or os.path.join(self.base, 'out')
        os.makedirs(os.path.join(self.out, 'cmd'), exist_ok=True)
        self.env = dict(os.environ, GC_ROOT=ROOT, GC_OUT=self.out, GC_WINDOWS='', GC_SERVE='1', GC_MODE='windows',
                        GC_LINE_S=str(line_s), GC_SETTLE_MIN_S='4' if line_s else '1',
                        PYTHONDONTWRITEBYTECODE='1')
        if role:                # B32: the remote GUI logs in as operator / viewer (accounts.ROLE_CALLS)
            self.env['GC_ROLE'] = role
        if open_query:          # B32 SOLL counter check: station.py opens these queries for every role
            self.env['GC_OPEN_QUERY'] = open_query
        self.env.update(env or {})      # value comparison: GC_SEED=values, GC_BLOAT
        self.clear_net = bool(os.environ.get('GC_CLEAR_NET'))   # station.py: the listener as clear_net (N199)
        self.n = 0
        self.broken = ''
        self.procs = []
        self.rc = (None, None)

    def start(self):
        a = subprocess.Popen([sys.executable, os.path.join(HERE, 'gui_compare', 'station.py')],
                             cwd=_work_dir(self.base, 'a'), env=self.env,
                             stdout=open(os.path.join(self.out, 'station.log'), 'w'), stderr=subprocess.STDOUT)
        self.procs.append(a)
        end = time.monotonic() + PORT_S
        while not os.path.exists(os.path.join(self.out, 'port')):
            if a.poll() is not None or time.monotonic() > end:
                self.stop()
                raise AssertionError(f'station did not come up (rc {a.poll()}):\n' + self.log('station')[-3000:])
            time.sleep(0.2)
        self.procs.append(subprocess.Popen([sys.executable, os.path.join(HERE, 'gui_compare', 'remote.py')],
                                           cwd=_work_dir(self.base, 'b'), env=self.env,
                                           stdout=open(os.path.join(self.out, 'remote.log'), 'w'),
                                           stderr=subprocess.STDOUT))

    def log(self, side: str) -> str:
        try:
            with open(os.path.join(self.out, f'{side}.log'), errors='replace') as fh:
                return fh.read()
        except OSError:
            return ''

    def ask(self, key: str, budget: float = 60.0):
        """ (local, remote, seconds) of one window; a side that did not answer has {'rows': [], 'missing': True} """
        if self.broken:
            miss = {'rows': [], 'missing': True, 'errors': [f'not asked: {self.broken}']}
            return miss, miss, 0.0
        self.n += 1
        t0 = time.monotonic()
        tmp = os.path.join(self.out, 'cmd', f'{self.n}.tmp')
        with open(tmp, 'w') as fh:
            fh.write(key)
        os.replace(tmp, os.path.join(self.out, 'cmd', f'{self.n}.key'))
        done = [os.path.join(self.out, side, f'{self.n}.done') for side in ('local', 'remote')]
        while time.monotonic() - t0 < budget and not all(map(os.path.exists, done)):
            if any(p.poll() is not None for p in self.procs):
                break
            time.sleep(0.1)
        late = [side for side, path in zip(('local', 'remote'), done) if not os.path.exists(path)]
        if late:        # a side hangs or ended: the windows after this one are not asked (no 90 s each)
            self.broken = f"{'/'.join(late)} side stuck or gone at {key}"
        return load(self.out, 'local', key), load(self.out, 'remote', key), round(time.monotonic() - t0, 1)

    def stop(self):
        if self.procs and all(p.poll() is None for p in self.procs):
            self.n += 1
            with open(os.path.join(self.out, 'cmd', f'{self.n}.key'), 'w') as fh:
                fh.write('__quit__')
        rcs = []
        for p in self.procs:
            try:
                rcs.append(p.wait(30))
            except subprocess.TimeoutExpired:
                p.kill()
                rcs.append(p.wait(10))
        self.rc = tuple(rcs)
        return self.rc


def load(out: str, side: str, key: str) -> dict:
    import json
    path = os.path.join(out, side, key.replace(':', '_') + '.json')
    if not os.path.exists(path):
        return {'rows': [], 'missing': True}
    with open(path, encoding='utf-8') as fh:
        return json.load(fh)


def run_pair(keys, mode: str = 'windows', part: str = '', role: str = '', ways: str = ''):
    base = tempfile.mkdtemp(prefix='gc176_')
    keep = os.environ.get('GC_OUT')
    out = keep or os.path.join(base, 'out')
    os.makedirs(out, exist_ok=True)
    env = dict(os.environ, GC_ROOT=ROOT, GC_OUT=out, GC_WINDOWS=','.join(keys), GC_MODE=mode,
               GC_IFACE_PART=part, GC_ROLE=role, GC_IFACE_WAYS=ways,
               PYTHONDONTWRITEBYTECODE='1')
    procs = []
    try:
        a_log = open(os.path.join(out, 'station.log'), 'w')
        a = subprocess.Popen([sys.executable, os.path.join(HERE, 'gui_compare', 'station.py')],
                             cwd=_work_dir(base, 'a'), env=env, stdout=a_log, stderr=subprocess.STDOUT)
        procs.append(a)
        end = time.monotonic() + PORT_S
        while not os.path.exists(os.path.join(out, 'port')):
            if a.poll() is not None or time.monotonic() > end:
                raise AssertionError(f'station did not come up (rc {a.poll()}), see station.log:\n'
                                     + open(os.path.join(out, 'station.log')).read()[-3000:])
            time.sleep(0.2)
        b_log = open(os.path.join(out, 'remote.log'), 'w')
        b = subprocess.Popen([sys.executable, os.path.join(HERE, 'gui_compare', 'remote.py')],
                             cwd=_work_dir(base, 'b'), env=env, stdout=b_log, stderr=subprocess.STDOUT)
        procs.append(b)
        rc_remote = b.wait(RUN_S)
        if not os.path.exists(os.path.join(out, 'remote.done')):
            open(os.path.join(out, 'remote.done'), 'w').close()     # let the station go
        rc_station = a.wait(RUN_S)
    finally:
        for p in procs:
            if p.poll() is None:
                p.kill()
                p.wait(10)
    return base, out, rc_station, rc_remote
