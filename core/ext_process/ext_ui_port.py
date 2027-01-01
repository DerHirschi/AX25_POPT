"""
S2 facade of the external programs (Dire Wolf instances, core/ext_process; core/ui_port/REGISTRIEREN.md).
For the Dire Wolf tab of the port settings (gui/settings/port_settings/direwolf_views.py) and the port delete
(gui/settings/guiPortSettings.py, U8), so they need no live ExtProcessManager (CONFIG>KOORDINATION-140 B 6/7).

    ext.instance   query, admin: state of one instance (ExtProcessInstance.snapshot()) and its last log lines;
                   with since >= 0 (the Direwolf monitor) the new lines after that sequence number. From the net
                   (SECURITY>DIREWOLF-35, the remote monitor): every log line, last_error and note with secrets '***'
                   always (also 'user <call> pass <code>', IGLOGIN), addresses as in error texts: plain with the
                   switch gui.error_addresses_plain on (default) or a gate (standing), else '***' (SECURITY>DIREWOLF-36)
    ext.release    command, admin, slow: the instance goes when no port names it any more (release_port_instance)
    ext.start / ext.stop / ext.restart   command, admin, slow (name): the buttons of the Dire Wolf tab (R56,
                   DEV-Config); stop waits for the program (stop time of the instance)
    ext.end_leftover   command, admin, slow (name, pid): ends the leftover program the sysop confirmed - only if pid
                   is still the leftover of name (ExtProcessManager.end_leftover checks PID, start time and program)

For the Dire Wolf page, so it touches no file and runs no program on the computer of the GUI (CONFIG-94/95/97):
    ext.dw_conf    query, admin, slow (path): the parts of an own direwolf.conf PoPT reads (KISS port, channels,
                   GPIO pins, warnings) - never its text. NEVER a network query (tests/test_ui_port_s2_security
                   NET_QUERIES): from the network it would probe any file of this computer
    ext.dw_env     query, admin: PTT types and platform of the core's computer
    ext.dw_check   query, admin, slow (inst): the file checks of an instance (program there, executable, nobody
                   else may change it; the conf readable) - only the reasons, no resolved paths
    ext.dw_audio   query, admin, slow: the capture devices ('arecord -l') and, for the TX device (R77), the playback
                   devices ('aplay -l'): fixed argv, no shell, 3 s each; one at a time, the answer is kept a few seconds

Receive quality (DW_EMPFANGSGUETE, P99): frozen answers for the MH list and the station view (DEV-GUI-2):
    ext.rx_quality query, admin (call, port): RxAggregate.summary() of that station on that port, or None
    ext.rx_cells   query, admin (port -1, since -1): the MH cells of every station with data, newest first, and a
                   version; with since == version cells is None (the MH list asks every 2 s)
    ext.rx_own_fec query, admin, slow (port): FX25TX / IL2PTX of the port's instance (gen or its own conf, the
                   values only, never its text) for the FX.25 / IL2P hint
    ext.rx_hints   query, admin (name): instance hints {kind: (count, last time, channel)} (level_high,
                   fx25_too_long, no_level, no_fx25, no_quiet_decode)

GPIO status (P182, core/ext_process/gpio_status.py; frame "GPIO status" of the Dire Wolf port):
    ext.gpio_status  query, admin, slow (port -1): the GPIO signals of a Dire Wolf port (PTT, DCD LED, TXINH of
                   Dire Wolf; PoPT's own DCD / PTT inputs) - state, since, changes, pin level. Read only: a pin
                   of Dire Wolf is never requested; levels by 'pinctrl get', fixed argv
    ext.gpio_state   query, viewer, also from the net (P182 F6, SECURITY>DIREWOLF-39): the same without pin
                   numbers, levels, instance: signal, on/off/?, since (s), a fixed hint key; never a program

Timing advice (P99 (2), core/ext_process/timing_advice.py; frame "Timing proposal" on the AX.25 tab of the port):
    ext.timing_advice  query, admin (port): {'rows': timing_advice.advise() of the port, 'txc': the port measures
                   its transmissions (TX confirmation runs), 'links': per-link data came (port.link_timing_stats)}.
                   Reads only memory of the running port, no file, no program; numbers and row keys only
    ext.timing_auto_log   query, admin (port): the automatic changes of the port (timing_auto.TimingAuto.changes)
    ext.timing_auto_undo  command, admin (port, index): the old value of one automatic change back
                   Levels name who is heard how strongly: sysop (admin) only (user decision 25.12.); no file,
                   no program, frozen plain data. local_only as every admin query: a remote sysop reads them,
                   operator and viewer from the net do not (SECURITY>DIREWOLF-6).

admin: the program's output and its state name ports and addresses. Everything local_only (S3: DEV-Security).
Tk-free, Python >= 3.8.
"""
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import threading
import time

from cfg.logger_config import logger
from core.ext_process.fec_airtime import fec_args  # noqa: F401  (moved there, R82; the name stays here)
from core.ui_port import leaks
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query

GPIO_STATUS_PORTS_MAX = 32  # ports of one ext.gpio_status answer at most
GPIO_STATE_CACHE_S = 1.0    # ext.gpio_state: one answer for every client this long
RX_CELLS_MAX = 500          # MH cells of one answer at most (ext.rx_cells)
LOG_LINES_MAX = 1000        # lines of one answer at most (the ring of an instance holds 500)
PATH_MAX = 4096             # characters of a path argument
CONF_MAX_BYTES = 1024 * 1024
INST_MAX_BYTES = 16 * 1024  # an instance config in its wire form (ext.dw_check)
INST_LIST_MAX = 64          # items of a list in it (extra_args, restart_backoff)
AUDIO_TIMEOUT_S = 3.0
AUDIO_OUT_MAX = 64 * 1024   # bytes of 'arecord -l' output read
AUDIO_LINES_MAX = 512
AUDIO_DEVICES_MAX = 64
AUDIO_CACHE_S = 5.0


def _cfg():
    from cfg.popt_config import POPT_CFG      # late: as core/ui_port/cfg_port.py
    return POPT_CFG


def _manager(core):
    get = getattr(core, 'get_ext_process', None)
    return get() if callable(get) else None


# SECURITY>DIREWOLF-35: what the program writes may hold its APRS-IS login - Dire Wolf's "user <call> pass <code>"
# and the IGLOGIN line of its conf - and a password the way 'pw=' or 'password: x' write it (leaks._SECRET_PAIR)
# SECURITY>DIREWOLF-37: also 'passcode: n', 'passcode=n', "'passcode': 'n'"
_PASSCODE = re.compile(r'(?i)(?<![\w-])(pass(?:code)?[\'"]?\s*[=:]?\s*[\'"]?)(-?\d+)')
_IGLOGIN = re.compile(r'(?i)(?<![\w-])(IGLOGIN\s+\S+\s+)(\S+)')
_PASSWORD_WORD = re.compile(r'(?i)(?<![\w-])(passw(?:or)?d\s+)(?![=:])(\S+)')
STATE_TEXTS = ('last_error', 'note')         # the free texts of a snapshot


def mask_line(text: str, plain_addresses: bool = False) -> str:
    """ a line of the program for a network client: secrets '***' always, addresses (IPv4/IPv6 with port, host
        names) '***' unless plain_addresses (a gate); paths and port numbers stay """
    text = str(text)
    text = leaks._SECRET_PAIR.sub(lambda m: m.group(1) + m.group(2) + leaks.REDACTED, text)
    for pattern in (_PASSCODE, _IGLOGIN, _PASSWORD_WORD):
        text = pattern.sub(lambda m: m.group(1) + leaks.REDACTED, text)
    return text if plain_addresses else leaks.mask_addresses(text)


def _remote_view(core, client):
    """ (remote, plain addresses) of the asking client: a client the registry does not know counts as remote
        (fail closed). Addresses plain as in the error texts (KOORDINATION>SECURITY-214, SECURITY>DIREWOLF-36): the
        switch gui.error_addresses_plain on (default; a read error counts as off), or else the standing gate of an
        admin on a safe transport. A single granted reveal is not seen here: '***' then (fail closed) """
    try:
        from core.ui_port import net_admin, net_chan, secret_gate
        rec = net_chan.client_rec(core, client)
        origin = getattr(rec, 'origin', '') if rec is not None else ''
        if rec is not None and origin == 'local':
            return False, True
        if net_admin.error_addresses_plain():
            return True, True
        return True, secret_gate.standing(rec, origin, getattr(rec, 'role', '')) is not None
    except Exception:       # noqa: BLE001  fail closed: remote, masked
        return True, False


def _state_out(state, remote, plain):
    state = dict(state)
    if remote:
        for key in STATE_TEXTS:
            if isinstance(state.get(key), str):
                state[key] = mask_line(state[key], plain)
    return state


@query('ext.instance', role='admin', args={'name': str, 'lines': (int, 200), 'since': (int, -1)}, local_only=True,
       with_client=True)
def _instance(core, client, name, lines, since=-1):
    """ one external program by its instance name: {found, state, log}; state is the manager's snapshot of it
        (state, own, ready, pid, uptime, last_rc, last_error, restarts, ...) or None, log its last lines.
        since >= 0 (the Direwolf monitor, P172 S5): log holds the lines after that sequence number instead (at most
        lines of them) and 'slice' {next_seq, skipped, reset, entries [[seq, gen, level, text]]} """
    if not 0 <= lines <= LOG_LINES_MAX:
        raise ValueError(f'lines: 0..{LOG_LINES_MAX}')
    mgr = _manager(core)
    inst = mgr.get_instance(name) if (mgr is not None and name) else None
    if inst is None:
        return {'found': False, 'state': None, 'log': []}
    remote, plain = _remote_view(core, client)
    out = {'found': True, 'state': _state_out(inst.snapshot(), remote, plain)}
    if since < 0:
        log = [str(line) for line in inst.get_log(lines)]
        out['log'] = [mask_line(line, plain) for line in log] if remote else log
        return out
    sl = inst.get_log_since(since, lines)
    entries = [[int(e.seq), int(e.gen), str(e.level), mask_line(e.text, plain) if remote else str(e.text)]
               for e in sl.entries]
    out['log'] = [e[3] for e in entries]
    out['slice'] = {'next_seq': int(sl.next_seq), 'skipped': int(sl.skipped), 'reset': bool(sl.reset),
                    'entries': entries}
    return out


def _rx_service():
    from core.ext_process.core_setup import get_rx_quality      # late: no service without instances
    return get_rx_quality()


@query('ext.rx_quality', role='admin', args={'call': str, 'port': int}, local_only=True)
def _rx_quality(core, call, port):
    """ receive quality of one station on one port (frozen dict) or None (no service, no data) """
    if not call or len(call) > 9:
        return None
    svc = _rx_service()
    return svc.aggregate.summary(call.upper(), port) if svc is not None else None


@query('ext.rx_cells', role='admin', args={'port': (int, -1), 'since': (int, -1)}, local_only=True)
def _rx_cells(core, port, since):
    """ the MH cells of the receive quality: {version, cells}. cells [{call, port, last_level, last_fec}], newest
        first, at most RX_CELLS_MAX; port -1 = every port. With since == version (nothing new) cells is None """
    svc = _rx_service()
    if svc is None:
        return {'version': 0, 'cells': []}
    version, cells = svc.aggregate.cells(None if port < 0 else port, RX_CELLS_MAX)
    return {'version': version, 'cells': None if since == version else cells}


@query('ext.rx_own_fec', role='admin', args={'port': int}, slow=True, local_only=True)
def _rx_own_fec(core, port):
    """ own FEC transmit of a Dire Wolf port for the FX.25 / IL2P hint: {fx25tx, il2ptx, source}. fx25tx 0 = off,
        il2ptx -1 = off, None = not known; source 'gen' (conf written by PoPT), 'conf' (own conf) or None
        (R82: the reading moved to fec_airtime.own_fec, the port's air time uses it too) """
    from core.ext_process import dw_version, fec_airtime
    pcfg = (_cfg().get_port_CFGs() or {}).get(port) or {}
    return fec_airtime.own_fec(pcfg, _cfg().get_ext_process_cfg() or [], lambda path: read_conf_plain(path)[0],
                               dw_version.of)


@query('ext.rx_hints', role='admin', args={'name': str}, local_only=True)
def _rx_hints(core, name):
    """ hints of one instance: {kind: [count, last time, channel]} ({} without service) """
    svc = _rx_service()
    return {k: list(v) for k, v in svc.hints(name).items()} if (svc is not None and name) else {}


def _live_port(core, port):
    get = getattr(core, 'get_all_ports', None)
    try:
        ports = get() if callable(get) else None
    except Exception:           # the port manager is not up (start, end): no live data
        return None
    return ports.get(port) if isinstance(ports, dict) else None


@query('ext.timing_advice', role='admin', args={'port': int}, local_only=True)
def _timing_advice(core, port):
    """ P99 (2) timing proposals of one port: rows of timing_advice.advise() (row key, current, proposed, state,
        why, basis), from the measurements of its TX confirmation and, if the port offers it, per-link data """
    from core.ext_process import timing_advice as ta
    pcfg = (_cfg().get_port_CFGs() or {}).get(port) or {}
    return ta.collect(pcfg, _live_port(core, port), time.monotonic())


@query('ext.gpio_status', role='admin', args={'port': (int, -1)}, slow=True, local_only=True)
def _gpio_status(core, port):
    """ P182 status (core/ext_process/gpio_status): {'ports': [port_status()]} of one port, or with port -1 of every
        port with a Dire Wolf of PoPT or a GPIO input of its own (at most GPIO_STATUS_PORTS_MAX). Read only: Dire
        Wolf's lines, PoPT's edges, pin levels by 'pinctrl get' (slow: a program, at most every 0.5 s) """
    return {'ports': _gpio_ports(core, port)}


def _gpio_ports(core, port, cached_only=False):
    """ port_status() of one port, or (port -1) of every port with a Dire Wolf of PoPT or an input of its own """
    from core.ext_process import gpio_status
    from poptGPIO.edge_service import dcd_gpio_cfg, get_edge_inputs, ptt_gpio_cfg
    pcfgs = _cfg().get_port_CFGs() or {}
    ext_cfgs = _cfg().get_ext_process_cfg() or []
    if port >= 0:
        ids = [port] if port in pcfgs else []
    else:
        ids = [pid for pid, c in sorted(pcfgs.items(), key=lambda kv: str(kv[0])) if isinstance(c, dict) and
               (c.get('parm_ext_instance') or dcd_gpio_cfg(c) or ptt_gpio_cfg(c))][:GPIO_STATUS_PORTS_MAX]
    manager, edges, out = _manager(core), get_edge_inputs(), []
    for pid in ids:
        pcfg = pcfgs.get(pid) or {}
        live = _live_port(core, pid)
        inst = manager.get_instance(pcfg.get('parm_ext_instance')) if manager is not None and \
            pcfg.get('parm_ext_instance') else None
        running = None if inst is None else bool(inst.is_ready())
        out.append(gpio_status.port_status(pid, pcfg, ext_cfgs, getattr(live, '_txc', None), edges, running,
                                           cached_only=cached_only))
    return out


_gpio_state_cache = {}         # port arg -> (monotonic, answer): one answer for every client (SECURITY-39 KANN 1)
_gpio_state_lock = threading.Lock()


@query('ext.gpio_state', role='viewer', args={'port': (int, -1)}, local_only=False)
def _gpio_state(core, port):
    """ P182 F6 (user decision; SECURITY>DIREWOLF-39): the GPIO status for viewer and operator, also over the net -
        {'ports': [gpio_status.viewer_view()]}: signal, on/off/?, whole seconds since, a fixed hint key. No pin
        number, no level, no instance. Never starts a program (levels only from the cache ext.gpio_status filled),
        so not slow; one answer kept GPIO_STATE_CACHE_S for every client """
    from core.ext_process import gpio_status
    now = time.monotonic()
    with _gpio_state_lock:
        hit = _gpio_state_cache.get(port)
        if hit is not None and now - hit[0] < GPIO_STATE_CACHE_S:
            return hit[1]
    answer = {'ports': [gpio_status.viewer_view(p) for p in _gpio_ports(core, port, cached_only=True)]}
    with _gpio_state_lock:
        if len(_gpio_state_cache) > GPIO_STATUS_PORTS_MAX + 1:
            _gpio_state_cache.clear()
        _gpio_state_cache[port] = (now, answer)
    return answer


# ---------------------------------------------------------------------------- TX lock between ports (R83 N2)
def _dw_ports():
    """ {port id: (name, instance)} of the ports linked to a Dire Wolf of PoPT - the ports a rule may name """
    out = {}
    for pid, pcfg in (_cfg().get_port_CFGs() or {}).items():
        if isinstance(pid, int) and isinstance(pcfg, dict) and pcfg.get('parm_ext_instance'):
            out[pid] = (str(pcfg.get('parm_PortName', '') or ''), str(pcfg.get('parm_ext_instance')))
    return out


@query('ext.txlock', role='admin', local_only=False)
def _txlock(core):
    """ R83 N2 (P182 A): the rules of the TX lock between Dire Wolf ports and what they act on - {'rules': [...],
        'ports': [{'id', 'name', 'instance'}] (the ports a rule may name), 'active': bool (a rule switched on),
        'state': {port id: tx_lock state()} (only while active)}. Admin, also over the net (no secret: port numbers,
        names, numbers of the rules) """
    from cfg.txlock_cfg import rules_of
    from core.ext_process import tx_lock
    ports = _dw_ports()
    lock = tx_lock.ACTIVE
    return {'rules': rules_of(_cfg().get_txlock_cfg()),
            'ports': [{'id': pid, 'name': name, 'instance': inst} for pid, (name, inst) in sorted(ports.items())],
            'active': lock is not None,
            'state': {} if lock is None else {pid: lock.state(pid) for pid in sorted(ports)}}


def _rules_text(rules) -> str:
    """ the rules for the audit line, short and without secrets: '1,2 tx mutual 300/60000 on; ...' """
    return '; '.join(f"{','.join(map(str, r.get('ports') or []))} {r.get('events')} {r.get('direction')} "
                     f"{r.get('hold_ms')}/{r.get('max_ms')} {'on' if r.get('on', True) else 'off'}"
                     for r in rules or []) or 'none'


@command('ext.txlock_set', role='admin', local_only=False, args={'rules': list}, key='', with_client=True)
def _txlock_set(core, rules, client=None):
    """ R83 N2: the rules of the TX lock between Dire Wolf ports - checked (tx_lock.check_rules: only ports with a
        Dire Wolf of PoPT), stored, saved soon and taken at once (tx_lock.install). [] or only switched-off rules:
        the lock is off. Admin, also over the net (KOORDINATION DW-150: admin is enough, no remote_system, no step-up);
        audited as every command (S5) and with an audit line of the old and new rules """
    from cfg.txlock_cfg import RULE_KEYS, normalize_txlock_cfg
    from core.ext_process import tx_lock
    from core.ext_process.core_setup import apply_txlock
    raw = list(rules or [])
    errors = tx_lock.check_rules(raw, port_ids=list(_dw_ports()))
    errors += [f'txlock.rules[{i}]: unknown key {sorted(set(r) - set(RULE_KEYS))[0]!r}' for i, r in enumerate(raw)
               if isinstance(r, dict) and set(r) - set(RULE_KEYS)][:2]
    new = normalize_txlock_cfg({'rules': raw})
    if errors:
        raise JobFailed('; '.join(errors[:4]))
    cfg = _cfg()
    old = cfg.get_txlock_cfg()['rules']
    cfg.set_txlock_cfg(new)
    cfg.request_save()
    try:
        from core.security import get_security
        get_security().audit('ext', 'txlock_set', by=str(client or 'local'), old=_rules_text(old),
                             new=_rules_text(new['rules']))
    except Exception as ex:     # noqa: BLE001  the rules are set; the S5 audit of the command has it too
        logger.warning(f"Dire Wolf: TX lock audit line not written: {ex!r}")
    errors = apply_txlock(new)
    if errors:
        raise JobFailed('stored, not taken: ' + '; '.join(errors[:4]))
    logger.info(f"Dire Wolf: TX lock rules set ({len(new['rules'])}, "
                f"{sum(1 for r in new['rules'] if r['on'])} on)")


@query('ext.timing_auto_log', role='admin', args={'port': int}, local_only=True)
def _timing_auto_log(core, port):
    """ P99 (2) step 2: the automatic changes of one port, oldest first ({t, key, cfg_key, old, new, why, undo,
        undone}); [] without the automatic """
    from core.ext_process.core_setup import get_timing_auto
    auto = get_timing_auto()
    return auto.changes(port) if auto is not None else []


@query('ext.carrier', role='admin', local_only=False)
def _carrier(core):
    """ R83 N3: the carrier protection of the running ports - {'ports': [{'id', 'name', 'state', 'max_s', 'source',
        'dropped', 'trips', 'pause_s', 'ptt_s', 'last'}], 'limits': {...}} (ax25/ax25_ports/carrier_guard).
        Admin, also over the net (KOORDINATION, R83 N3; no secret: port numbers, names, seconds) """
    from ax25.ax25_ports import carrier_guard as cg
    names = {pid: str((c or {}).get('parm_PortName', '') or '')
             for pid, c in (_cfg().get_port_CFGs() or {}).items() if isinstance(c, dict)}
    ports = []
    for pid, guard in sorted(cg.guards().items()):
        ports.append(dict(guard.state(), id=int(pid), name=names.get(pid, '')))
    return {'ports': ports, 'limits': {'check_s': cg.CHECK_S, 'pause_s': cg.PAUSE_S, 'trips_lock': cg.TRIPS_LOCK,
                                       'trips_window_s': cg.TRIPS_WINDOW_S, 'range': list(cg.CARRIER_MAX_RANGE)}}


@command('ext.carrier_release', role='admin', local_only=False, args={'port_id': int}, key='port_id',
         with_client=True)
def _carrier_release(core, port_id, client=None):
    """ R83 N3: the sysop releases a port the carrier protection locked (3 trips in 600 s). Admin, also over the net;
        audited as every command (S5) and with its own audit line; a port that is not locked: JobFailed """
    from ax25.ax25_ports import carrier_guard as cg, port_events
    guard = cg.guard_of(port_id)
    if guard is None:
        raise JobFailed(f'port {port_id}: no carrier protection running')
    if not guard.release():
        raise JobFailed(f'port {port_id}: not locked')
    by = str(client or 'local')
    port_events.record(port_id, port_events.CARRIER_RELEASE, by)
    try:
        from core.security import get_security
        get_security().audit('port', 'carrier_release', port_id=int(port_id), by=by)
    except Exception as ex:     # noqa: BLE001  released; the S5 audit of the command has it too
        logger.warning(f"Port {port_id}: carrier release audit line not written: {ex!r}")
    logger.warning(f"Port {port_id}: carrier protection: sending released by {by}")


@command('ext.timing_auto_undo', role='admin', local_only=True, args={'port': int, 'index': int}, key='port')
def _timing_auto_undo(core, port, index):
    """ P99 (2) step 2: the old value of automatic change number index back (never over a value changed by hand) """
    from core.ext_process.core_setup import get_timing_auto
    auto = get_timing_auto()
    if auto is None:
        raise JobFailed('timing automatic not running')
    if not auto.undo(port, index):
        raise JobFailed('nothing to undo')
    return True


@command('ext.release', role='admin', slow=True, local_only=True, args={'name': str}, key='name')
def _release(core, name):
    """ the port of the instance was deleted or is no Dire Wolf port any more: when no port names it, the
        instance leaves the config ('ext_process') and the process manager, which stops an own program first
        (a foreign one is never touched). Slow: the stop waits for the program. """
    from core.ext_process.direwolf_setup import instance_in_use, release_port_instance
    cfg = _cfg()
    if not name:
        raise ValueError('name: empty')
    if instance_in_use(cfg, name):
        raise JobFailed(f'instance {name} is still used by a port')
    mgr = _manager(core)
    known = any(isinstance(i, dict) and i.get('name') == name for i in (cfg.get_ext_process_cfg() or []))
    if not known and (mgr is None or mgr.get_instance(name) is None):
        raise JobFailed(f'no instance {name}')
    release_port_instance(cfg, name, mgr, background=False)


def _instance_of(core, name):
    if not name:
        raise ValueError('name: empty')
    mgr = _manager(core)
    if mgr is None or mgr.get_instance(name) is None:
        raise JobFailed(f'no instance {name}')
    return mgr


@command('ext.start', role='admin', slow=True, local_only=True, args={'name': str}, key='name')
def _start(core, name):
    """ starts the program of an instance by hand (also after 'given up') """
    _instance_of(core, name).start(name)


@command('ext.stop', role='admin', slow=True, local_only=True, args={'name': str}, key='name')
def _stop(core, name):
    """ stops the program of an instance (own programs only; waits up to its stop time) """
    _instance_of(core, name).stop(name)


@command('ext.restart', role='admin', slow=True, local_only=True, args={'name': str}, key='name')
def _restart(core, name):
    """ stops and starts the program of an instance again """
    _instance_of(core, name).restart(name)


@command('ext.end_leftover', role='admin', slow=True, local_only=True, args={'name': str, 'pid': int}, key='name')
def _end_leftover(core, name, pid):
    """ ends the leftover program of an instance the sysop confirmed: only when pid is still that leftover """
    if pid <= 1:
        raise ValueError('pid: > 1')
    result = _instance_of(core, name).end_leftover(name, pid)
    if result != 'ended':
        raise JobFailed(f'leftover of {name} not ended: {result}')


# ------------------------------------------------------------------ Dire Wolf page (CONFIG-94/95/97)
def _reason_only(text: str) -> str:
    """ a check text without a path or OS error behind the reason ('exe: file not found: /x' -> 'exe: file not
        found'): the answer never names a resolved path, a folder or file contents """
    text = str(text)
    out = re.sub(r":\s*(?:/|~|[A-Za-z]:[\\/]|\\\\|\[Errno).*$", '', text).strip()
    if out != text and ' ' not in out:          # 'exe: [Errno 13] ...' -> 'exe: not readable'
        out += ': not readable'
    return out[:300]


def read_conf_plain(path: str):
    """ (text, reason): only a plain file (no link, no folder, no FIFO), at most CONF_MAX_BYTES. Public since R82
        (DEV-Core): TxConfirmPortMixin.tx_fec reads the own conf with it """
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return None, 'not found'
    except OSError:
        return None, 'not readable'
    if stat.S_ISLNK(st.st_mode):
        return None, 'a link, not a file'
    if not stat.S_ISREG(st.st_mode):
        return None, 'not a plain file'
    if st.st_size > CONF_MAX_BYTES:
        return None, 'too large'
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
    try:
        fd = os.open(path, flags)
    except OSError:
        return None, 'not readable'
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):      # swapped after the lstat
            return None, 'not a plain file'
        with os.fdopen(fd, 'rb') as f:
            fd = -1
            data = f.read(CONF_MAX_BYTES + 1)
    except OSError:
        return None, 'not readable'
    finally:
        if fd >= 0:
            os.close(fd)
    if len(data) > CONF_MAX_BYTES:
        return None, 'too large'
    return data.decode('utf-8', errors='replace'), ''


def _check_path(path) -> str:
    if not path or len(path) > PATH_MAX or '\x00' in path:
        raise ValueError(f'path: 1..{PATH_MAX} characters')
    if not os.path.isabs(path):
        raise ValueError('path: absolute path required')
    return path


@query('ext.dw_conf', role='admin', args={'path': str}, slow=True, local_only=True)
def _dw_conf(core, path):
    """ the parts of an own direwolf.conf the Dire Wolf page shows: {ok, error, kiss_port, kiss_ports,
        kiss_disabled, agw_port, channels, conf_channels, gpio_pins, warnings}. error: the reason only. """
    from core.ext_process import direwolf_gen as dwg
    _check_path(path)
    text, reason = read_conf_plain(path)
    if text is None:
        return {'ok': False, 'error': f'direwolf.conf {reason}'}
    info = dwg.parse_conf(text)
    return {'ok': True, 'error': '',
            'kiss_port': info.kiss_port, 'kiss_ports': [[p, c] for p, c in info.kiss_ports][:64],
            'kiss_disabled': bool(info.kiss_disabled), 'agw_port': info.agw_port,
            'channels': list(info.channels)[:64], 'conf_channels': sorted(dwg.conf_channels(text))[:64],
            'gpio_pins': [[c, p, n] for c, p, n in info.gpio_pins][:64],
            'tx_keywords': [[k, n] for k, n in info.tx_keywords][:64],
            'warnings': [_reason_only(w) for w in info.warnings()][:64]}


@query('ext.dw_gpio_pins', role='admin', slow=True, local_only=True)
def _dw_gpio_pins(core):
    """ P99 B (DEV-GUI-2, port settings): the GPIO pins the managed Dire Wolf instances drive - generated conf and
        an own direwolf.conf on the core's computer - for edge_service.dcd_pin_problems when a GPIO DCD input is
        saved. {'pins': [int or 'chip/offset'], 'by': {pin: [instance]}, 'unread': [instance]}. Read only; a conf
        is read again only when it changed (mtime, size) """
    from core.ext_process.core_setup import dw_gpio_report
    rep = dw_gpio_report(_cfg().get_ext_process_cfg() or [])
    return {'pins': rep['pins'][:256], 'by': dict(list(rep['by'].items())[:256]), 'unread': rep['unread'][:64]}


@query('ext.dw_env', role='admin', local_only=True)
def _dw_env(core):
    """ what the core's computer offers: PTT types (GPIO only on Linux) and its platform """
    from core.ext_process import direwolf_gen as dwg
    return {'ptt_types': list(dwg.ptt_types()), 'platform': str(sys.platform)}


def _check_inst(inst) -> dict:
    """ strict types and size of an instance config from the page (ext.dw_check) """
    from core.ext_process import direwolf_gen as dwg
    from core.ui_port.wire import dumps
    if not isinstance(inst, dict):
        raise ValueError('inst: dict required')
    try:
        size = len(dumps(inst).encode('utf-8'))
    except (TypeError, ValueError):
        raise ValueError('inst: not plain data') from None
    if size > INST_MAX_BYTES:
        raise ValueError(f'inst: at most {INST_MAX_BYTES} bytes')
    base = dwg.new_instance_cfg()
    unknown = sorted(set(inst) - set(base))
    if unknown:
        raise ValueError(f"inst: unknown key(s) {', '.join(map(str, unknown))[:200]}")
    for key, value in inst.items():
        default = base[key]
        if isinstance(default, bool):
            ok = isinstance(value, bool)
        elif isinstance(default, (int, float)):
            ok = isinstance(value, (int, float)) and not isinstance(value, bool)
        elif isinstance(default, (list, tuple)):
            ok = isinstance(value, (list, tuple)) and len(value) <= INST_LIST_MAX
        elif isinstance(default, dict):
            ok = isinstance(value, dict) and len(value) <= INST_LIST_MAX
        else:
            ok = isinstance(value, str) and len(value) <= PATH_MAX
        if not ok:
            raise ValueError(f'inst: {key}: wrong type or too large')
    return dict(base, **inst)


@query('ext.dw_check', role='admin', args={'inst': dict}, slow=True, local_only=True)
def _dw_check(core, inst):
    """ the checks of the instance with its files on this computer: {errors, warnings}, each the reason only """
    from core.ext_process import direwolf as dw
    cfg = _check_inst(inst)
    errors, warnings, _info = dw.check_instance_cfg(cfg, check_files=True)
    return {'errors': [_reason_only(t) for t in errors][:64], 'warnings': [_reason_only(t) for t in warnings][:64]}


class _AudioScan:
    """ one 'arecord -l' at a time; its answer is kept AUDIO_CACHE_S """
    def __init__(self):
        self.lock = threading.Lock()
        self.at = 0.0
        self.answer = None


_AUDIO = {}


def _audio_scan() -> _AudioScan:
    return _AUDIO.get('scan') or _AUDIO.setdefault('scan', _AudioScan())


def _kill_tree(proc):
    """ the tool and every process it started (CORE-322, Win VM): on Windows the venv python is a launcher, the real
        program runs as its child and kept the output pipe open after proc.kill() - the query hung until it ended.
        Windows: taskkill /T over the tree; POSIX: the own session of the tool (start_new_session) """
    if os.name == 'nt':
        try:
            subprocess.run(['taskkill', '/F', '/T', '/PID', str(proc.pid)], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, timeout=5, shell=False)
        except (OSError, subprocess.SubprocessError) as ex:
            logger.warning(f"ext.dw_audio: taskkill failed: {type(ex).__name__}")
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass                            # gone already, or no group of its own
    if proc.poll() is None:
        proc.kill()


def _bounded_run(argv, **_kw):
    """ subprocess.run for list_audio_devices: fixed options, no shell, time limit. At most AUDIO_OUT_MAX bytes are
        read (SECURITY-296 KANN): a tool that prints more or does not end in time is killed. """
    kw = {'creationflags': getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0x00000200)} if os.name == 'nt' \
        else {'start_new_session': True}
    proc = subprocess.Popen(list(argv), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                            shell=False, **kw)
    got = []
    reader = threading.Thread(target=lambda: got.append(proc.stdout.read(AUDIO_OUT_MAX)), name='DwAudioRead',
                              daemon=True)
    try:
        reader.start()
        reader.join(AUDIO_TIMEOUT_S)
        if reader.is_alive():
            raise subprocess.TimeoutExpired(list(argv), AUDIO_TIMEOUT_S)
        try:
            proc.wait(timeout=0.5)
        except subprocess.TimeoutExpired:
            pass                            # more output than read, or slow to end: killed below
    finally:
        if proc.poll() is None:
            _kill_tree(proc)
            proc.wait()
        reader.join(1.0)
        if not reader.is_alive():
            proc.stdout.close()
        # else: a process outside the tree still holds the pipe; closing it would wait for the blocked read
        # (Windows). The daemon reader ends with that process, the pipe with the reader (CORE-322)
    out = got[0] if got else b''
    return subprocess.CompletedProcess(list(argv), proc.returncode,
                                       stdout=b'\n'.join(out.splitlines()[:AUDIO_LINES_MAX]))


@query('ext.dw_audio', role='admin', slow=True, local_only=True)
def _dw_audio(core):
    """ audio devices of the core's computer: {devices: [[device, label]], error: '' | 'not_found' | 'failed'} for
        capture (RX), out_devices / out_error the same for playback (TX, R77) """
    from core.ext_process import direwolf_conf as dwc
    scan = _audio_scan()
    if not scan.lock.acquire(timeout=2 * AUDIO_TIMEOUT_S + 2.0):     # arecord and aplay
        raise JobFailed('ext.dw_audio: another scan is still running')
    try:
        now = time.monotonic()
        if scan.answer is not None and now - scan.at < AUDIO_CACHE_S:
            return scan.answer
        answer = {}
        for tool, dev_key, err_key in (('arecord', 'devices', 'error'), ('aplay', 'out_devices', 'out_error')):
            devices, error = dwc.list_audio_devices(run=_bounded_run, which=shutil.which, timeout=AUDIO_TIMEOUT_S,
                                                    tool=tool)
            answer[dev_key] = [[str(d)[:128], str(label)[:200]] for d, label in devices][:AUDIO_DEVICES_MAX]
            answer[err_key] = error
        scan.answer = answer
        scan.at = time.monotonic()
        return scan.answer
    finally:
        scan.lock.release()
