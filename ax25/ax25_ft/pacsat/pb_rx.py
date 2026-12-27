"""
PACSAT receiver, stage 1 (doc/protokolle/PACSAT_BROADCAST.md 3.1-3.4): passive collecting of file broadcast frames,
acceptance rules, piece store, checks, quarantine. Receiving alone sends nothing ([PB-21]); executes and unpacks
nothing ([PB-23]). Stage 2 (3.5): with pb_req_enabled and the port in pb_req_ports the request planner (pb_req) asks
the server for holes; it is driven from here (pieces, foreign requests, housekeeping).

Entry from the port (ax25Port._rx_UI_handler, PID 0xBB/0xBD): ui_rx(popt_handler, port_id, frame_conf). Off from the
factory (ft_cfg.pb_rx_enabled): it returns before anything is created. On, it only queues a copy of the frame; one
worker thread (RxWorker) does all the rest, disk included. The receiver keeps one lock as well (tests, housekeeping).

Key states: provisional (no valid header yet) -> refused | active -> complete; dropped on timeout, budget, holes.

Configuration: the receiver reads an "effective" dict with the names of spec section 11, sizes in bytes
(RX_DEFAULTS). In PoPT it is built from ft_cfg (pb_* keys in KiB/MiB, effective_cfg); tests and the Testwache
adapter give it directly (make_receiver).
"""
import hashlib
import json
import logging
import os
import queue
import shutil
import threading
import time

from ax25.ax25_ft.pacsat import pb_frame, pfh as pfh_mod
from ax25.ax25_ft.pacsat.pb_req import REQ_DEFAULTS, RequestPlanner
from ax25.ax25_ft.pacsat.pb_store import MAX_INTERVALS, PartStore, key_name
from ax25.ax25_ft.pacsat.pb_tx import TX_DEFAULTS
from cfg.constant import CFG_data_path
from cfg.ft_cfg import base_call
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

ROOT = os.path.join(CFG_data_path, 'ft_pacsat')

MIB = 1024 * 1024
MAX_SCAN = 5000                     # entries looked at when the quarantine is summed up from the disk
SNAP_MAX = 200                      # rows of each list in snapshot() (stage 4 display)
DIR_MAX_SERVERS = 32                # heard directories kept in memory (display only, never on disk, [PB-17])
DIR_MAX_FILES = 64                  # files per heard directory
PFH_BAD_MAX = 3                     # invalid headers of one key before it is dropped
MIN_FREE_RATIO = 0.05               # less free disk: refuse (spec 3.2 rule 7)
CLEAN_EVERY_S = 60
FLUSH_EVERY_S = 10

# fixed positions inside a standard header (mandatory items have fixed lengths): file size and create time
_SIZE_AT = 29
_CREATE_AT = 36


def _u32(buf: bytes, pos: int) -> int:
    return int.from_bytes(buf[pos:pos + 4], 'little')


# ==================================================================== configuration (spec section 11)
RX_DEFAULTS = dict(
    pb_rx_enabled=False, pb_monitor=False, pb_rx_ports=[], pb_rx_allow_calls=[], pb_rx_deny_calls=[],
    pb_rx_max_size=2 * MIB,             # bytes, file size of the header ([PB-9] / 3.2 rule 4)
    pb_rx_deny_types=[6, 7], pb_rx_max_active=32,
    pb_store_budget=50 * MIB,           # bytes, active keys (file size) plus the quarantine
    pb_part_keep_days=3,
    rx_unknown_budget=1 * MIB,          # bytes of all provisional keys together (3.1 step 4)
    rx_unknown_keep_min=60,             # a provisional key without a frame for this long goes
    rx_refused_keep_h=24,               # a refused key is remembered this long
    rx_unknown_max_keys=64,             # provisional keys at most, all sources (Security-260 M2)
    rx_unknown_max_per_call=8,          # provisional keys at most per source call
    pfh_max=pfh_mod.PFH_MAX, pb_max_intervals=MAX_INTERVALS,
)
RX_DEFAULTS.update(REQ_DEFAULTS)    # stage 2 (3.5), off
# stage 3, the server (pb_tx): its keys complete the section (spec section 11)
PLANNED_DEFAULTS = {key: value for key, value in TX_DEFAULTS.items() if key not in RX_DEFAULTS}
REQ_CFG_KEYS = ('pb_req_enabled', 'pb_req_ports', 'pb_req_max_per_hour', 'pb_req_min_gap_s', 'pb_quiet_s')


def config_defaults() -> dict:
    """ the effective configuration from the shipped ft_cfg, plus the planned stage 2/3 keys """
    from cfg.ft_cfg import getNew_ft_cfg
    from ax25.ax25_ft.pacsat import pb_tx
    out = dict(PLANNED_DEFAULTS)
    out.update(pb_tx.effective_cfg(getNew_ft_cfg()))
    out.update(effective_cfg(getNew_ft_cfg()))
    return out


def effective_cfg(ft_cfg: dict) -> dict:
    """ ft_cfg (normalized, pb_* keys in KiB/MiB) -> the receiver's dict (RX_DEFAULTS names, bytes) """
    out = {key: (type(value)(value) if isinstance(value, (list, dict)) else value)
           for key, value in RX_DEFAULTS.items()}
    for key in ('pb_rx_enabled', 'pb_monitor', 'pb_rx_ports', 'pb_rx_allow_calls', 'pb_rx_deny_calls',
                'pb_rx_deny_types', 'pb_rx_max_active', 'pb_part_keep_days') + REQ_CFG_KEYS:
        if key in ft_cfg:
            out[key] = ft_cfg[key]
    if 'pb_req_dest' in ft_cfg:
        out['pb_req_dest'] = dict(item.split('=', 1) for item in ft_cfg['pb_req_dest'] or () if '=' in item)
    if 'pb_rx_max_size_kb' in ft_cfg:
        out['pb_rx_max_size'] = int(ft_cfg['pb_rx_max_size_kb']) * 1024
    if 'pb_store_budget_mb' in ft_cfg:
        out['pb_store_budget'] = int(ft_cfg['pb_store_budget_mb']) * MIB
    return out


class PacsatReceiver:
    def __init__(self, root: str = ROOT, cfg_fn=None, now_fn=time.time, history_fn=None, free_fn=None,
                 own_calls_fn=None, link=None):
        """ link: None (sends nothing, stage 1) or an object with send(dest, pid, info, port, digis),
            quiet(port), connected(port), paclen_of(port) and rng for the request planner (stage 2) """
        self.root = root
        self._own_calls_fn = own_calls_fn
        self.store = PartStore(root)
        self.store.load()
        self._cfg_fn = cfg_fn
        self._now = now_fn
        self._history_fn = history_fn
        self._free_fn = free_fn
        self._lock = threading.RLock()
        self.refused = {}               # key -> until
        self.counters = {}
        self._next_clean = 0.0
        self._next_flush = 0.0
        self._index = None              # sha256 hex -> {path, size, time}
        self.heard_dir = {}             # (port, source) -> {file_id: (name, size, time)}, display only (stage 4)
        self.planner = None
        if link is not None:
            self.planner = RequestPlanner(link.send, link.quiet, link.connected, link.paclen_of, link.rng,
                                          self.count)

    # ================================================================ helpers
    def cfg(self) -> dict:
        """ the effective configuration (RX_DEFAULTS names, bytes) """
        if self._cfg_fn is not None:
            return dict(RX_DEFAULTS, **self._cfg_fn())
        from ax25.ax25_ft.ft_rx_guard import load_ft_cfg
        return effective_cfg(load_ft_cfg())

    def own_calls(self) -> set:
        """ base calls of this station (frames from them are echoes, spec section 5) """
        if self._own_calls_fn is not None:
            calls = self._own_calls_fn()
        else:
            from ax25.ax25_ports.telnet.own_calls import own_station_calls
            calls = own_station_calls()
        return {base_call(c) for c in calls or ()}

    def count(self, name: str, n: int = 1):
        self.counters[name] = self.counters.get(name, 0) + n

    @property
    def in_dir(self) -> str:
        return os.path.join(self.root, 'in')

    def _index_path(self) -> str:
        return os.path.join(self.root, 'in_index.json')

    def index(self) -> dict:
        if self._index is None:
            try:
                with open(self._index_path(), 'r', encoding='utf-8') as fh:
                    data = json.load(fh)
                self._index = data if isinstance(data, dict) else {}
            except FileNotFoundError:
                self._index = {}
            except (OSError, ValueError) as ex:
                logger.warning(f'PACSAT: quarantine index unreadable, starts empty: {ex!r}')
                self._index = {}
        return self._index

    def _save_index(self):
        os.makedirs(self.root, exist_ok=True)
        tmp = self._index_path() + '.tmp'
        try:
            with open(tmp, 'w', encoding='utf-8') as fh:
                json.dump(self._index, fh)
            os.replace(tmp, self._index_path())
        except OSError as ex:
            logger.warning(f'PACSAT: quarantine index not written: {ex!r}')

    def quarantine_bytes(self) -> int:
        """ bytes of the received files, counted on the disk (files the sysop deleted free their room, files
            without an index entry count too; Security-260 S3). More than MAX_SCAN entries: full (fail closed). """
        total = seen = 0
        for base, _dirs, files in os.walk(self.in_dir):
            for name in files:
                seen += 1
                if seen > MAX_SCAN:
                    return 1 << 62
                if name.endswith('.pfh.json'):
                    continue
                try:
                    total += os.lstat(os.path.join(base, name)).st_size
                except OSError:
                    continue        # removed meanwhile: nothing to count
        return total

    def _active_bytes(self) -> int:
        total = 0
        for entry in self.store.entries.values():
            if entry.meta.get('state') == 'active':
                total += int(entry.meta.get('file_size', 0) or 0)
        return total

    def _provisional_bytes(self) -> int:
        return sum(e.intervals.present() for e in self.store.entries.values()
                   if e.meta.get('state') == 'provisional')

    def _provisional(self, source: str = None) -> list:
        return [e for e in self.store.entries.values() if e.meta.get('state') == 'provisional'
                and (source is None or e.meta.get('source') == source)]

    def _room_for_provisional(self, cfg: dict, source: str):
        """ before a new provisional key: at most rx_unknown_max_per_call of this source and rx_unknown_max_keys in
            all; the least recently heard goes (Security-260 M2) """
        for limit, keys in ((int(cfg['rx_unknown_max_per_call']), lambda: self._provisional(source)),
                            (int(cfg['rx_unknown_max_keys']), lambda: self._provisional())):
            current = keys()
            while current and len(current) >= limit:
                oldest = min(current, key=lambda e: e.meta.get('last', 0))
                self.count('provisional_limit')
                log_throttled(logger, logging.INFO, ('pacsat_prov_limit',),
                              f'PACSAT: too many unknown files (limit {limit}), {oldest.key} dropped')
                self.store.drop(oldest.key)
                current = keys()

    def _disk_low(self) -> bool:
        if self._free_fn is not None:
            return bool(self._free_fn())
        try:
            os.makedirs(self.root, exist_ok=True)
            usage = shutil.disk_usage(self.root)
        except OSError:
            return True             # cannot tell: refuse (fail closed)
        return usage.total <= 0 or usage.free / usage.total < MIN_FREE_RATIO

    # ================================================================ frames
    def on_frame(self, port_id, from_call_str: str, to_call_str: str, pid: int, ctl_flag: str, payload,
                 now: float = None):
        """ one UI frame with PID 0xBB/0xBD (the caller checked the PID) """
        now = self._now() if now is None else now
        with self._lock:
            if ctl_flag != 'UI':
                self.count('not_ui')                # [PB-2]
                return
            if pid not in pb_frame.PIDS:
                self.count('not_pacsat')
                return
            if self.planner is not None:
                self.planner.heard(port_id, from_call_str, now)
            if pid == pb_frame.PID_DIR:
                self.count('dir')                   # [PB-17]: shown, counted, never stored or answered
                self._note_dir(port_id, from_call_str, payload, now)
                return
            if not pb_frame.is_qst1_str(to_call_str):
                self.count('request_heard')         # stage 2 listens to these (NAK suppression, 3.5.2)
                if self.planner is not None:
                    req, _reason = pb_frame.parse_request(payload)
                    self.planner.on_foreign_request(self.cfg(), list(self.store.entries.values()), port_id,
                                                    from_call_str, to_call_str, req, self.own_calls(), now)
                return
            frame, reason = pb_frame.parse_broadcast(payload)
            if frame is None:
                self.count(reason)
                return
            cfg = self.cfg()
            if not cfg.get('pb_rx_enabled'):
                return
            if str(port_id) not in [str(p) for p in cfg.get('pb_rx_ports') or ()]:
                self.count('port_off')
                return
            if base_call(from_call_str) in self.own_calls():
                self.count('own_call')
                return
            self._piece(cfg, port_id, str(from_call_str or '').upper(), frame, now)
            self.housekeeping(now, cfg)

    def _piece(self, cfg: dict, port_id, source: str, frame, now: float):
        key = key_name(port_id, source, frame.file_id)
        until = self.refused.get(key)
        if until is not None:
            if until > now:
                self.count('refused')
                return
            del self.refused[key]
        entry = self.store.get(key)
        if entry is not None and entry.meta.get('state') in ('active', 'complete') \
                and self._new_header(entry, frame):
            self.store.drop(key)            # the server reused the id for another file (spec 5)
            self.count('id_reused')
            entry = None
        if entry is None or entry.meta.get('state') == 'provisional':
            # before the header the size is unknown: nothing beyond the largest file that could be accepted
            # (Security-260 M1; the pieces stay in memory until the header is accepted)
            if frame.offset + len(frame.data) > int(cfg['pb_rx_max_size']):
                self.count('beyond_max')
                return
        if entry is None:
            if not frame.data:
                return                              # [PB-8]: nothing to keep, no key for it
            self._room_for_provisional(cfg, source)
            entry = self.store.create(key, dict(state='provisional', port=port_id, source=source,
                                                file_id=frame.file_id, file_type=frame.file_type,
                                                first=now, last=now, pfh_bad=0), in_memory=True)
        if entry.meta.get('state') == 'complete':
            self.count('after_complete')
            return
        entry.meta['last'] = now                # the server is on the air (timeouts, keep days)
        data, offset = frame.data, frame.offset
        size = entry.meta.get('file_size')
        if size is not None:
            if offset >= size:
                self.count('beyond_size')           # [PB-20]
                return
            if offset + len(data) > size:
                self.count('beyond_size')
                data = data[:size - offset]
        try:
            added, conflict = self.store.put(entry, offset, data, int(cfg['pb_max_intervals']))
        except OverflowError:
            self.count('too_many_holes')
            self.store.drop(key)
            return
        except OSError as ex:
            log_throttled(logger, logging.WARNING, ('pacsat_store', key),
                          f'PACSAT: piece of {key} not stored: {ex!r}')
            self.count('store_error')
            return
        if conflict:
            self.count('conflict')
        if not added:
            return                                  # held bytes again: no progress, a planned request stays
        entry.meta['progress'] = now                # [PB-24]: new bytes - the idle time starts again
        if self.planner is not None:
            self.planner.on_piece(key)              # the server sends what we lack: no request needed now
        if entry.meta['state'] == 'provisional' and not self._try_header(cfg, entry, now):
            self._limit_provisional(key, int(cfg['rx_unknown_budget']))
        if entry.meta.get('state') == 'active' and entry.intervals.covers(0, int(entry.meta['file_size'])):
            self._complete(entry, now)
        if self.store.get(key) is entry:
            self.store.flush(entry)         # the state on disk follows each new piece (restart, spec 3.3)

    def _new_header(self, entry, frame) -> bool:
        """ a piece at offset 0 with another file size or create time than the header we have """
        raw = entry.meta.get('pfh_head')
        if frame.offset != 0 or not raw or len(frame.data) < _CREATE_AT + 4:
            return False
        head = bytes.fromhex(raw)
        if len(head) < _CREATE_AT + 4 or frame.data[:2] != pfh_mod.MAGIC:
            return False
        return (_u32(frame.data, _SIZE_AT), _u32(frame.data, _CREATE_AT)) != \
            (_u32(head, _SIZE_AT), _u32(head, _CREATE_AT))

    # ================================================================ header and rules
    def _try_header(self, cfg: dict, entry, now: float) -> bool:
        """ True if the key left 'provisional' (accepted); a refused or dropped key returns False """
        prefix = entry.intervals.prefix_end()
        if prefix < 5:
            return False
        limit = int(cfg['pfh_max'])
        buf = self.store.read(entry, 0, min(prefix, limit))
        # the parser checks the 24-bit limit; the configured largest file is a refusal (3.2 rule 4, PB-SPEC-3)
        header, reason = pfh_mod.parse_pfh(buf, limit, pb_frame.OFFSET_LIMIT)
        if header is None and reason == pfh_mod.INCOMPLETE:
            return False
        if header is None or not header.header_sum_ok():
            self.count('pfh_bad')                   # [PB-13]: collect the header range again
            entry.meta['pfh_bad'] = int(entry.meta.get('pfh_bad', 0)) + 1
            self.store.forget(entry, 0, min(prefix, limit))
            if entry.meta['pfh_bad'] >= PFH_BAD_MAX:
                self.store.drop(entry.key)
            return False
        if header.file_number != entry.meta['file_id']:
            log_throttled(logger, logging.INFO, ('pacsat_fid', entry.key),
                          f'PACSAT: {entry.key}: header file number 0x{header.file_number:08X} '
                          f'differs from the frames ([PB-12])')
        verdict = self._rules(cfg, entry, header, now)
        if verdict:
            self.count('refused_' + verdict)
            self.refused[entry.key] = now + int(cfg['rx_refused_keep_h']) * 3600
            self.store.drop(entry.key)
            return False
        entry.meta.update(state='active', file_size=header.file_size, body_offset=header.body_offset,
                          file_type=header.file_type, pfh_head=header.raw[:_CREATE_AT + 4].hex(),
                          name=file_name(header, entry.meta['file_id']))
        entry.dirty = True
        end = entry.intervals.end()
        if end > header.file_size:
            self.store.forget(entry, header.file_size, end)        # [PB-20]
        try:
            self.store.materialize(entry)                           # now on the disk, at most file_size
        except OSError as ex:
            log_throttled(logger, logging.WARNING, ('pacsat_store', entry.key),
                          f'PACSAT: {entry.key} not stored: {ex!r}')
            self.count('store_error')
            self.store.drop(entry.key)
            return False
        return True

    def _rules(self, cfg: dict, entry, header, now: float) -> str:
        """ '' = accept, else the reason (spec 3.2, first match decides) """
        call = base_call(entry.meta.get('source', ''))
        deny = {base_call(c) for c in cfg.get('pb_rx_deny_calls') or ()}
        allow = {base_call(c) for c in cfg.get('pb_rx_allow_calls') or ()}
        if call in deny or (allow and call not in allow):
            return 'call'
        if header.file_size > int(cfg['pb_rx_max_size']):
            return 'size'
        if header.file_type in set(int(t) for t in cfg.get('pb_rx_deny_types') or ()):
            return 'type'
        if header.expire_time and header.expire_time < now:
            return 'expired'
        budget = int(cfg['pb_store_budget'])
        if self._disk_low() or \
                self._active_bytes() + self.quarantine_bytes() + header.file_size > budget:
            return 'store'
        active = sum(1 for e in self.store.entries.values() if e.meta.get('state') == 'active')
        if active >= int(cfg['pb_rx_max_active']):
            return 'active'
        return ''

    def _limit_provisional(self, keep: str, budget: int):
        """ provisional keys over rx_unknown_budget: the oldest go first (spec 3.1 step 4) """
        while self._provisional_bytes() > budget:
            prov = [e for e in self.store.entries.values() if e.meta.get('state') == 'provisional']
            if not prov:
                return
            oldest = min(prov, key=lambda e: (e.key == keep, e.meta.get('first', 0)))
            self.count('provisional_budget')
            self.store.drop(oldest.key)
            if oldest.key == keep:
                return

    # ================================================================ completion
    def _complete(self, entry, now: float):
        size = int(entry.meta['file_size'])
        data = self.store.read(entry, 0, size)
        if len(data) != size:
            self.count('store_error')
            return
        header, _reason = pfh_mod.parse_pfh(data, int(self.cfg()['pfh_max']), 0)
        if header is None or not header.header_sum_ok():
            self.count('pfh_bad')
            self.store.forget(entry, 0, int(entry.meta.get('body_offset', 0)) or size)
            entry.meta['state'] = 'provisional'
            return
        body = data[header.body_offset:]
        digest = hashlib.sha256(body).digest()
        if pfh_mod.sum16(body) != header.body_sum or (header.sha256 and header.sha256 != digest):
            self.count('body_bad')                  # [PB-19]: body again, header kept
            self.store.forget(entry, header.body_offset, size)
            return
        self._store_file(entry, header, body, digest.hex(), now)

    def _store_file(self, entry, header, body: bytes, sha_hex: str, now: float):
        index = self.index()
        source = entry.meta.get('source', '')
        known = index.get(sha_hex)
        if isinstance(known, dict) and os.path.isfile(str(known.get('path', ''))):
            self.count('duplicate')
            path = known['path']
        else:                   # new, or the sysop deleted the earlier copy: keep this one (Security-260 S4)
            folder = os.path.join(self.in_dir, base_call(source) or 'NOCALL')
            os.makedirs(folder, exist_ok=True)
            path = _unique(folder, file_name(header, entry.meta['file_id']))
            try:
                with open(path, 'xb') as fh:
                    fh.write(body)
                with open(path + '.pfh.json', 'w', encoding='utf-8') as fh:
                    json.dump(dict(header.to_dict(), heard_from=source, port=entry.meta.get('port'),
                                   received=int(now), sha256_body=sha_hex), fh, indent=1)
            except OSError as ex:
                log_throttled(logger, logging.WARNING, ('pacsat_store', entry.key),
                              f'PACSAT: {entry.key} not stored: {ex!r}')
                self.count('store_error')
                return
            index[sha_hex] = dict(path=path, size=len(body), time=int(now))
            self._save_index()
            self.count('complete')
            logger.info(f'PACSAT: received {os.path.basename(path)} ({len(body)} B) from {source}')
        entry.meta.update(state='complete', done=now, path=path)
        entry.dirty = True
        self.store.drop_part(entry.key)
        entry.intervals.pairs = []
        self.store.flush(entry)
        self._history(source, os.path.basename(path), len(body), path)

    def _history(self, source: str, name: str, size: int, path: str):
        try:
            if self._history_fn is not None:
                self._history_fn(source, name, size, path)
                return
            from ax25.ax25_ft import ft_history
            ft_history.record_entry(call=source, name=name, proto='PACSAT', size=size, path=path, direct=False)
        except Exception as ex:             # the history must never stop reception
            logger.warning(f'PACSAT: history entry failed: {ex!r}')

    # ================================================================ housekeeping
    def housekeeping(self, now: float = None, cfg: dict = None):
        """ flush and cleanup when due (called after each frame; the Testwache clock calls it every second) """
        now = self._now() if now is None else now
        cfg = self.cfg() if cfg is None else cfg
        if now >= self._next_flush:
            self._next_flush = now + FLUSH_EVERY_S
            self.store.flush()
        if now >= self._next_clean:
            self._next_clean = now + CLEAN_EVERY_S
            self.cleanup(cfg, now)
        if self.planner is not None and cfg.get('pb_req_enabled') and cfg.get('pb_rx_enabled'):
            with self._lock:
                self.planner.tick(cfg, list(self.store.entries.values()), now)

    def cleanup(self, cfg: dict = None, now: float = None):
        """ timeouts, keep days, refused memory, budget (spec 3.3) """
        cfg = self.cfg() if cfg is None else cfg
        now = self._now() if now is None else now
        with self._lock:
            keep_s = int(cfg['pb_part_keep_days']) * 86400
            unknown_s = int(cfg['rx_unknown_keep_min']) * 60
            for key, entry in list(self.store.entries.items()):
                state = entry.meta.get('state')
                last = float(entry.meta.get('last', 0) or 0)
                if state == 'provisional' and now - last > unknown_s:
                    self.count('provisional_timeout')
                    self.store.drop(key)
                elif state == 'active' and now - last > keep_s:
                    self.count('active_timeout')
                    self.store.drop(key)
                elif state == 'complete' and now - float(entry.meta.get('done', last) or last) > keep_s:
                    self.store.drop(key)
                elif state not in ('provisional', 'active', 'complete'):
                    self.store.drop(key)
            for key, until in list(self.refused.items()):
                if until <= now:
                    del self.refused[key]
            budget = int(cfg['pb_store_budget'])
            while self._active_bytes() + self.quarantine_bytes() > budget:
                active = [e for e in self.store.entries.values() if e.meta.get('state') == 'active']
                if not active:
                    break
                oldest = min(active, key=lambda e: e.meta.get('last', 0))
                self.count('budget_drop')
                self.store.drop(oldest.key)


    # ================================================================ stage 4: display and control
    def _note_dir(self, port_id, source: str, payload, now: float):
        """ a heard directory frame (TNN layout, 2.6): name and size for the list of heard servers, in memory only
            and only while receiving is on """
        cfg = self.cfg()
        if not cfg.get('pb_rx_enabled') or str(port_id) not in [str(p) for p in cfg.get('pb_rx_ports') or ()]:
            return
        entry, _reason = pb_frame.parse_dir(payload)
        if entry is None or entry.offset != 0:
            return
        header, _reason = pfh_mod.parse_pfh(entry.data + pfh_mod.END_ITEM, int(cfg['pfh_max']),
                                            pb_frame.OFFSET_LIMIT)
        if header is None:
            return
        where = (str(port_id), str(source or '').upper())
        if where not in self.heard_dir and len(self.heard_dir) >= DIR_MAX_SERVERS:
            oldest = min(self.heard_dir, key=lambda k: max((v[2] for v in self.heard_dir[k].values()), default=0))
            del self.heard_dir[oldest]
        files = self.heard_dir.setdefault(where, {})
        if entry.file_id not in files and len(files) >= DIR_MAX_FILES:
            del files[min(files, key=lambda k: files[k][2])]
        files[entry.file_id] = (file_name(header, entry.file_id), int(header.file_size - header.body_offset), now)

    def snapshot(self, limit: int = SNAP_MAX) -> dict:
        """ plain data for the display: keys in work, received files, heard servers, counters """
        with self._lock:
            keys, servers = [], {}
            for entry in list(self.store.entries.values()):
                meta = entry.meta
                where = (str(meta.get('port', '')), str(meta.get('source', '')))
                servers[where] = max(servers.get(where, 0.0), float(meta.get('last', 0) or 0))
                if meta.get('state') not in ('provisional', 'active') or len(keys) >= limit:
                    continue
                size = int(meta.get('file_size') or 0)
                keys.append(dict(key=entry.key, source=where[1], port=where[0], file_id=int(meta.get('file_id', 0)),
                                 state=meta.get('state'), name=str(meta.get('name', '')), size=size,
                                 have=int(entry.intervals.present()),
                                 holes=len(entry.intervals.missing(0, size)) if size else -1,
                                 last=float(meta.get('last', 0) or 0)))
            if self.planner is not None:
                for where, last in self.planner.server_seen.items():
                    servers[where] = max(servers.get(where, 0.0), float(last))
            for where, files in self.heard_dir.items():
                servers[where] = max([servers.get(where, 0.0)] + [v[2] for v in files.values()])
            received = []
            for sha, row in sorted(self.index().items(), key=lambda kv: -int(kv[1].get('time', 0) or 0))[:limit]:
                path = str(row.get('path', ''))
                received.append(dict(call=os.path.basename(os.path.dirname(path)), name=os.path.basename(path),
                                     size=int(row.get('size', 0) or 0), time=float(row.get('time', 0) or 0),
                                     sha256=str(sha)))
            heard = []
            for (port, call), last in sorted(servers.items(), key=lambda kv: -kv[1])[:limit]:
                files = self.heard_dir.get((port, call), {})
                heard.append(dict(call=call, port=port, last=last,
                                  files=[dict(file_id=fid, name=v[0], size=v[1])
                                         for fid, v in sorted(files.items())][:DIR_MAX_FILES]))
            return dict(keys=keys, received=received, servers=heard, counters=dict(self.counters))

    def forget(self, key: str) -> bool:
        """ a key in work (or refused) is dropped: its part file goes; a later frame starts it again """
        with self._lock:
            found = key in self.refused or self.store.get(key) is not None
            self.refused.pop(key, None)
            if self.store.get(key) is not None:
                self.store.drop(key)
            if self.planner is not None:
                self.planner.plans.pop(key, None)
            return found

    def delete_received(self, call: str, name: str) -> bool:
        """ a received file of the index (never a free path): the file, its .pfh.json and the index entry """
        with self._lock:
            index = self.index()
            root = os.path.realpath(self.in_dir)
            for sha, row in list(index.items()):
                path = str(row.get('path', ''))
                if os.path.basename(path) != name or os.path.basename(os.path.dirname(path)) != call:
                    continue
                real = os.path.realpath(path)
                if os.path.dirname(os.path.dirname(real)) != root:
                    return False                    # not below data/ft_pacsat/in/<call>/: never touched
                for victim in (real, real + '.pfh.json'):
                    try:
                        os.remove(victim)
                    except FileNotFoundError:
                        pass                        # already gone: the index entry goes anyway
                del index[sha]
                self._save_index()
                return True
            return False

    def request_now(self, key: str) -> str:
        """ plan a hole request for this key at once (no idle wait, no random delay); the gap, the hourly limit and
            the channel rules stay. '' = planned, else the reason """
        with self._lock:
            cfg = self.cfg()
            entry = self.store.get(key)
            if self.planner is None:
                return 'pb_req_no_link'
            if not cfg.get('pb_req_enabled') or not cfg.get('pb_rx_enabled'):
                return 'pb_req_off'
            if entry is None or entry.meta.get('state') not in ('provisional', 'active'):
                return 'pb_req_no_key'
            if str(entry.meta.get('port')) not in {str(p) for p in cfg.get('pb_req_ports') or ()}:
                return 'pb_req_port_off'
            return self.planner.request_now(dict(REQ_DEFAULTS, **cfg), entry, self._now())

    def state(self, source: str, port_id, file_id: int):
        """ 'provisional' | 'refused' | 'active' | 'complete' | None (unknown or forgotten) """
        key = key_name(port_id, str(source or '').upper(), file_id)
        with self._lock:
            if key in self.refused:
                return 'refused'
            entry = self.store.get(key)
            return entry.meta.get('state') if entry is not None else None


def file_name(header, file_id: int) -> str:
    """ name in the quarantine: user file name (0x26), else name.ext, else pacsat_<id> - sanitised (spec 3.4) """
    from ax25.ax25_ft.ft_rx_guard import sanitize_filename
    for raw in (header.user_file_name, (header.name + ('.' + header.ext if header.ext else '')).encode('latin-1')):
        name = sanitize_filename(bytes(raw)) if raw else ''
        if name:
            return name
    return f'pacsat_{file_id & 0xFFFFFFFF:08x}'


def _unique(folder: str, name: str) -> str:
    """ a path that does not exist yet: 'a.txt', 'a_1.txt', ... (an existing file is never overwritten) """
    base, ext = os.path.splitext(name)
    path = os.path.join(folder, name)
    n = 0
    while os.path.exists(path) or os.path.exists(path + '.pfh.json'):
        n += 1
        path = os.path.join(folder, f'{base}_{n}{ext}')
    return path


# ==================================================================== Testwache contract
class ContractReceiver:
    """
    The receiver as tests/pacsat_spec_adapter.py (DEV-Testwache) wants it: no GUI, no port, a virtual clock.
    send, mycall, paclen and rng are for stage 2 (requests); receiving alone never calls send ([PB-21]).
    The quiet time of a port is measured from the frames fed (any PID, not of our own call).
    """

    def __init__(self, cfg: dict, clock, send, data_dir: str, mycall: str = '', paclen=None, rng=None,
                 disk_low=None, history=None):
        self.cfg = dict(RX_DEFAULTS, **(cfg or {}))
        self.clock = clock
        self.send = send
        self.mycall = mycall
        self.paclen = dict(paclen or {})
        self.rng = rng
        self.history = []
        self._heard = {}                # port -> time of the last foreign frame
        self._connected = {}            # port -> a connected frame waits
        self.rx = PacsatReceiver(os.path.join(data_dir, 'ft_pacsat'), cfg_fn=lambda: self.cfg, now_fn=clock,
                                 history_fn=history or (lambda *entry: self.history.append(entry)),
                                 free_fn=disk_low or (lambda: False), own_calls_fn=lambda: [mycall] if mycall else [],
                                 link=self)

    # the link of the request planner (stage 2)
    def quiet(self, port) -> float:
        heard = self._heard.get(str(port))
        return float('inf') if heard is None else self.clock() - heard

    def connected(self, port) -> bool:
        return bool(self._connected.get(str(port)))

    def paclen_of(self, port) -> int:
        return int(self.paclen.get(str(port)) or self.paclen.get(port) or 0)

    def feed(self, src: str, dest: str, pid: int, info: bytes, port='0', ui: bool = True, digis=()):
        if base_call(src) != base_call(self.mycall):
            self._heard[str(port)] = self.clock()
        self.rx.on_frame(port, src, dest, pid, 'UI' if ui else 'I', info)

    def housekeeping(self):
        self.rx.housekeeping()

    def state(self, src: str, port, file_id: int):
        return self.rx.state(src, port, file_id)

    def counters(self) -> dict:
        return dict(self.rx.counters)

    def connected_pending(self, port, flag: bool):
        """ stage 2 (3.5.4): requests wait while a connected frame waits on the port """
        self._connected[str(port)] = bool(flag)


def make_receiver(cfg: dict, clock, send, data_dir: str, mycall: str = 'MD1XYZ', paclen=None, rng=None):
    return ContractReceiver(cfg, clock, send, data_dir, mycall, paclen, rng)


# ==================================================================== port entry
QUEUE_MAX = 1000                    # frames waiting for the worker; more are dropped (counted, logged throttled)
IDLE_TICK_S = 10                    # housekeeping of the worker without frames
REQ_TICK_S = 1                      # ... while hole requests are on (the planner's clock, 3.5)

_RX = None
_RX_LOCK = threading.Lock()


def receiver() -> PacsatReceiver:
    """ the receiver of this process; built (state files loaded) in the worker thread, never in a port thread """
    global _RX
    with _RX_LOCK:
        if _RX is None:
            handler = _HANDLER()
            link = None
            if handler is not None:
                from ax25.ax25_ft.pacsat.pb_link import PortLink
                link = PortLink(handler)
            _RX = PacsatReceiver(link=link)
        return _RX


_SRV = None


def server():
    """ the PACSAT server of this process (stage 3; it sends only with pb_tx_enabled), built in the worker """
    global _SRV
    with _RX_LOCK:
        if _SRV is None:
            from ax25.ax25_ft.pacsat.pb_link import PortLink, security_report
            from ax25.ax25_ft.pacsat.pb_tx import PacsatServer
            from ax25.ax25_ports.telnet.own_calls import own_station_calls
            handler = _HANDLER()
            _SRV = PacsatServer(link=PortLink(handler) if handler is not None else None,
                                own_calls=own_station_calls, report=security_report)
        return _SRV


def _no_handler():
    return None


_HANDLER = _no_handler                 # weak reference to the PoPT handler of the ports (set by ui_rx)


def _remember_handler(popt_handler):
    """ the first handler that hands a frame in is the one the request planner sends through """
    global _HANDLER
    if popt_handler is None or _HANDLER() is not None:
        return
    import weakref
    try:
        _HANDLER = weakref.ref(popt_handler)
    except TypeError:
        _HANDLER = _no_handler


class RxWorker:
    """
    The port thread only copies a frame into a bounded queue (Security-260 S1/S2): loading the states, writing part
    files, JSON states and received files happen in this one worker thread, never in a port's receive thread.
    """

    def __init__(self, rx_fn=receiver, start: bool = True, maxsize: int = QUEUE_MAX, srv_fn=None):
        self._rx_fn = rx_fn
        self._srv_fn = srv_fn           # the server of stage 3 (rx_worker: pb_tx server), None in tests
        self.queue = queue.Queue(maxsize=maxsize)
        self.dropped = 0
        self._thread = None
        if start:
            self._thread = threading.Thread(target=self._run, name='PACSAT-RX', daemon=True)
            self._thread.start()

    def offer(self, item: tuple) -> bool:
        """ (port_id, from, to, pid, ctl, payload bytes); False if the queue is full (frame dropped) """
        try:
            self.queue.put_nowait(item)
            return True
        except queue.Full:
            self.dropped += 1
            log_throttled(logger, logging.WARNING, ('pacsat_queue',),
                          f'PACSAT: receive queue full, frames dropped ({self.dropped})')
            return False

    def process_one(self, timeout: float = IDLE_TICK_S) -> bool:
        """ one frame (True) or, after timeout without one, the housekeeping (False); never raises """
        try:
            item = self.queue.get(timeout=timeout)
        except queue.Empty:
            item = None
        try:
            rx = self._rx_fn()
            if item is None:
                rx.housekeeping()
            else:
                rx.on_frame(*item)
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('pacsat_rx',), f'PACSAT: receive error: {ex!r}', exc_info=True)
        if self._srv_fn is not None:
            try:
                srv = self._srv_fn()
                if item is not None:
                    srv.on_frame(*item)
                srv.housekeeping()          # also while frames come: bursts must not wait for a silent channel
            except Exception as ex:
                log_throttled(logger, logging.ERROR, ('pacsat_tx',), f'PACSAT: server error: {ex!r}', exc_info=True)
        return item is not None

    @staticmethod
    def _tick_s() -> float:
        try:
            from ax25.ax25_ft.ft_rx_guard import load_ft_cfg
            cfg = load_ft_cfg()
            return REQ_TICK_S if cfg.get('pb_req_enabled') or cfg.get('pb_tx_enabled') else IDLE_TICK_S
        except Exception:  # noqa: BLE001 - config not readable: the slow tick (housekeeping only)
            return IDLE_TICK_S

    def _run(self):
        while True:
            self.process_one(self._tick_s())


_WORKER = None


def rx_worker() -> RxWorker:
    global _WORKER
    with _RX_LOCK:
        if _WORKER is None:
            _WORKER = RxWorker(srv_fn=server)
        return _WORKER


def start_service(popt_handler) -> bool:
    """ for the core (once at the start and then now and again, e.g. from its tasker): starts the worker when any
        PACSAT switch is on, so a server also broadcasts on a channel where no PACSAT frame was heard yet.
        Cheap and idempotent; never raises. True if the worker runs. """
    try:
        from ax25.ax25_ft.ft_rx_guard import load_ft_cfg
        cfg = load_ft_cfg()
        if not (cfg.get('pb_rx_enabled') or cfg.get('pb_tx_enabled')):
            return _WORKER is not None
        _remember_handler(popt_handler)
        rx_worker()
        return True
    except Exception as ex:
        log_throttled(logger, logging.ERROR, ('pacsat_start',), f'PACSAT: start failed: {ex!r}', exc_info=True)
        return False


def frame_pid(conf: dict) -> int:
    try:
        return int(str(conf.get('pid_hex', '0') or '0'), 16)
    except ValueError:
        return 0


def ui_rx(popt_handler, port_id, conf: dict) -> bool:
    """ a received UI frame (port thread): checked, copied, queued - no disk access here. Never raises;
        False: the frame goes on to the other UI handlers. """
    try:
        pid = frame_pid(conf)
        if pid not in pb_frame.PIDS:
            return False
        from ax25.ax25_ft.ft_rx_guard import load_ft_cfg
        cfg = load_ft_cfg()
        if not cfg.get('pb_rx_enabled') and not cfg.get('pb_tx_enabled'):
            return False
        _remember_handler(popt_handler)
        rx_worker().offer((port_id, str(conf.get('from_call_str', '')), str(conf.get('to_call_str', '')), pid,
                           str(conf.get('ctl_flag', '')), bytes(conf.get('payload', b'') or b'')))
    except Exception as ex:
        log_throttled(logger, logging.ERROR, ('pacsat_rx', port_id), f'PACSAT: receive error: {ex!r}',
                      exc_info=True)
    return False


def monitor_text(conf: dict) -> str:
    """ monitor line of a PACSAT frame, '' if not one or ft_cfg.pb_monitor is off """
    pid = frame_pid(conf)
    if pid not in pb_frame.PIDS:
        return ''
    try:
        from ax25.ax25_ft.ft_rx_guard import load_ft_cfg
        if not load_ft_cfg().get('pb_monitor'):
            return ''
        return pb_frame.describe(pid, conf.get('to_call_str', ''), conf.get('payload', b''))
    except Exception as ex:
        log_throttled(logger, logging.WARNING, ('pacsat_mon',), f'PACSAT: monitor text failed: {ex!r}')
        return ''
