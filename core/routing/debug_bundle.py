"""
Debug bundle: one ZIP file with everything needed to debug a routing problem on a foreign
host (data/logs/popt_debug_<node>_<time>.zip). Made by CLI 'ROUTING DEBUG BUNDLE' or the
GUI (Diagnostics / Debug); the sysop sends the file.

Contents:
    info.txt           PoPT/Python/OS/Tk version, git commit, time zone, uptime, debug log state
    threads.txt        stack of every thread (finds hangs and deadlocks)
    routing_cfg.json   routing configuration
    ports.json         port configuration (type, parameters; no texts)
    snapshot.json      complete routing engine snapshot (links, nodes, routes, circuits, IP,
                       checks, traffic, counters); missing if the DB lock is not free in 5 s
    changes.txt        routing change log (memory)
    trace.txt          interlink frame ring buffer, decoded + hex
    logs/              routing.log (+ rotated copies, whole, newest first up to ROUTING_LOG_MAX) and
                       the newest main PoPT logs (tail)

anonymize (default, routing['debug']['anonymize']): AXIP/KISS-TCP host addresses of links,
ports and the MCAST member list are replaced in every file by 'host-<hash>' (the same host
gets the same name everywhere). Calls and IP-over-NET/ROM addresses stay, they are the
subject of the debugging. Keys that look like secrets (pass, secret, token, api key) are
removed.

Runs in the calling thread (never the Tk or routing worker thread: CLI and GUI start it in
their own helper thread). The DB lock is only held while the snapshot is copied.
"""
from __future__ import annotations
import json
import os
import platform
import re
import sys
import threading
import time
import traceback
import zipfile

from cfg.constant import VER, CFG_logging_path
from cfg.log_files import open_private
from cfg.log_helpers import mask_host
from core.routing.debug_log import LOG, get as get_log

LOCK_WAIT = 5.0             # s: wait for the routing DB lock (snapshot)
MAIN_LOGS = 2               # newest popt*.log files
LOG_TAIL = 4 * 1024 * 1024  # bytes of each main log (tail)
ROUTING_LOG_MAX = 200 * 1024 * 1024   # routing.log files are taken whole, newest first, up to this sum
SECRET_KEY = re.compile(r'pass|passwd|secret|token|api_?key', re.I)
ROOT_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _json(obj) -> str:
    def default(value):
        if isinstance(value, (set, frozenset, tuple)):
            return sorted(value) if isinstance(value, (set, frozenset)) else list(value)
        if isinstance(value, (bytes, bytearray)):
            return bytes(value).hex()
        return str(value)
    return json.dumps(obj, indent=1, default=default, ensure_ascii=False, sort_keys=True)


def _strip_secrets(obj):
    if isinstance(obj, dict):
        return {k: _strip_secrets(v) for k, v in obj.items() if not (isinstance(k, str) and SECRET_KEY.search(k))}
    if isinstance(obj, (list, tuple)):
        return [_strip_secrets(v) for v in obj]
    return obj


class HostMask:
    """Replaces known host addresses (AXIP etc.) by stable names."""
    def __init__(self, hosts):
        self.names = {}
        for host in sorted({str(h).strip() for h in hosts if h and str(h).strip()}, key=len, reverse=True):
            self.names[host] = mask_host(host)          # keyed per installation (cfg/log_helpers)
        self._re = re.compile('|'.join(
            r'(?<![\w.])' + re.escape(h) + r'(?![\w])' for h in self.names)) if self.names else None

    def __call__(self, text: str) -> str:
        if self._re is None:
            return text
        return self._re.sub(lambda m: self.names[m.group(0)], text)


def collect_hosts(popt_cfg, routing: dict) -> set:
    hosts = set()
    for link in routing.get('links', []):
        hosts.add(link.get('axip_ip', ''))
    for port in (popt_cfg.get_port_CFGs() or {}).values():
        if str(port.get('parm_PortTyp', '')).upper() in ('AXIP', 'KISSTCP'):
            parm = port.get('parm_PortParm', ('', 0)) or ('', 0)
            hosts.add(parm[0] if parm else '')
    try:
        for addr in (popt_cfg.get_MCast_CFG() or {}).get('mcast_axip_list', {}).values():
            hosts.add(addr[0] if addr else '')
    except Exception:
        pass
    hosts.discard('0.0.0.0')
    hosts.discard('')
    return hosts


def _read(path: str) -> str:
    with open(path, encoding='utf-8', errors='replace') as f:
        return f.read()


def _git_head() -> str:
    """Branch and commit of a git checkout (files only, no git process)."""
    git = os.path.join(ROOT_DIR, '.git')
    try:
        ref = _read(os.path.join(git, 'HEAD')).strip()
        if not ref.startswith('ref: '):
            return ref
        name = ref[5:]
        path = os.path.join(git, name)
        if os.path.exists(path):
            return f'{name} {_read(path).strip()}'
        for line in _read(os.path.join(git, 'packed-refs')).splitlines():
            if line.strip().endswith(name):
                return f'{name} {line.split()[0]}'
        return name
    except OSError:
        return '-'


def thread_dump() -> str:
    frames = sys._current_frames()
    lines = []
    for thread in threading.enumerate():
        lines.append(f'--- {thread.name} (ident={thread.ident}, daemon={thread.daemon}, '
                     f'alive={thread.is_alive()})')
        frame = frames.get(thread.ident)
        if frame is not None:
            lines.extend(line.rstrip() for line in traceback.format_stack(frame))
        lines.append('')
    return '\n'.join(lines)


def _info(engine, note: str, debug_log) -> str:
    try:
        import tkinter
        tk_ver = f'{tkinter.TkVersion}'
    except Exception:
        tk_ver = '-'
    uptime = time.monotonic() - getattr(engine, '_t0', time.monotonic()) if engine is not None else 0
    lines = [
        f'PoPT debug bundle  {time.strftime("%Y-%m-%d %H:%M:%S %z")}',
        f'note:        {note or "-"}',
        f'PoPT:        {VER}  git {_git_head()}',
        f'Python:      {sys.version.split()[0]} ({platform.python_implementation()}) {sys.executable}',
        f'OS:          {platform.platform()}  machine={platform.machine()}',
        f'Tk:          {tk_ver}',
        f'cwd:         {os.getcwd()}',
        f'tz:          {time.tzname}  utc offset {-time.timezone // 60} min',
        f'engine:      uptime {uptime:.0f} s, node={getattr(engine, "node_call", "-")}, '
        f'status={getattr(engine, "status_text", "-")}, worker alive='
        f'{bool(getattr(engine, "_thread", None) and engine._thread.is_alive())}, '
        f'queue={engine._q.qsize() if engine is not None else "-"}',
        f'debug log:   {_json(debug_log.status())}',
        f'threads:     {threading.active_count()}',
    ]
    return '\n'.join(lines) + '\n'


def _tail(path: str, limit: int) -> bytes:
    size = os.path.getsize(path)
    with open(path, 'rb') as f:
        if size > limit:
            f.seek(size - limit)
            f.readline()
        return f.read()


def main_log_files() -> list:
    try:
        names = [n for n in os.listdir(CFG_logging_path) if n.startswith('popt') and n.endswith('.log')]
    except OSError:
        return []
    names.sort(key=lambda n: os.path.getmtime(os.path.join(CFG_logging_path, n)), reverse=True)
    return [os.path.join(CFG_logging_path, n) for n in names[:MAIN_LOGS]]


def create_bundle(engine, note: str = '', anonymize: bool | None = None, popt_cfg=None,
                  out_dir: str | None = None, debug_log=None) -> str:
    """Write the ZIP, return its path. Raises OSError if it cannot be written."""
    from core.routing.frame_text import describe
    if popt_cfg is None:
        from cfg.popt_config import POPT_CFG as popt_cfg
    log = get_log('cfg')
    debug_log = debug_log or LOG
    out_dir = out_dir or CFG_logging_path
    routing = popt_cfg.get_routing_cfg()
    if anonymize is None:
        anonymize = bool(routing.get('debug', {}).get('anonymize', True))
    mask = HostMask(collect_hosts(popt_cfg, routing)) if anonymize else (lambda text: text)
    log.info(f'debug bundle requested ({note or "-"}), anonymize={anonymize}')
    files = {'info.txt': _info(engine, note, debug_log), 'threads.txt': thread_dump(),
             'routing_cfg.json': _json(_strip_secrets(routing))}
    ports = {}
    for port_id, port in (popt_cfg.get_port_CFGs() or {}).items():
        ports[str(port_id)] = {k: v for k, v in _strip_secrets(port).items()
                               if k.startswith('parm_') and 'text' not in k.lower()}
    files['ports.json'] = _json(ports)
    if engine is not None:
        from core.routing.engine import SNAP_PARTS
        if engine.db.lock.acquire(timeout=LOCK_WAIT):
            try:
                snap = engine.build_snapshot(SNAP_PARTS)
                changes = list(engine.db.changes)
            finally:
                engine.db.lock.release()
            files['snapshot.json'] = _json(snap)
            files['changes.txt'] = '\n'.join(
                f'{time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t))} {k:<7} {x}' for t, k, x in changes)
        else:
            files['snapshot.json'] = _json(dict(error=f'routing DB lock not free within {LOCK_WAIT} s '
                                                      f'(worker hangs? see threads.txt)'))
            log.warning('debug bundle: routing DB lock not free, snapshot missing')
        trace = []
        for seq, ts, direction, call, port, frame in engine.get_trace(0):
            trace.append(f'{time.strftime("%H:%M:%S", time.localtime(ts))}.{int(ts * 1000) % 1000:03d} '
                         f'#{seq} {direction:<5} {call:<9} p{port} len={len(frame)} '
                         f'{describe(direction, frame)} | {frame.hex()}')
        files['trace.txt'] = '\n'.join(trace)
    debug_log.flush()
    node = re.sub(r'[^A-Za-z0-9-]', '', getattr(engine, 'node_call', '') or 'popt') or 'popt'
    path = os.path.join(out_dir, f'popt_debug_{node}_{time.strftime("%y%m%d-%H%M%S")}.zip')
    os.makedirs(out_dir, exist_ok=True)
    with open_private(path, 'wb') as raw, zipfile.ZipFile(raw, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
        for name, text in files.items():
            zf.writestr(name, mask(text))
        left = ROUTING_LOG_MAX
        sources = [(src, True) for src in debug_log.files()]
        sources += [(src, False) for src in (main_log_files() if out_dir == CFG_logging_path else [])]
        for src, whole in sources:
            try:
                if whole:
                    if left <= 0:
                        zf.writestr(f'logs/{os.path.basename(src)}.skipped', 'bundle size limit reached')
                        continue
                    data = _tail(src, left)
                    left -= len(data)
                else:
                    data = _tail(src, LOG_TAIL)
            except OSError as ex:
                zf.writestr(f'logs/{os.path.basename(src)}.error', str(ex))
                continue
            zf.writestr(f'logs/{os.path.basename(src)}', mask(data.decode('utf-8', 'replace')))
    debug_log.last_bundle = path
    log.info(f'debug bundle written: {path} ({os.path.getsize(path)} bytes)')
    return path


def create_bundle_async(engine, note: str = '', anonymize: bool | None = None, done=None) -> threading.Thread:
    """Start create_bundle() in its own thread. done(path, error) is called in that thread."""
    def run():
        try:
            path, error = create_bundle(engine, note, anonymize), None
        except Exception as ex:
            get_log('cfg').exception(f'debug bundle failed: {ex}')
            path, error = '', ex
        if done is not None:
            done(path, error)
    thread = threading.Thread(target=run, name='RoutingDebugBundle', daemon=True)
    thread.start()
    return thread
