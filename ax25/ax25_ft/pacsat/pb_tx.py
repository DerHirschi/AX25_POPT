"""
PACSAT broadcast, stage 3: the server (doc/protokolle/PACSAT_BROADCAST.md 3.6).

Off from the factory (pb_tx_enabled) and only on the ports of pb_tx_ports. It broadcasts the regular files the
sysop puts into data/ft_pacsat/out/ (no links, size <= pb_tx_max_size, at most pb_tx_max_files, the oldest first):

  * each file is PFH + body; the PFH carries the mandatory items, the user file name (0x26) and the PoPT SHA-256
    (0x8050); file number = file_id, kept in tx_state.json while the file is unchanged, never reused for 30 days;
  * frames: UI to QST-1, PID 0xBB, byte mode (flags 0x02, never L or E), data = PACLEN - 13 bytes, round robin
    over the files, a rotation of a file starts at offset 0, the PFH range again every pb_tx_pfh_every pieces;
  * channel [PB-26]: a burst only after pb_quiet_s without a foreign frame and while no connected frame waits,
    at most MaxFrame frames, then a pause of at least 2 x pb_quiet_s;
  * air time [PB-27]: at most pb_tx_airtime_pct of any 600 s, from the frame bytes and the port's baud rate;
    a port without a baud rate does not broadcast; only inside pb_tx_hours;
  * requests to our call: hole lists of files in the rotation go first (each byte once per pb_tx_hole_gap_s),
    at most pb_tx_req_per_call_h per call and hour (more: dropped, reported once per call and hour to the
    security system, kind 'flood'); start only for files in the rotation; stop from a listener ignored;
  * with pb_tx_dir: one directory frame (PID 0xBD, layout as TNN, spec 2.6) before each rotation of a file [PB-28].

Executes nothing, reads only below the out folder. No Tk; the ports are reached through a link object (pb_link).
"""
import collections
import hashlib
import json
import logging
import os
import stat
import threading
import time

from ax25.ax25_ft.pacsat import pb_frame, pfh as pfh_mod
from cfg.constant import CFG_data_path
from cfg.ft_cfg import base_call
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

ROOT = os.path.join(CFG_data_path, 'ft_pacsat')
MIB = 1024 * 1024
WINDOW_S = 600                      # air-time window (3.6.4)
HOUR_S = 3600
ID_KEEP_S = 30 * 86400              # a file_id is not reused for 30 days (3.6.1, 3.6.10)
SCAN_EVERY_S = 30                   # the out folder is looked at again
FRAME_OVERHEAD = 22                 # AX.25 bytes around the info field: addresses 14, ctl, pid, FCS 2, flags 2 (+2)
DIGI_BYTES = 7
FILE_LIMIT = pb_frame.OFFSET_LIMIT - 1
QST = 'QST-1'
STATE_FILE = 'tx_state.json'
ROTATION_MAX_BYTES = 64 * MIB       # the rotation is held in memory: all files together at most this much
CALLS_MAX = 1024                    # requesting calls remembered (UI calls are not proven: bounded, oldest out)
HOLES_MAX = 256                     # queued hole ranges per port; more are dropped (counted req_holes_dropped)
RECENT_MAX = 512                    # served hole ranges remembered per file for pb_tx_hole_gap_s

TX_DEFAULTS = dict(
    pb_tx_enabled=False, pb_tx_ports=[], pb_tx_max_size=2 * MIB, pb_tx_pfh_every=32, pb_quiet_s=5,
    pb_tx_airtime_pct=20, pb_tx_hole_gap_s=60, pb_tx_req_per_call_h=12, pb_tx_path='', pb_tx_dir=False,
    pb_tx_hours='', pb_tx_max_files=16,
)


def in_hours(spec: str, now: float) -> bool:
    """ pb_tx_hours 'HH-HH' local time (over midnight allowed); '' = always; anything else = never (fail-closed) """
    spec = str(spec or '').strip()
    if not spec:
        return True
    try:
        start, end = (int(part) for part in spec.split('-'))
    except ValueError:
        return False
    if not (0 <= start <= 23 and 0 <= end <= 24):
        return False
    if start == end % 24:
        return True
    hour = time.localtime(now).tm_hour
    if start < end:
        return start <= hour < end
    return hour >= start or hour < end


def dos_name(name: str) -> tuple:
    """ 'hello world.txt' -> ('HELLOWOR', 'TXT'): 8.3 name of the PFH (items 0x02/0x03), plain ASCII only """
    base, ext = os.path.splitext(name)

    def clean(text, size):
        return ''.join(ch for ch in text.upper() if ch.isascii() and (ch.isalnum() or ch in '_-'))[:size]
    return clean(base, 8) or 'FILE', clean(ext[1:], 3)


def user_name(name: str) -> bytes:
    """ item 0x26: the file name, printable ASCII (others become '_'), at most 255 bytes """
    return ''.join(ch if ' ' <= ch <= '~' else '_' for ch in name).encode('ascii')[:255]


class TxFile:
    __slots__ = ('name', 'file_id', 'data', 'body_offset', 'create_time', 'header', 'dir_headers')

    def __init__(self, name, file_id, data, body_offset, create_time, dir_headers=()):
        self.name = name
        self.file_id = file_id
        self.data = data
        self.body_offset = body_offset
        self.create_time = create_time
        self.header = data[:body_offset]
        # [PB-28] the PFH for a directory frame, longest first: the file's own, then without the SHA-256 item
        # 0x8050, then also without the user file name 0x26 (a short PACLEN, e.g. 128); each one a valid PFH
        self.dir_headers = tuple(dir_headers) or (self.header,)


class _PortState:
    def __init__(self):
        self.order = []                 # file_ids in the rotation
        self.idx = 0
        self.pos = {}                   # file_id -> next offset
        self.since_pfh = {}             # file_id -> pieces since the last piece at offset 0
        self.pending = {}               # file_id -> deque of offsets of the PFH range to send again
        self.holes = collections.deque()    # (file_id, start, end) asked for, served first
        self.dir_done = set()           # file_ids whose directory frame went out before this offset-0 piece
        self.next_burst = 0.0
        self.air = collections.deque()  # (time, bytes) of the last WINDOW_S


class PacsatServer:
    """
    link: send(dest, pid, info, port, digis) -> bool, quiet(port) -> s, connected(port) -> bool, paclen_of(port),
    baud(port) -> int (0 = unknown), maxframe(port) -> int; own_calls() -> calls of this station (requests to
    them are ours); report(call, port, detail) tells the security system about a request flood.
    """

    def __init__(self, root: str = ROOT, cfg_fn=None, now_fn=time.time, link=None, own_calls=None, report=None):
        self.root = root
        self._cfg_fn = cfg_fn
        self._now = now_fn
        self.link = link
        self._own_calls = own_calls or (lambda: [])
        self._report = report
        self._lock = threading.RLock()
        self.counters = {}
        self.files = {}                 # file_id -> TxFile
        self.ports = {}                 # port -> _PortState
        self.served = {}                # file_id -> [(start, end, time)] of hole bytes queued
        self.req_times = {}             # base call -> deque of request times
        self.reported = {}              # base call -> time of the last security report
        self._next_scan = 0.0
        self._state = None

    # ------------------------------------------------------------ helpers
    def cfg(self) -> dict:
        if self._cfg_fn is not None:
            return dict(TX_DEFAULTS, **self._cfg_fn())
        from ax25.ax25_ft.ft_rx_guard import load_ft_cfg
        return effective_cfg(load_ft_cfg())

    def count(self, name: str, n: int = 1):
        self.counters[name] = self.counters.get(name, 0) + n

    def out_dir(self) -> str:
        return os.path.join(self.root, 'out')

    def _source(self, name: str) -> tuple:
        """ R72 PRIO 110 (SECURITY>FILETRANSFER-24 F2): a file a user put in (FS PACSAT) carries the base call
            from its proof as PFH source (0x10); the sysop's own files carry none. Never from an input. """
        from ax25.ax25_ft.pacsat import pb_user
        call = pb_user.owner_of(name, self.root)
        return ((pfh_mod.ID_SOURCE, call.encode('ascii')),) if call else ()

    def _state_path(self) -> str:
        return os.path.join(self.root, STATE_FILE)

    def state(self) -> dict:
        if self._state is None:
            try:
                with open(self._state_path(), 'r', encoding='utf-8') as fh:
                    data = json.load(fh)
                if not isinstance(data, dict):
                    raise ValueError('not a dict')
            except FileNotFoundError:
                data = {}
            except (OSError, ValueError) as ex:
                log_throttled(logger, logging.WARNING, ('pacsat_tx_state',),
                              f'PACSAT server: {STATE_FILE} unreadable ({ex!r}), file ids start again')
                data = {}
            data.setdefault('next', 1)
            data.setdefault('files', {})
            data.setdefault('used', {})
            self._state = data
        return self._state

    def _save_state(self):
        path = self._state_path()
        tmp = path + '.tmp'
        try:
            os.makedirs(self.root, exist_ok=True)
            with open(tmp, 'w', encoding='utf-8') as fh:
                json.dump(self._state, fh)
            os.replace(tmp, path)
        except OSError as ex:
            log_throttled(logger, logging.WARNING, ('pacsat_tx_state_w',),
                          f'PACSAT server: {STATE_FILE} not written: {ex!r}')

    # ------------------------------------------------------------ the out folder
    def _new_id(self, now: float) -> int:
        st = self.state()
        used = st['used']
        for key in [k for k, t in used.items() if now - float(t) > ID_KEEP_S]:
            del used[key]
        live = {str(f['id']) for f in st['files'].values()}
        fid = int(st['next']) & 0xFFFFFFFF or 1
        for _ in range(1 << 16):
            if str(fid) not in used and str(fid) not in live:
                break
            fid = (fid + 1) & 0xFFFFFFFF or 1
        st['next'] = (fid + 1) & 0xFFFFFFFF or 1
        return fid

    @staticmethod
    def _read(path: str, limit: int):
        """ the bytes of a regular file (no link, not larger than limit) or None """
        flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0)
        try:
            if stat.S_ISLNK(os.lstat(path).st_mode):
                return None, None
            fd = os.open(path, flags)
        except OSError:
            return None, None
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
                return None, info
            with os.fdopen(fd, 'rb') as fh:
                fd = None
                data = fh.read(limit + 1)
            return (data if len(data) <= limit else None), info
        finally:
            if fd is not None:
                os.close(fd)

    def scan(self, cfg: dict, now: float):
        """ the rotation from the out folder (oldest first, at most pb_tx_max_files) """
        folder = self.out_dir()
        try:
            names = os.listdir(folder)
        except OSError:
            names = []
        candidates = []
        for name in names:
            path = os.path.join(folder, name)
            try:
                info = os.lstat(path)
            except OSError:
                continue
            if not stat.S_ISREG(info.st_mode) or name.startswith('.'):
                self.count('tx_not_regular')
                continue
            if info.st_size > int(cfg['pb_tx_max_size']) or info.st_size > FILE_LIMIT - pfh_mod.PFH_MAX:
                self.count('tx_too_large')
                continue
            candidates.append((info.st_mtime_ns, name, info))
        candidates.sort()
        candidates = candidates[:int(cfg['pb_tx_max_files'])]
        total, kept = 0, []
        for item in candidates:
            total += item[2].st_size
            if total > ROTATION_MAX_BYTES:
                self.count('tx_rotation_full')
                break
            kept.append(item)
        candidates = kept
        st = self.state()
        changed = False
        files = {}
        seen = set()
        for _mtime, name, info in candidates:
            known = st['files'].get(name)
            if known and (known.get('size'), known.get('mtime_ns')) == (info.st_size, info.st_mtime_ns) \
                    and int(known.get('id', 0)) in self.files:
                files[int(known['id'])] = self.files[int(known['id'])]
                seen.add(name)
                continue
            body, real = self._read(os.path.join(folder, name), int(cfg['pb_tx_max_size']))
            if body is None:
                self.count('tx_not_regular')
                continue
            sha = hashlib.sha256(body).hexdigest()
            if not known or known.get('sha') != sha:
                if known:
                    st['used'][str(known['id'])] = now
                known = dict(id=self._new_id(now), sha=sha)
                changed = True
            known.update(size=real.st_size, mtime_ns=real.st_mtime_ns)
            st['files'][name] = known
            seen.add(name)
            base, ext = dos_name(name)
            create = int(real.st_mtime)
            source = self._source(name)
            data = pfh_mod.build_pfh(body, file_number=int(known['id']), name=base, ext=ext, create_time=create,
                                     user_file_name=user_name(name), extra_items=source)
            body_offset = len(data) - len(body)
            dirs = [data[:body_offset]]
            for user in (user_name(name), b''):
                short = pfh_mod.build_pfh(body, file_number=int(known['id']), name=base, ext=ext, create_time=create,
                                          user_file_name=user, with_sha=False)
                dirs.append(short[:len(short) - len(body)])
            files[int(known['id'])] = TxFile(name, int(known['id']), data, body_offset, create, dirs)
        for name in [n for n in st['files'] if n not in seen]:
            st['used'][str(st['files'][name]['id'])] = now
            del st['files'][name]
            changed = True
        if changed:
            self._save_state()
        self.files = files
        for ps in self.ports.values():
            ps.order = [fid for fid in ps.order if fid in files] + [fid for fid in files if fid not in ps.order]
            ps.holes = collections.deque(h for h in ps.holes if h[0] in files)

    def snapshot(self, now: float = None) -> dict:
        """ plain data for the display: the rotation and the air time used per port """
        now = self._now() if now is None else now
        with self._lock:
            cfg = self.cfg()
            files = [dict(file_id=tx.file_id, name=tx.name, size=len(tx.data) - tx.body_offset)
                     for tx in sorted(self.files.values(), key=lambda t: t.file_id)]
            ports = {}
            for port, ps in self.ports.items():
                used = sum(n for t, n in ps.air if t > now - WINDOW_S)
                baud = int(self.link.baud(port) or 0) if self.link is not None else 0
                ports[port] = dict(used_pct=round(used * 8.0 / baud / WINDOW_S * 100.0, 1) if baud else 0.0,
                                   cap_pct=float(cfg['pb_tx_airtime_pct']), baud=baud,
                                   next_burst_s=max(0.0, round(ps.next_burst - now, 1)), holes=len(ps.holes))
            return dict(files=files, ports=ports, counters=dict(self.counters),
                        in_window=in_hours(cfg.get('pb_tx_hours'), now))

    # ------------------------------------------------------------ heard frames
    def on_frame(self, port_id, from_call: str, to_call: str, pid: int, ctl_flag: str, payload, now: float = None):
        """ a heard PACSAT frame: requests to our call are served (3.6.5); everything else is ignored here """
        now = self._now() if now is None else now
        with self._lock:
            if pid != pb_frame.PID_FILE or ctl_flag != 'UI' or pb_frame.is_qst1_str(to_call):
                if pid == pb_frame.PID_DIR and not pb_frame.is_qst1_str(to_call):
                    self.count('dir_req')           # directory requests: undefined, never answered (3.6.7)
                return
            cfg = self.cfg()
            port = str(port_id)
            if not cfg.get('pb_tx_enabled') or port not in {str(p) for p in cfg.get('pb_tx_ports') or ()}:
                return
            own = {base_call(c) for c in self._own_calls() or ()}
            if base_call(to_call) not in own or base_call(from_call) in own:
                return
            req, _reason = pb_frame.parse_request(payload)
            if req is None:
                self.count('req_bad')
                return
            if not in_hours(cfg.get('pb_tx_hours'), now):
                self.count('req_outside_window')
                return
            if not self._call_allowed(cfg, base_call(from_call), port, now):
                return
            if req.file_id not in self.files:
                self.count('req_unknown')
                return
            ps = self.ports.setdefault(port, _PortState())
            if req.cc == pb_frame.CC_STOP:
                self.count('req_stop_ignored')      # one listener must not stop it for the others
            elif req.cc == pb_frame.CC_START:
                self.count('req_start')
                if req.file_id in ps.order:
                    ps.idx = ps.order.index(req.file_id)
            else:
                self.count('req_holes')
                self._queue_holes(cfg, ps, req.file_id, req.holes, now)

    def _forget_calls(self, now: float, room: int = 0):
        """ request counters of calls silent for an hour go; above CALLS_MAX the longest silent go first (a UI
            source call is not proven: a stream of fake calls must not grow memory, Security SOLL 1) """
        for call in [c for c, times in self.req_times.items() if not times or times[-1] <= now - HOUR_S]:
            del self.req_times[call]
        for call in [c for c, t in self.reported.items() if now - t >= HOUR_S]:
            del self.reported[call]
        while self.req_times and len(self.req_times) > CALLS_MAX - room:
            del self.req_times[min(self.req_times, key=lambda c: self.req_times[c][-1])]
        while len(self.reported) > CALLS_MAX:
            del self.reported[min(self.reported, key=self.reported.get)]

    def _call_allowed(self, cfg: dict, call: str, port: str, now: float) -> bool:
        if call not in self.req_times and len(self.req_times) >= CALLS_MAX:
            self._forget_calls(now, room=1)
        times = self.req_times.setdefault(call, collections.deque())
        while times and times[0] <= now - HOUR_S:
            times.popleft()
        if len(times) >= int(cfg['pb_tx_req_per_call_h']):
            self.count('req_flood')
            last = self.reported.get(call)
            if last is None or now - last >= HOUR_S:
                self.reported[call] = now
                if self._report is not None:
                    try:
                        self._report(call, port, 'pacsat_req')     # a hint only: the call is not proven
                    except Exception as ex:
                        log_throttled(logger, logging.WARNING, ('pacsat_tx_report',),
                                      f'PACSAT server: flood report failed: {ex!r}')
            return False
        times.append(now)
        return True

    def _queue_holes(self, cfg: dict, ps, file_id: int, holes, now: float):
        size = len(self.files[file_id].data)
        gap = float(cfg['pb_tx_hole_gap_s'])
        recent = [(a, b, t) for a, b, t in self.served.get(file_id, ()) if now - t < gap]
        for offset, length in holes:
            parts = [(offset, min(size, offset + length))]
            for a, b, _t in recent:
                nxt = []
                for lo, hi in parts:
                    if b <= lo or a >= hi:
                        nxt.append((lo, hi))
                        continue
                    if lo < a:
                        nxt.append((lo, a))
                    if b < hi:
                        nxt.append((b, hi))
                parts = nxt
            for lo, hi in parts:
                if lo >= hi:
                    continue
                if len(ps.holes) >= HOLES_MAX:
                    self.count('req_holes_dropped')     # the queue is bounded (Security SOLL 2)
                    continue
                ps.holes.append((file_id, lo, hi))
                recent.append((lo, hi, now))
        self.served[file_id] = recent[-RECENT_MAX:]

    # ------------------------------------------------------------ the clock
    def housekeeping(self, now: float = None):
        now = self._now() if now is None else now
        with self._lock:
            cfg = self.cfg()
            if not cfg.get('pb_tx_enabled') or self.link is None:
                return
            if now >= self._next_scan:
                self._next_scan = now + SCAN_EVERY_S
                self.scan(cfg, now)
                self._forget_calls(now)
            if not self.files or not in_hours(cfg.get('pb_tx_hours'), now):
                return
            for port in [str(p) for p in cfg.get('pb_tx_ports') or ()]:
                self._tick_port(cfg, port, now)

    def _tick_port(self, cfg: dict, port: str, now: float):
        ps = self.ports.setdefault(port, _PortState())
        if not ps.order:
            ps.order = list(self.files)
        while ps.air and ps.air[0][0] <= now - WINDOW_S:
            ps.air.popleft()
        if now < ps.next_burst:
            return
        baud = int(self.link.baud(port) or 0)
        if baud <= 0:
            self.count('tx_no_baud')
            ps.next_burst = now + SCAN_EVERY_S
            return
        quiet = float(cfg['pb_quiet_s'])
        if self.link.quiet(port) < quiet or self.link.connected(port):
            return
        paclen = int(self.link.paclen_of(port) or 0)
        piece = paclen - pb_frame.HEADER_LEN - pb_frame.CRC_LEN - 2      # = PACLEN - 13 (3.6.2)
        if piece < 1:
            self.count('tx_paclen')
            return
        cap = float(cfg['pb_tx_airtime_pct']) / 100.0 * WINDOW_S * baud / 8.0
        digis = tuple(str(cfg.get('pb_tx_path') or '').split())
        used = sum(n for _t, n in ps.air)
        sent = 0
        for _ in range(max(1, int(self.link.maxframe(port) or 1))):
            frame = self._next_frame(cfg, ps, piece, paclen, peek=True)
            if frame is None:
                break
            pid, info = frame
            cost = len(info) + FRAME_OVERHEAD + DIGI_BYTES * len(digis)
            if used + cost > cap:
                self.count('tx_airtime')
                break
            self._next_frame(cfg, ps, piece, paclen, peek=False)
            if self.link.send(QST, pid, info, port, digis) is False:
                self.count('tx_refused')
                break
            used += cost
            ps.air.append((now, cost))
            sent += 1
            self.count('tx_dir' if pid == pb_frame.PID_DIR else 'tx_frames')
        if sent:
            ps.next_burst = now + 2 * quiet

    def _next_frame(self, cfg: dict, ps, piece: int, paclen: int, peek: bool):
        """ (pid, info) of the next frame; peek=False moves the rotation on """
        while ps.holes:
            file_id, lo, hi = ps.holes[0]
            tx = self.files.get(file_id)
            if tx is None or lo >= hi:
                ps.holes.popleft()
                continue
            end = min(hi, lo + piece)
            if not peek:
                ps.holes.popleft()
                if end < hi:
                    ps.holes.appendleft((file_id, end, hi))
            return pb_frame.PID_FILE, pb_frame.build_broadcast(file_id, 0, lo, tx.data[lo:end])
        if not ps.order:
            return None
        ps.idx %= len(ps.order)
        file_id = ps.order[ps.idx]
        tx = self.files[file_id]
        pending = ps.pending.setdefault(file_id, collections.deque())
        if pending:
            offset, source = pending[0], 'pending'
        else:
            offset, source = ps.pos.get(file_id, 0), 'pos'
            if offset >= len(tx.data):
                offset = 0                  # the next rotation of this file starts with the PFH
            elif offset != 0 and ps.since_pfh.get(file_id, 0) >= int(cfg['pb_tx_pfh_every']):
                offset, source = 0, 'pfh'   # the PFH range again (3.6.2); the body goes on after it
        if offset == 0 and source != 'pfh' and cfg.get('pb_tx_dir') and file_id not in ps.dir_done:
            for header in tx.dir_headers:           # the longest PFH that fits the PACLEN ([PB-28])
                entry = pb_frame.build_dir(file_id, tx.create_time, header[:-len(pfh_mod.END_ITEM)],
                                           newest=file_id == max(self.files))
                if len(entry) <= paclen:
                    if not peek:
                        ps.dir_done.add(file_id)
                    return pb_frame.PID_DIR, entry
            if not peek:
                self.count('dir_too_big')
        end = min(len(tx.data), offset + piece)
        if not peek:
            ps.dir_done.discard(file_id)
            if source == 'pending':
                pending.popleft()
            elif source == 'pfh':
                pending.extend(range(piece, tx.body_offset, piece))
            else:
                ps.pos[file_id] = end
            ps.since_pfh[file_id] = 0 if offset == 0 else ps.since_pfh.get(file_id, 0) + 1
            ps.idx = (ps.idx + 1) % len(ps.order)
        return pb_frame.PID_FILE, pb_frame.build_broadcast(file_id, 0, offset, tx.data[offset:end])


# ==================================================================== stage 4: the out folder from the facade
def out_dir(root: str = None) -> str:
    return os.path.join(ROOT if root is None else root, 'out')


def out_files(root: str = None, limit: int = 200) -> list:
    """ [{name, size, time}] of the regular files of the out folder (links and others left out) """
    folder = out_dir(root)
    rows = []
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return rows
    for name in names[:limit]:
        try:
            info = os.lstat(os.path.join(folder, name))
        except OSError:
            continue
        if stat.S_ISREG(info.st_mode) and not name.startswith('.'):
            rows.append(dict(name=name, size=int(info.st_size), time=float(info.st_mtime)))
    return rows


def out_add(src: str, max_size: int, root: str = None) -> str:
    """ copies a regular file (no link) of at most max_size bytes into the out folder, under a sanitised name that
        does not exist yet; returns that name. ValueError with a reason key otherwise """
    from ax25.ax25_ft.ft_rx_guard import sanitize_filename
    if _inside_data(src):
        raise ValueError('pb_out_data_dir')     # PoPT's own data (user DB, config, keys) never goes on the air
    try:
        if stat.S_ISLNK(os.lstat(src).st_mode):
            raise ValueError('pb_out_link')
    except OSError:
        raise ValueError('pb_out_missing')
    data, info = PacsatServer._read(src, int(max_size))
    if info is None or not stat.S_ISREG(info.st_mode):
        raise ValueError('pb_out_not_regular')
    if data is None:
        raise ValueError('pb_out_too_large')
    name = sanitize_filename(os.path.basename(src).encode('utf-8', 'replace')) or 'file'
    return _write_out(name, data, root)


def out_add_data(name: str, data: bytes, max_size: int, root: str = None) -> str:
    """ R72 PRIO 110 (FS PACSAT): writes bytes read by the caller (a listed file of the file area, opened without
        links) into the out folder under `name` (already cleaned, pb_user.clean_name) or a free variant; no path is
        ever taken here. Returns the stored name; ValueError with a reason key otherwise """
    data = bytes(data)
    if not data:
        raise ValueError('pb_out_not_regular')
    if len(data) > int(max_size):
        raise ValueError('pb_out_too_large')
    if not name or os.path.basename(name) != name or name in ('.', '..') or name.startswith('.'):
        raise ValueError('pb_out_name')
    return _write_out(name, data, root)


def _write_out(name: str, data: bytes, root: str = None) -> str:
    """ the file `name` (or name_1 ...) in the out folder, created new (never overwritten, never through a link) """
    folder = out_dir(root)
    os.makedirs(folder, exist_ok=True)
    base, ext = os.path.splitext(name)
    for n in range(1000):
        candidate = name if n == 0 else f'{base}_{n}{ext}'
        try:
            fd = os.open(os.path.join(folder, candidate), os.O_WRONLY | os.O_CREAT | os.O_EXCL
                         | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0), 0o644)
        except FileExistsError:
            continue
        with os.fdopen(fd, 'wb') as fh:
            fh.write(data)
        return candidate
    raise ValueError('pb_out_name')


def _inside(path: str, base: str) -> bool:
    path, base = os.path.normcase(path), os.path.normcase(base)     # Windows: case-insensitive paths
    try:
        return os.path.commonpath([path, base]) == base
    except ValueError:
        return False                            # another drive (Windows): not inside


def _inside_data(path: str) -> bool:
    """ the path, as given or resolved (links), lies in PoPT's data folder (Security SOLL 3: user DB, config and
        keys never go on the air; as cfg.export the other way round). Unresolvable counts as inside (fail-closed) """
    try:
        return _inside(os.path.realpath(path), os.path.realpath(CFG_data_path)) \
            or _inside(os.path.abspath(path), os.path.abspath(CFG_data_path))
    except OSError:
        return True


def out_remove(name: str, root: str = None) -> bool:
    """ deletes a regular file of the out folder by its name (no path, no link target) """
    folder = out_dir(root)
    if not name or os.path.basename(name) != name or name in ('.', '..'):
        return False
    path = os.path.join(folder, name)
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            return False
        os.remove(path)
        return True
    except OSError:
        return False


def effective_cfg(ft_cfg: dict) -> dict:
    """ ft_cfg (pb_tx_max_size_kb) -> the server's dict (TX_DEFAULTS names, bytes) """
    out = {key: (list(value) if isinstance(value, list) else value) for key, value in TX_DEFAULTS.items()}
    for key in TX_DEFAULTS:
        if key in ft_cfg and key != 'pb_tx_max_size':
            out[key] = ft_cfg[key]
    if 'pb_tx_max_size_kb' in ft_cfg:
        out['pb_tx_max_size'] = int(ft_cfg['pb_tx_max_size_kb']) * 1024
    return out


# ==================================================================== Testwache contract
class ContractServer:
    """ the server as tests/pacsat_spec_adapter.py wants it (make_server): virtual clock, no port """

    def __init__(self, cfg, clock, send, data_dir, mycall='MD1XYZ', paclen=None, baud=None, maxframe=None):
        self.cfg = dict(TX_DEFAULTS, **(cfg or {}))
        self.clock = clock
        self.send = send
        self.mycall = mycall
        self._paclen = dict(paclen or {})
        self._baud = dict(baud or {})
        self._maxframe = dict(maxframe or {})
        self._heard = {}
        self._connected = {}
        self.reports = []
        self.srv = PacsatServer(os.path.join(data_dir, 'ft_pacsat'), cfg_fn=lambda: self.cfg, now_fn=clock,
                                link=self, own_calls=lambda: [mycall],
                                report=lambda *entry: self.reports.append(entry))

    def quiet(self, port) -> float:
        heard = self._heard.get(str(port))
        return float('inf') if heard is None else self.clock() - heard

    def connected(self, port) -> bool:
        return bool(self._connected.get(str(port)))

    def paclen_of(self, port) -> int:
        return int(self._paclen.get(str(port)) or 0)

    def baud(self, port) -> int:
        return int(self._baud.get(str(port)) or 0)

    def maxframe(self, port) -> int:
        return int(self._maxframe.get(str(port)) or 1)

    def feed(self, src, dest, pid, info, port='0', ui=True, digis=()):
        if base_call(src) != base_call(self.mycall):
            self._heard[str(port)] = self.clock()
        self.srv.on_frame(port, src, dest, pid, 'UI' if ui else 'I', bytes(info))

    def housekeeping(self):
        self.srv.housekeeping()

    def counters(self) -> dict:
        return dict(self.srv.counters)

    def connected_pending(self, port, flag: bool):
        self._connected[str(port)] = bool(flag)


def make_server(cfg, clock, send, data_dir, mycall='MD1XYZ', paclen=None, baud=None, maxframe=None):
    return ContractServer(cfg, clock, send, data_dir, mycall, paclen, baud, maxframe)
