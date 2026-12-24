"""KISS TCP port against a real Dire Wolf, long run (R42 U2c, with DEV-Direwolf). Not a unit test.

Run it in the root of a scratch copy (it writes only to a temp folder and to SOAK_OUT):
    SOAK_MIN=60 python3 tests/soak/kiss_direwolf_longrun.py

What runs is PoPT's own code, only the port manager and the GUI are left out:
  - core/ext_process ExtProcessManager with its supervisor starts and watches two Dire Wolf instances
    (dw1, dw2; built like the Dire Wolf profile does: new_instance_cfg / build_spec, '-d o' on).
    No radio: 'ADEVICE null null' (sends into nothing at real speed, hears nothing), no PTT device, no beacon.
  - core/ext_process PortRelinker: instance RUNNING again -> port.reconnect_now()
  - a real KissTCP port with its own port thread (port_tasker), parm_tx_confirm 'ptt', bound to dw1 or dw2.
  - a sender puts a UI frame every SEND_S into the port's UI buffer, each with tx_conn set like
    _tx_connection_buf does, so on_frame_transmitted() comes back to a fake link (one per port object).

Events, one every EVENT_S (or a random time between SOAK_EVENT_S and SOAK_EVENT_MAX_S), in turn:
  kill      SIGKILL to the bound Dire Wolf (crash): supervisor restart, relinker, port reconnect
  term      SIGTERM to the bound Dire Wolf from outside (e.g. 'pkill direwolf'), not through PoPT (R44)
  restart   manager.restart() of the bound instance (stop + start by PoPT)
  port      port restart: close the port object, a new one with the same config (reinit_port)
  switch    instance change: new port object bound to the other instance (what 'reopen' + reinit does)
  live      a live KISS parameter change (reconfigure -> 'live', TXD 30 <-> 25)

Checks (lines 'SOAK ...', 'FINDING ...' on stdout; full logs in SOAK_OUT):
  - every frame written with a frame_id gets exactly one answer ('ptt' or 'none'), none twice, none missing
  - 'ptt' answers: t_end after the frame was queued, latency within limits
  - after each event: port runs again within RECOVER_S, new frames get 'ptt' again
  - log listeners at the manager = number of ports (no leak), KISS TCP connections to Dire Wolf = 1
  - threads and open files of this process do not grow from event to event
  - memory (VmRSS) of this process and of the Dire Wolf instances is logged after each event (R44)
  - after each event: exactly one KISS TCP connection to the bound instance, none to the other (R44)
  - WARNING/ERROR lines of PoPT are counted and listed
  - the matcher's counters per port object and instance; stats['stray'] (PTT 0 without PTT 1, [kL] outside a
    transmission) must stay 0 (DEV-Direwolf), except up to MaxFrame per port restart on the same instance:
    a frame still in the air at close ends after the new port object registered (U2c run 2)
Calls MD<n>xxx only, loopback only.
"""
import collections
import json
import logging
import os
import random
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import tracemalloc
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.getcwd())
import cli  # noqa: E402,F401  (import order: avoids circular imports)
from ax25.ax25_l2.ax25dec_enc import AX25Frame                     # noqa: E402
from ax25.ax25_ports import ax25Port as port_mod                   # noqa: E402
from ax25.ax25_ports.ax25Port_KISS import KissTCP                  # noqa: E402
from cfg.default_config import getNew_port_cfg, port_type_defaults  # noqa: E402
from core.ext_process import direwolf as dw_profile                # noqa: E402
from core.ext_process.manager import ExtProcessManager                 # noqa: E402
from core.ext_process.port_relink import PortRelinker             # noqa: E402

HOST = '127.0.0.1'
DIREWOLF = '/usr/bin/direwolf'
MINUTES = float(os.environ.get('SOAK_MIN', '60'))
TRACEMALLOC = os.environ.get('SOAK_TRACEMALLOC', '') == '1'    # top memory growth by line
EVENT_S = float(os.environ.get('SOAK_EVENT_S', '120'))
EVENT_MAX_S = max(EVENT_S, float(os.environ.get('SOAK_EVENT_MAX_S', '0') or 0))     # R44: 5..15 min
SEND_S = float(os.environ.get('SOAK_SEND_S', '1.0'))
RECOVER_S = float(os.environ.get('SOAK_RECOVER_S', '45'))
ANSWER_S = 30.0         # a frame older than this without an answer counts as missing
OUT = os.environ.get('SOAK_OUT', os.path.join(os.getcwd(), 'soak_out'))
EVENTS = tuple(os.environ.get('SOAK_EVENTS', 'kill,restart,port,switch,live').split(','))
CALL = 'MD1DW'


def out(line: str):
    print(f"{time.strftime('%H:%M:%S')} {line}", flush=True)


# ------------------------------------------------------------------ Dire Wolf instances
def free_port() -> int:
    for _ in range(200):
        port = random.randint(20000, 40000)     # Dire Wolf takes 1024..49151 only
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.bind((HOST, port))
            return port
        except OSError:
            continue
        finally:
            s.close()
    raise RuntimeError('no free port')


def make_instance(manager, name: str, base: str) -> int:
    kiss_port = free_port()
    folder = os.path.join(base, name)
    os.makedirs(folder)
    conf = os.path.join(folder, 'dw.conf')
    with open(conf, 'w') as f:
        f.write('# soak: no radio, no PTT device, no beacon, no IGate\n'
                'ADEVICE null null\nACHANNELS 1\nCHANNEL 0\n'
                f'MYCALL {CALL}\nMODEM 1200\nAGWPORT 0\nKISSPORT 0\nKISSPORT {kiss_port}\n')
    cfg = dw_profile.new_instance_cfg(name=name, exe=DIREWOLF, conf=conf, kiss_port=kiss_port, tx_confirm=True)
    manager.add_instance(dw_profile.build_spec(cfg))
    return kiss_port


# ------------------------------------------------------------------ links (fake), frames
class SoakConn:
    """ a link as far as the port's TX confirmation uses it """
    modulo = 8

    def __init__(self, gen: int):
        self.gen = gen
        self.lock = threading.Lock()
        self.answers = collections.defaultdict(list)    # frame_id -> [(t_end, source, wall time)]

    def on_frame_transmitted(self, frame_id, t_end, source):
        with self.lock:
            self.answers[frame_id].append((t_end, source, time.time()))


def ui_frame(n: int):
    f = AX25Frame()
    f.from_call.call = CALL
    f.to_call.call = 'MD9SOK'
    f.ctl_byte.cmd = True
    f.ctl_byte.UIcByte()
    f.pid_byte.text()
    f.payload = f'soak {n:06d} '.encode() + bytes(random.randint(0, 80))
    f.encode_ax25frame()
    return f


class SoakHandler:
    """ the PoPT core as far as a port uses it here: monitor and the rest are no-ops (named once in the log) """
    is_running = True
    get_MH = None

    def __init__(self, manager):
        self._manager = manager
        self.port_manager = SimpleNamespace(rx_echo={}, rx_echo_on=False)
        self.touched = set()

    def get_ext_process(self):
        return self._manager

    def update_monitor(self, *args, **kw):
        pass

    def __getattr__(self, name):
        if name.startswith('__'):
            raise AttributeError(name)
        touched = self.__dict__.setdefault('touched', set())
        if name not in touched:
            touched.add(name)
            out(f"SOAK handler.{name} used (no-op)")
        return lambda *args, **kw: None


class LogCollect(logging.Handler):
    def __init__(self):
        super().__init__(logging.WARNING)
        self.lines = collections.Counter()

    def emit(self, record):
        msg = record.getMessage()
        key = f"{record.levelname} {record.module}:{record.lineno} {msg[:160]}"
        self.lines[key] += 1


# ------------------------------------------------------------------ the run
class Soak:
    def __init__(self):
        os.makedirs(OUT, exist_ok=True)
        self.base = tempfile.mkdtemp(prefix='dw_conf_', dir=OUT)     # removed at the end
        self.findings = []
        self.events = []
        self.frames = []            # (gen, frame, t_put wall)
        self.conns = {}             # gen -> SoakConn
        self.txc_stats = {}         # gen -> (instance, tracker.stats) of the port object (DIREWOLF>TNC-35: 'stray')
        self.reopen_gens = set()    # port objects opened right after a port object on the same instance
        self.last_inst = None       # instance of the last closed port object
        self.port = None
        self.gen = 0
        self.cfg = None
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.dw_log = open(os.path.join(OUT, 'direwolf.log'), 'w')
        self.manager = ExtProcessManager()
        self.manager.add_log_listener(self._dw_line)
        self.kiss = {'dw1': make_instance(self.manager, 'dw1', self.base),
                     'dw2': make_instance(self.manager, 'dw2', self.base)}
        self.relinker = PortRelinker(self.manager, reinit_port=self._reinit_from_relinker,
                                     port_ids_for=self._ports_of, get_port=lambda _pid: self.port)

    # -- Dire Wolf log (the 'Mitschnitt' of the instances)
    def _dw_line(self, name, line):
        self.dw_log.write(f"{time.time():.3f} {name} {line}\n")

    def _ports_of(self, name):
        return [1] if self.cfg and self.cfg.get('parm_ext_instance') == name else []

    def _reinit_from_relinker(self, port_id):
        self.finding('relink', f'relinker fell back to reinit_port({port_id}) (reconnect_now False)')

    def finding(self, key, text):
        self.findings.append((time.time(), key, text))
        out(f"FINDING {key}: {text}")

    # -- port
    def port_cfg(self, instance: str, txd: int = 30) -> dict:
        """ a new KISSTCP port as the GUI makes it (factory values of the type: no TNC init text, LOGS>TNC-7) """
        cfg = getNew_port_cfg()
        cfg.update(port_type_defaults('KISSTCP'))
        cfg.update(self._soak_cfg(instance, txd))
        return cfg

    def _soak_cfg(self, instance: str, txd: int) -> dict:
        return dict(parm_PortNr=1, parm_PortName='SOAK', parm_PortTyp='KISSTCP',
                    parm_PortParm=(HOST, self.kiss[instance]), parm_kiss_is_on=True, parm_set_kiss_param=True,
                    parm_kiss_TXD=txd, parm_kiss_Pers=255, parm_kiss_Slot=0, parm_kiss_Tail=3,
                    parm_kiss_F_Duplex=0, parm_kiss_channel=0, parm_MaxFrame=2, parm_dev_reconnect=True,
                    parm_tx_confirm='ptt', parm_ext_instance=instance)

    def open_port(self, instance: str):
        self.cfg = self.port_cfg(instance)
        port = KissTCP(1, SoakHandler(self.manager))
        with self.lock:
            self.gen += 1
            self.conns[self.gen] = SoakConn(self.gen)
            self.port = port
            if instance == self.last_inst:
                self.reopen_gens.add(self.gen)
        th = threading.Thread(target=port.port_tasker, name=f'soak-port-{self.gen}', daemon=True)
        th.start()
        port.soak_thread = th
        port.soak_gen = self.gen
        port.soak_inst = instance
        return port

    def close_port(self):
        """ as PortManager.close_port: close(), wait for ende """
        with self.lock:
            port, self.port = self.port, None
        if port is None:
            return
        self.note_txc(port)
        self.last_inst = port.soak_inst
        port.close()
        end = time.monotonic() + 10
        while not port.ende and time.monotonic() < end:
            time.sleep(0.2)
            port.close()
        if not port.ende:
            self.finding('close', 'port did not end within 10 s')
        port.soak_thread.join(5)

    def note_txc(self, port=None):
        """ the matcher's counters of a port object; the tracker lives as long as the port object """
        port = port if port is not None else self.port
        tracker = getattr(port, '_txc', None)
        if tracker is not None:
            self.txc_stats[getattr(port, 'soak_gen', self.gen)] = (port.soak_inst, dict(getattr(tracker, 'stats', {})))

    def stray_by_instance(self) -> dict:
        res = {}
        for inst, stats in self.txc_stats.values():
            res[inst] = res.get(inst, 0) + int(stats.get('stray', 0))
        return res

    def stray_unexplained(self) -> dict:
        """ stray lines not explained by a port restart on the same instance.
        A frame still in the air when the old port object closes gets its PTT lines after the new port object
        registered on the instance: the new matcher waits for nothing and counts them as stray (up to
        MaxFrame frames per restart). Everything else is a finding. """
        res = {}
        for gen, (inst, stats) in self.txc_stats.items():
            n = int(stats.get('stray', 0))
            if gen in self.reopen_gens:
                n = max(0, n - int(self.cfg.get('parm_MaxFrame', 2)))
            if n:
                res[inst] = res.get(inst, 0) + n
        return res

    # -- sender
    def sender(self):
        n = 0
        while not self.stop.wait(SEND_S):
            with self.lock:
                port, gen = self.port, self.gen
            if port is None or not port.device_is_running:
                continue
            n += 1
            frame = ui_frame(n)
            frame.tx_conn = self.conns[gen]
            with self.lock:
                self.frames.append((gen, frame, time.time()))
            port._unProto_buf.buffer_write(frame)
            if n % 60 == 0:
                self.slim()

    def slim(self):
        """ keep only the frame id of written frames: a kept AX25Frame costs ~4 kB, which looked like a PoPT leak """
        with self.lock:
            for i, (gen, frame, t_put) in enumerate(self.frames):
                if isinstance(frame, AX25Frame) and getattr(frame, 'tx_frame_id', 'unwritten') != 'unwritten':
                    self.frames[i] = (gen, SimpleNamespace(tx_frame_id=frame.tx_frame_id), t_put)

    # -- accounting
    def account(self, final=False):
        now = time.time()
        stat = collections.Counter()
        lat = []
        self.slim()
        with self.lock:
            frames = list(self.frames)
        for gen, frame, t_put in frames:
            fid = getattr(frame, 'tx_frame_id', 'unwritten')
            if fid == 'unwritten':
                stat['not_written'] += 1    # still queued, or dropped (device restarting)
                continue
            if fid is None:
                stat['no_id'] += 1          # written, no confirmation asked (tracker off/full)
                continue
            answers = self.conns[gen].answers.get(fid, [])
            if len(answers) > 1:
                stat['twice'] += 1
                if not getattr(frame, 'soak_twice', False):
                    frame.soak_twice = True
                    self.finding('twice', f'gen {gen} id {fid}: {answers}')
            if not answers:
                if now - t_put > ANSWER_S or final:
                    stat['missing'] += 1
                    if not getattr(frame, 'soak_missing', False):
                        frame.soak_missing = True
                        self.finding('missing', f'gen {gen} id {fid}: no answer after {now - t_put:.0f} s')
                else:
                    stat['open'] += 1
                continue
            t_end, source, _t_rx = answers[0]
            stat[source] += 1
            if source == 'ptt':
                d = t_end - t_put
                lat.append(d)
                if d < 0 or d > 20:
                    stat['ptt_odd'] += 1
                    if not getattr(frame, 'soak_odd', False):
                        frame.soak_odd = True
                        self.finding('t_end', f'gen {gen} id {fid}: t_end {d:+.2f} s after queueing')
        lat.sort()
        q = (lambda p: f"{lat[min(len(lat) - 1, int(p * len(lat)))]:.2f}") if lat else (lambda p: '-')
        return stat, f"lat p50={q(0.5)} p95={q(0.95)} max={q(1.0)}"

    def kiss_conns(self) -> dict:
        """ established TCP connections from here to each Dire Wolf """
        res = {}
        try:
            text = subprocess.run(['ss', '-tnH', 'state', 'established'], stdout=subprocess.PIPE,
                                  universal_newlines=True, timeout=5).stdout
        except Exception:
            return res
        for name, kp in self.kiss.items():
            res[name] = sum(1 for line in text.splitlines() if line.split()[-1:] == [f'{HOST}:{kp}'])
        return res

    @staticmethod
    def rss_kb(pid='self'):
        try:
            with open(f'/proc/{pid}/status') as f:
                for line in f:
                    if line.startswith('VmRSS:'):
                        return int(line.split()[1])
        except (OSError, ValueError):
            pass
        return None

    def dw_rss(self) -> dict:
        res = {}
        for name in self.kiss:
            inst = self.manager.get_instance(name)
            pid = inst.get_pid() if inst is not None else None
            res[name] = self.rss_kb(pid) if pid else None
        return res

    def health(self, tag, check_conns=False):
        stat, lat = self.account()
        port = self.port
        listeners = len(self.manager._log_listeners) - 1        # one is this soak's own logger
        fds = len(os.listdir('/proc/self/fd'))
        threads = threading.active_count()
        states = {s['name']: s['state'] for s in self.manager.snapshot()}
        rss = self.rss_kb()
        dw_rss = self.dw_rss()
        kiss = self.kiss_conns()
        self.note_txc(port)
        txc = self.txc_stats.get(getattr(port, 'soak_gen', None), ('', {}))[1]
        line = (f"SOAK {tag} gen={self.gen} inst={self.cfg.get('parm_ext_instance')} "
                f"run={getattr(port, 'device_is_running', None)} state={getattr(port, '_device_state', None)!r} "
                f"txc={'on' if getattr(port, '_txc', None) is not None else 'off'} listeners={listeners} "
                f"kiss={kiss} dw={states} fds={fds} threads={threads} rss_kb={rss} dw_rss_kb={dw_rss} "
                f"{dict(stat)} {lat} txc_stats={txc} stray={self.stray_by_instance()}")
        out(line)
        self.trace_top(tag)
        if listeners != 1:
            self.finding('listeners', f'{tag}: {listeners} log listeners for one port')
        bound = self.cfg.get('parm_ext_instance') if self.cfg else None
        if check_conns and kiss and bound in kiss:
            want = {name: int(name == bound) for name in kiss}
            if kiss != want:
                self.finding('conns', f'{tag}: KISS connections {kiss}, expected {want}')
        return dict(listeners=listeners, fds=fds, threads=threads, rss=rss, dw_rss=dw_rss, kiss=kiss,
                    names=sorted(t.name for t in threading.enumerate()))

    def trace_top(self, tag, n=12):
        """ with SOAK_TRACEMALLOC=1: the lines whose live memory grew most since the first health check """
        if not TRACEMALLOC:
            return
        snap = tracemalloc.take_snapshot().filter_traces((tracemalloc.Filter(False, tracemalloc.__file__),))
        if getattr(self, '_snap0', None) is None:
            self._snap0 = snap
            return
        for st in snap.compare_to(self._snap0, 'lineno')[:n]:
            out(f"TRACE {tag} {st.size_diff // 1024:+d} kB {st.count_diff:+d} blk {st.traceback}")

    def wait_recovered(self, tag, t0):
        """ port runs, txc on, and a frame queued after t0 got 'ptt' """
        end = time.monotonic() + RECOVER_S
        while time.monotonic() < end and not self.stop.is_set():
            with self.lock:
                gen = self.gen
                fresh = [(g, f) for g, f, t in self.frames if t > t0 and g == gen]
            conn = self.conns[gen]
            for _g, frame in fresh:
                fid = getattr(frame, 'tx_frame_id', None)
                ans = conn.answers.get(fid) if fid is not None else None
                if ans and ans[0][1] == 'ptt':
                    return time.time() - t0
            time.sleep(0.2)
        self.finding('recover', f'{tag}: no ptt answer within {RECOVER_S:.0f} s after the event')
        return None

    # -- events
    def ev_kill(self):
        name = self.cfg['parm_ext_instance']
        pid = self.manager.get_instance(name).get_pid()
        os.kill(pid, signal.SIGKILL)
        return f'SIGKILL {name} pid {pid}'

    def ev_term(self):
        name = self.cfg['parm_ext_instance']
        pid = self.manager.get_instance(name).get_pid()
        os.kill(pid, signal.SIGTERM)
        return f'SIGTERM {name} pid {pid}'

    def ev_restart(self):
        name = self.cfg['parm_ext_instance']
        res = self.manager.restart(name)
        return f'restart {name}: {res}'

    def ev_port(self):
        inst = self.cfg['parm_ext_instance']
        self.close_port()
        self.open_port(inst)
        return f'port restart on {inst}'

    def ev_switch(self):
        old = self.cfg['parm_ext_instance']
        new = 'dw2' if old == 'dw1' else 'dw1'
        self.close_port()
        self.open_port(new)
        return f'instance {old} -> {new}'

    def ev_live(self):
        new = dict(self.cfg)
        new['parm_kiss_TXD'] = 25 if self.cfg.get('parm_kiss_TXD') == 30 else 30
        res = self.port.reconfigure(new)
        if res != 'live':
            self.finding('live', f'reconfigure answered {res!r}')
        else:
            self.cfg = new
        return f"TXD -> {new['parm_kiss_TXD']}: {res}"

    # -- main
    def run(self):
        logger = logging.getLogger('PoPT')
        collect = LogCollect()
        logger.addHandler(collect)
        fh = logging.FileHandler(os.path.join(OUT, 'popt.log'))
        fh.setLevel(logging.DEBUG)
        fh.setFormatter(logging.Formatter('%(asctime)s %(levelname)s [%(threadName)s] %(module)s:%(lineno)d: %(message)s'))
        logger.addHandler(fh)
        logger.setLevel(logging.DEBUG)
        self.manager.start('dw1')
        self.manager.start('dw2')
        self.manager.start_supervisor()
        for name in ('dw1', 'dw2'):
            if not self.manager.wait_ready(name, 20):
                raise RuntimeError(f'{name} not ready: {self.manager.get_log(name, 10)}')
        self.relinker.start()
        # the port reads its config at init and again at a device reopen: always the current one
        cfg_patch = mock.patch.object(port_mod, 'POPT_CFG',
                                      SimpleNamespace(get_port_CFG_fm_id=lambda _p: dict(self.cfg)))
        cfg_patch.start()
        self.open_port('dw1')
        sender = threading.Thread(target=self.sender, name='soak-sender', daemon=True)
        sender.start()
        if TRACEMALLOC:
            tracemalloc.start(1)
        t_start = time.time()
        first = None
        out(f"SOAK start {MINUTES:g} min, event every {EVENT_S:g} s, frame every {SEND_S:g} s, out {OUT}")
        time.sleep(min(30.0, EVENT_S / 2))
        base = self.health('start')
        i = 0
        try:
            while time.time() - t_start < MINUTES * 60:
                ev = EVENTS[i % len(EVENTS)]
                i += 1
                t0 = time.time()
                try:
                    what = getattr(self, f'ev_{ev}')()
                except Exception as ex:
                    what = f'failed: {ex!r}'
                    self.finding('event', f'{ev}: {ex!r}')
                out(f"EVENT {i} {ev}: {what}")
                rec = self.wait_recovered(ev, t0)
                bound = self.cfg['parm_ext_instance']
                state = self.manager.get_instance(bound).snapshot().get('state')
                manual = False
                if rec is None and state not in ('running', 'starting', 'crashed'):
                    # not back on its own: start it by hand so the run goes on, counted as a finding
                    manual = True
                    self.finding('manual', f'{ev}: {bound} stayed {state!r}, started by hand')
                    self.manager.start(bound)
                    rec2 = self.wait_recovered(f'{ev}-manual', time.time())
                    out(f"EVENT {i} {ev}: {bound} was {state!r}, by hand back after {rec2} s")
                self.events.append(dict(n=i, ev=ev, what=what, recover_s=rec, state=state, manual=manual))
                out(f"EVENT {i} {ev}: recovered after {rec if rec is None else round(rec, 1)} s")
                h = self.health(f'after-{i}-{ev}', check_conns=True)
                self.events[-1].update(rss=h['rss'], dw_rss=h['dw_rss'], threads=h['threads'], fds=h['fds'],
                                       kiss=h['kiss'])
                if first is None:
                    first = h
                wait_s = random.uniform(EVENT_S, EVENT_MAX_S) if EVENT_MAX_S > EVENT_S else EVENT_S
                rest = min(wait_s - (time.time() - t0), t_start + MINUTES * 60 - time.time())    # end on time
                if rest > 0:
                    self.stop.wait(rest)
        finally:
            self.stop.set()
            sender.join(5)
            time.sleep(ANSWER_S)            # the last frames are answered or count as missing
            stat, lat = self.account(final=True)
            last = self.health('end')
            if first and last['fds'] > first['fds'] + 5:
                self.finding('fds', f"open files {first['fds']} -> {last['fds']}")
            if any(self.stray_by_instance().values()):
                out(f"SOAK stray per instance {self.stray_by_instance()}, after port restart on the same instance "
                    f"(frame in the air at close): gens {sorted(self.reopen_gens)}")
            if any(self.stray_unexplained().values()):
                self.finding('stray', f'matcher stats stray not explained by a port restart '
                                      f'{self.stray_unexplained()} (expected 0)')
            if first and last['threads'] > first['threads'] + 2:
                self.finding('threads', f"threads {first['threads']} -> {last['threads']}: "
                                        f"new {sorted(set(last['names']) - set(first['names']))}")
            if first and first['rss'] and last['rss'] and last['rss'] > first['rss'] + 30000:
                self.finding('rss', f"VmRSS {first['rss']} -> {last['rss']} kB")
            self.close_port()
            self.relinker.stop()
            self.manager.shutdown(timeout=10)
            logger.removeHandler(collect)
            logger.removeHandler(fh)
            self.dw_log.close()
            shutil.rmtree(self.base, ignore_errors=True)
            cfg_patch.stop()
            summary = dict(minutes=round((time.time() - t_start) / 60, 1), stat=dict(stat), latency=lat,
                           base=base, first=first, end=last, events=self.events, findings=self.findings,
                           txc_stats=self.txc_stats, stray=self.stray_by_instance(),
                           log_warnings=collect.lines.most_common())
            with open(os.path.join(OUT, 'summary.json'), 'w') as f:
                json.dump(summary, f, indent=1, default=str)
            out(f"SOAK end {summary['minutes']} min {dict(stat)} {lat}")
            for key, cnt in collect.lines.most_common(30):
                out(f"LOG {cnt}x {key}")
            out(f"SOAK findings={len(self.findings)}")


if __name__ == '__main__':
    if not os.path.exists(DIREWOLF):
        sys.exit('needs /usr/bin/direwolf')
    Soak().run()
