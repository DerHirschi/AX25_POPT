"""
PoPT security: the engine (one worker thread 'PoPT-Security').

Hot path (port/server threads, never blocking):
    allow(service, ip)      published ban view + whitelist lookup, O(1) for single addresses
    allow_tx(service, ip)   same for sending (user decision 5)
    report(...)             SimpleQueue.put
    count(...)              TrafficMonitor (one short lock)

Worker (pump() / tick() – also called directly by the unit tests, without the thread):
    * events: live list, hour statistics, archive (condensed per minute), fail2ban log
    * rules: sliding window per (rule, ip), LRU limited; fire -> ban (mode 'ban', not protected) or alert
    * once a second: packet rate (flood), expiry of bans and timed call blocks, banned hits,
      minute/hour flush, persistence of bans (debounced), snapshot for GUI/CLI

Bans, call blocks and config changes made by the admin (GUI, CLI) run in the caller's thread;
they only take the short locks of BanTable/CallBlockList and never do file I/O there.
"""
import ipaddress
import logging
import os
import queue
import re
import threading
import time
from collections import OrderedDict, deque

from cfg.log_helpers import Throttle, log_throttled, mask_host
from cfg.logger_config import logger, LOG_BOOK
from core.security.audit_file import AUDIT_MAX_DETAIL, AUDIT_MAX_VALUE, AUDIT_SECRET_WORDS, make_audit_entry  # noqa: F401
from core.security.bans import BanTable, NetSet, hot_ip, norm_ip, norm_target, PERMANENT
from core.security.calls import CallBlockList, norm_call
from core.security.config import normalize_security_cfg, proxy_net_wide, PRIVATE_NETS
from core.security.detect import SOFT, probe, describe
from core.security.f2b_log import F2BLog
from core.security.incoming import FAIL_MODE as INCOMING_FAIL_MODE, norm_mode as norm_incoming_mode
from core.security.login_guard import IPLoginGuard, LoginGuard
from core.security.notices import Notices
from core.security.own_calls import OwnCallGuard
from core.security.port_allow import PortAllow
from core.security import setup_check
from core.security.rules import CLIENT_STATES, NO_BAN_SERVICES, NO_PROXY_SERVICES, build_rules, rules_for
from core.security.store import (SecurityStore, write_json_atomic, read_json, make_private_dir, secure_dir,
                                 load_problems)
from core.security.traffic import TrafficMonitor

LIVE_EVENTS = 2000          # events kept in memory for GUI/CLI
LIVE_ALERTS = 500
LIVE_ACTIONS = 500
MAX_MINUTE_KEYS = 500       # (ip, service, kind, port) archive records per minute; the rest is summed as ip '*'
MAX_QUEUE = 50000           # reported events waiting for the worker; more are dropped (counted)
MAX_WINDOWS = 10000         # (rule, ip) sliding windows kept (LRU)
HOURS_KEPT = 48             # hour statistics kept in memory (older ones: archive)
def notice_flush_s() -> float:
    """ P164 S3c: the write interval of notices.json - cfg.sd_mode.effective('stat_flush_s'); any error: 60 s """
    try:
        from cfg.sd_mode import effective
        value = float(effective('stat_flush_s'))
        return value if value > 0 else NOTICE_FLUSH_FALLBACK_S
    except Exception:       # noqa: BLE001 - the normal interval rather than none
        return NOTICE_FLUSH_FALLBACK_S


SAVE_DELAY = 2.0            # debounce of bans.json / call_bans.json
SNAPSHOT_EVENTS = 300
SNAPSHOT_AUDIT = 100
SNAPSHOT_NOTICES = 200
NOTICE_PRUNE_SEC = 3600
NOTICE_FLUSH_FALLBACK_S = 60.0  # P164 S3c: notices.json at most this often if cfg.sd_mode cannot be read (NORMAL)
OWN_CALL_FILE = 'own_call.json'   # O1b: counters of the own call measuring week
# L29 (gap audit r42 part 2): a stored file that failed at the start -> its notice (Security Center 'to do')
LOAD_FILES = (('bans.json', 'sec_ntc_load_bans'), ('call_bans.json', 'sec_ntc_load_calls'),
              ('notices.json', 'sec_ntc_load_notices'))
NULL_STATE = {'enabled': False, 'level': 'none', 'notices_open': 0, 'notices_alarm': 0, 'bans': 0, 'generation': 0}
SETUP_CHECK_SEC = 3600       # setup check (C3) once an hour
SETUP_FIRST_SEC = 60         # the first one a minute after start (partner addresses resolved by then)
LIVE_AUDIT = 500
SNAPSHOT_BANS = 2000
FLOOD_REPEAT = 10.0         # at most one flood event per IP and 10 s
MAX_QUEUE_PER_PUMP = 5000
MAX_SVC_KEYS = 200          # (service, port_id) counters for the per-service status (system schema)
SVC_MINUTES = 61            # minute buckets kept per service (last hour)

# kinds that are 'failures' (fail2ban log)
FAIL_KINDS = frozenset(('crc_error', 'decode_error', 'oversize', 'flood', 'protocol_probe', 'login_fail',
                        'login_fail_series',
                        'not_whitelisted', 'http_bad', 'slow_client'))
# kinds that never feed a rule window
NO_RULE_KINDS = frozenset(('banned_hit', 'tx_blocked', 'manual', 'login_ok', 'call_blocked', 'mcast_notice_limit',
                           'mcast_member_rate'))


# PRIO 107 (SECURITY>WEB-53 MUSS 1): one notice per MQTT trouble that stays until acknowledged (counted, not
# repeated); kind -> (notice kind, text key, severity). Only these detail keys go into the notice (no topic text, no
# host, no user: a notice may reach the remote admin)
MQTT_NOTICES = {
    'mqtt_auth_fail': ('mqtt_auth', 'sec_ntc_mqtt_auth', 'warn'),
    'mqtt_tls_fail': ('mqtt_tls', 'sec_ntc_mqtt_tls', 'warn'),
    'mqtt_flood': ('mqtt_cmds', 'sec_ntc_mqtt_cmds', 'warn'),
    'mqtt_cmd_denied': ('mqtt_cmds', 'sec_ntc_mqtt_cmds', 'warn'),
}
MQTT_NOTICE_ARGS = ('rc', 'series', 'err', 'dropped', 'limit', 'pin')
_MQTT_ARG_RE = re.compile(r'^[A-Za-z0-9_.-]{1,32}\Z')      # a text value: a reason name or pin label, nothing else


def _mqtt_arg(value) -> bool:
    if isinstance(value, bool):
        return False
    return isinstance(value, int) or (isinstance(value, str) and bool(_MQTT_ARG_RE.match(value)))


def hour_floor(ts: float) -> float:
    return ts - ts % 3600


def minute_floor(ts: float) -> float:
    return ts - ts % 60

ALLOW_LOG_S = 60.0           # R39: one log book line per port and call and minute
ALLOW_LOG_MAX = 512


def _new_hour(start: float) -> dict:
    return {'t': start, 'events': {}, 'bans': 0, 'unbans': 0, 'alerts': 0, 'banned_hits': 0, 'tx_blocked': 0}


def _netrom_ip_peer(ip) -> bool:
    """ PRIO 105: a sender from the NET/ROM IP nets (core/routing/ip/ip_servers.is_netrom_ip_peer, never
    loopback). Read only for an address that is on the protect list. """
    from core.routing.ip.ip_servers import is_netrom_ip_peer
    return is_netrom_ip_peer(ip)



def _merged(extra: dict, /, **own) -> dict:
    """ the caller's report detail with the engine's own fields over it (no TypeError for a doubled key) """
    out = dict(extra)
    out.update(own)
    return out

class SecurityEngine:
    def __init__(self, cfg: dict, data_path: str, call_cfg_get=None, call_cfg_set=None, port_ids=None,
                 clock=time.time):
        self._clock = clock
        self._cfg = normalize_security_cfg(cfg)
        self.bans = BanTable(clock=clock)
        self.protect = NetSet()
        self._protect_keep = NetSet()       # the manual 'protect' entries: they protect a NET/ROM IP sender too
        self._netrom_peer = _netrom_ip_peer     # PRIO 105: ip -> True for a sender over the NET/ROM IP (popt0)
        self._protect_auto = []             # [{'net', 'note'}] from the auto-protect provider
        self._whitelists = {}               # service -> NetSet (only enabled ones)
        self._proxies = {}                  # service -> NetSet of trusted reverse proxies (A4)
        self.rules = {}
        self.traffic = TrafficMonitor(clock=clock)
        self.store = SecurityStore(data_path, self._cfg['retention_days'])
        self._quota_notice_throttle = Throttle(self.AUDIT_QUOTA_NOTICE_S, clock=clock)
        self.store.on_quota = self._audit_quota_notice      # R73: the sysop sees when audit lines are dropped
        self.f2b = F2BLog()
        self.calls = CallBlockList(call_cfg_get or (lambda: {}), call_cfg_set or (lambda _cfg: None),
                                   port_ids=port_ids, clock=clock, own_calls=lambda: self.own_calls.own_calls_now())
        self._q = queue.SimpleQueue()
        self._events = deque(maxlen=LIVE_EVENTS)
        self._alerts = deque(maxlen=LIVE_ALERTS)
        self.load_problems = []         # [(file, 'broken' | 'unreadable')] of the start (L29)
        self._actions = deque(maxlen=LIVE_ACTIONS)
        self._audit = deque(maxlen=LIVE_AUDIT)
        self.logins = LoginGuard(clock=clock, on_saturated=self._login_table_full)    # wait per (service, call) (L25)
        self.ip_logins = IPLoginGuard(clock=clock)   # wait per (service, ip) after failed logins (R38 T-b)
        self.notices = Notices(clock, keep_days=self._cfg['notice_keep_days'])   # Security Center C2
        self.port_allow = PortAllow()            # R39: allow list per port for incoming connects
        self._allow_logged = OrderedDict()       # (port_id, call) -> ts of the last log book line
        self._allow_hits = {}                    # port_id -> refused connects since start
        self._allow_lock = threading.Lock()      # port threads write the two dicts above
        self.own_calls = OwnCallGuard(clock, self._cfg['own_call_guard'])      # O1: own calls, measuring only
        self.own_calls.apply_cfg(self._cfg['own_call_guard'], self._cfg['enabled'])
        self._notice_pruned = 0.0
        self._notices_saved = None      # P164 S3c: clock of the last notices.json write (None: not yet)
        self._checks = {}                        # name -> fnc() -> [hint]: checks of other areas (C3)
        self._lock_providers = {}                # service -> (rows_fnc, unlock_fnc): login locks of other areas
        self._checked = None                     # time of the last setup check
        self._first_tick = None
        self._windows = OrderedDict()       # (rule_id, ip, service or '') -> deque of timestamps
        self._alerted = {}                  # (rule_id, ip, service or '') -> ts of the last alert
        self._flood_last = {}               # (ip, service) -> ts of the last flood event
        self._banned_hits = {}              # ip -> count (written by port threads)
        self._tx_blocked = {}               # ip -> suppressed sends (written by port threads)
        self._minute_start = minute_floor(clock())
        self._minute = {}                   # (ip, service, kind, port) -> [count, first_ts, detail]
        self._hour = _new_hour(hour_floor(clock()))
        self._hours = deque(maxlen=HOURS_KEPT)
        self._services = {}                 # (service, port_id) -> {'proto', 'local', 'since'}
        self._svc = {}                      # (service, port_id) -> {'m': deque [minute, events, alerts], 'last'}
        self._alert_callbacks = []
        self._action_callbacks = []          # ban/unban records for the notification center (CLEANUP>SECURITY-5)
        self._own_call_callbacks = []        # O2: notification center (core/notify), own events
        self._tick_callbacks = []
        self._seq = 0                       # running number of live events (GUI change detection)
        self._last_save = 0.0
        self._last_tick = 0.0
        self._thread = None
        self._running = False
        self._stop = threading.Event()
        self.snapshot_data = {}             # published snapshot (replaced as a whole)
        self.errors = 0
        self.dropped_events = 0             # reports dropped because the queue was full
        self.overflow_minutes = 0           # minutes in which MAX_MINUTE_KEYS was reached
        self.apply_cfg(self._cfg)

    # ================================================================== config
    @property
    def cfg(self) -> dict:
        return self._cfg

    @property
    def enabled(self) -> bool:
        return self._cfg['enabled']

    def apply_cfg(self, cfg: dict):
        cfg = normalize_security_cfg(cfg)
        self._cfg = cfg
        self.bans.set_params(cfg)
        self.rules = build_rules(cfg['rules'])
        self.store.retention_days = cfg['retention_days']
        if hasattr(self, 'own_calls'):
            self.own_calls.apply_cfg(cfg['own_call_guard'], cfg['enabled'])
        if hasattr(self, 'notices'):
            self.notices.keep_days = cfg['notice_keep_days']
        if hasattr(self, 'port_allow'):
            self.port_allow.apply(cfg['port_allow'])
        self.f2b.set_enabled(cfg['f2b_log'])
        whitelists = {}
        for service, ent in cfg['whitelist'].items():
            if ent.get('enabled'):
                whitelists[service] = NetSet(ent.get('nets', []))
        self._whitelists = whitelists
        self._proxies = {service: NetSet(nets) for service, nets in cfg['trusted_proxies'].items()}
        for service, nets in cfg['trusted_proxies'].items():
            for ent in nets:
                if proxy_net_wide(ent['net']):
                    logger.warning(f"Security: trusted proxy network {ent['net']} of {service} is wide: every "
                                   f"address in it may set X-Forwarded-For and is never banned")
        self._rebuild_protect()

    def set_auto_protect(self, entries: list):
        """ Known partners (admin.collect_partners); replaces the previous automatic entries. """
        self._protect_auto = list(entries or [])
        self._rebuild_protect()

    def _rebuild_protect(self):
        entries = list(self._cfg['protect'])
        self._protect_keep.replace(list(entries))
        if self._cfg['protect_private']:
            entries += [{'net': net, 'note': 'private'} for net in PRIVATE_NETS]
        else:
            entries += [{'net': '127.0.0.0/8', 'note': 'localhost'}, {'net': '::1/128', 'note': 'localhost'}]
        if self._cfg['auto_protect']:
            entries += self._protect_auto
        # trusted proxies always: a ban of the proxy would lock out every visitor behind it (A4)
        for service, nets in self._cfg['trusted_proxies'].items():
            entries += [{'net': ent['net'], 'note': f"proxy {service}" + (f" ({ent['note']})" if ent.get('note') else '')}
                        for ent in nets]
        self.protect.replace(entries)

    def is_protected(self, ip: str) -> bool:
        """ on the protect list. PRIO 105 (SECURITY>KOORDINATION-454 MUSS 2): a sender over the NET/ROM IP (popt0,
        radio nets are often 10.x) is protected only by a manual 'protect' entry - never by protect_private, a
        known partner or a proxy entry, else a radio station could guess passwords without ever being banned """
        if not self.protect.contains(ip):
            return False
        if self._protect_keep.contains(ip):
            return True
        return not self._over_netrom_ip(ip)

    def _over_netrom_ip(self, ip) -> bool:
        """ any error: True - the automatic protection then does not hold (B-0318: an error never allows) """
        try:
            return bool(self._netrom_peer(ip))
        except Exception as ex:
            self.errors += 1
            log_throttled(logger, logging.WARNING, ('sec_netrom_peer', type(ex).__name__),
                          f'Security: NET/ROM IP sender not checked ({type(ex).__name__}), not protected')
            return True

    def is_trusted_proxy(self, service: str, ip) -> bool:
        """ Is ip a configured reverse proxy of the service (X-Forwarded-For is believed only then)? Never for the
            services of NO_PROXY_SERVICES (remote GUI: token bound to the TCP connection, fern_gui 2) """
        if service in NO_PROXY_SERVICES:
            return False
        nets = self._proxies.get(service)
        return bool(ip) and nets is not None and nets.contains(ip)

    # ================================================================== hot path
    def allow(self, service: str, ip) -> bool:
        """ May this IP use the service (receive side)? Port/server threads, never blocks. """
        ip = hot_ip(ip)
        if not ip or not self._cfg['enabled']:
            return True
        if self.bans.is_banned(ip):
            self._banned_hits[ip] = self._banned_hits.get(ip, 0) + 1
            return False
        whitelist = self._whitelists.get(service)
        if whitelist is not None and not whitelist.contains(ip):
            return False
        return True

    def allow_tx(self, service: str, ip) -> bool:
        """ May PoPT send to this IP (decision 5: never to banned IPs)? """
        ip = hot_ip(ip)
        if not ip or not self._cfg['enabled'] or not self._cfg['tx_block']:
            return True
        if self.bans.is_banned(ip):
            self._tx_blocked[ip] = self._tx_blocked.get(ip, 0) + 1
            return False
        return True

    def is_whitelisted(self, service: str, ip) -> bool:
        ip = hot_ip(ip)
        whitelist = self._whitelists.get(service)
        return whitelist is None or whitelist.contains(ip)

    def report(self, service: str, ip, kind: str, port_id: int = -1, **detail):
        ip = hot_ip(ip)
        # the login brake counts also while the system is switched off (B-0318, HAERTE R40): switching off
        # ends rules, bans and notices, never the brake. Before, every service asking only `active` had
        # no brake at all then (APRS server, Telnet, BBS login).
        if kind in ('login_fail', 'login_ok') and detail.get('call'):
            # at once (not in the worker): the next attempt may come before the worker ran
            if kind == 'login_fail':
                self.logins.fail(service, detail['call'])
            else:
                self.logins.ok(service, detail['call'])
        if kind in ('login_fail', 'login_ok') and ip:
            # per address as well (Telnet: many calls / many connections from one host, R38 T-b)
            if kind == 'login_fail':
                if not self.is_protected(ip):
                    self.ip_logins.fail(service, ip)
            else:
                self.ip_logins.ok(service, ip)
        if kind in MQTT_NOTICES:
            self._mqtt_notice(service, kind, detail)
        if not self._cfg['enabled']:
            return
        if self._q.qsize() >= MAX_QUEUE:      # worker cannot keep up (flood): drop, count (S4)
            self.dropped_events += 1
            return
        self._q.put((self._clock(), str(service), ip or '', str(kind), int(port_id), detail))

    def _mqtt_notice(self, service: str, kind: str, detail: dict):
        """ PRIO 107: the MQTT client's trouble as one notice per kind group, open until acknowledged (Notices.add
            counts the same key instead of adding one) - also while the system is off, like every notice. Never
            raises into the client. """
        try:
            ntc_kind, text_key, severity = MQTT_NOTICES[kind]
            args = {k: detail[k] for k in MQTT_NOTICE_ARGS if _mqtt_arg(detail.get(k))}
            self.notices.add('security', ntc_kind, text_key=text_key, args=dict(args, service=str(service)[:32]),
                             severity=severity, ref=f'service:{service}', key=f'security|{ntc_kind}|{service}')
        except Exception as ex:
            self.errors += 1
            log_throttled(logger, logging.ERROR, ('sec_mqtt_notice', type(ex).__name__),
                          f'Security: MQTT notice failed: {ex!r}')

    def audit(self, service: str, action: str, call: str = '', ip='', **detail):
        """ Audit channel (A5): what a user did (web admin, config change, login ...). No rules, no bans,
            also while the security system is switched off. Own archive audit_YYYY-MM.jsonl (retention_days).
            Never pass secrets: keys that look like one are dropped, values are cut. """
        try:
            ip = hot_ip(ip) or ''
            ent = make_audit_entry(service, action, call, ip, t=self._clock(), **detail)
            self._audit.append(ent)
            self.store.put('audit', ent)
            # one line per service/action and minute: a login_fail audit per attacker try must not flood (LOGS S2)
            log_throttled(logger, logging.INFO, ('sec_audit', ent['service'], ent['action']),
                          f"Security audit: {ent['service']} {ent['action']}"
                          f"{' by ' + ent['call'] if ent['call'] else ''}{' from ' + mask_host(ip) if ip else ''}")
        except Exception as ex:          # never break the caller (web handler, CLI)
            self.errors += 1
            logger.error(f'Security: audit failed: {ex!r}')

    AUDIT_QUOTA_NOTICE_S = 600.0     # at most one quota notice per source in 10 minutes (and the store's own once a day)

    def _audit_quota_notice(self, source, who, scope, limit):
        """ R73 (KOORDINATION, KANN): an audit quota was reached (store writer thread) - one notice for the sysop,
        throttled per source; the call of the account, never its address. Never raises. """
        try:
            key = ('audit_quota', str(source[0]), str(source[1]))
            if not self._quota_notice_throttle.allow(key)[0]:
                return
            call = str(who[0] or '') if scope == 'account' else ''
            text = (f"audit lines of {source[0]}/{source[1]}{' from ' + call if call else ''} over the daily quota "
                    f"({int(limit)}): more of them are dropped today")
            self.notice('security', 'audit_quota', text,
                        args={'service': str(source[0]), 'action': str(source[1]), 'scope': str(scope),
                              'call': call, 'limit': int(limit)},
                        severity='warn', key=f'audit_quota:{source[0]}/{source[1]}')
        except Exception as ex:      # noqa: BLE001 - called from the store's writer thread
            self.errors += 1
            logger.error(f'Security: audit quota notice failed: {ex!r}')

    def audit_healthy(self) -> bool:
        """ SECURITY>PRP-67 SOLL 1: True only while audit lines reach the disk (store.healthy: writer running,
        last write good, day limit not reached, disk not full). A fail-closed caller (PRP console, D.9) asks it
        before the line and refuses when False; whether audit() itself failed it sees in `errors` as today.
        Never raises: any error is False (B-0318). """
        try:
            return bool(self.store.healthy())
        except Exception as ex:
            self.errors += 1
            log_throttled(logger, logging.ERROR, ('sec_audit_healthy', type(ex).__name__),
                          f'Security: audit state not known ({type(ex).__name__}), not healthy')
            return False

    def notice(self, area: str, kind: str, text: str = '', text_key: str = '', args=None, severity: str = 'warn',
               ref: str = '', key: str = '') -> int:
        """ Notice for the sysop that stays until acknowledged (C2); also while the system is off.
            Never pass secrets. Returns the id (0 on error). Never raises. """
        try:
            nid = self.notices.add(area, kind, text, text_key, args, severity, ref, key)
            logger.info(f'Security notice: {area} {kind} ({severity})')
            return nid
        except Exception as ex:
            self.errors += 1
            logger.error(f'Security: notice failed: {ex!r}')
            return 0

    def state(self) -> dict:
        """ Cheap state for status icons (DEV-GUI PRIO 36): any thread, no list copies, never raises.
            level: 'off' (switched off), 'alarm' (open alarm notice), 'warn' (other open notice), 'ok'.
            generation changes with every notice change: poll it, redraw only when it changed. """
        try:
            open_n, alarm_n = self.notices.open_counts()
            if not self._cfg['enabled']:
                level = 'off'
            elif alarm_n:
                level = 'alarm'
            elif open_n:
                level = 'warn'
            else:
                level = 'ok'
            return {'enabled': bool(self._cfg['enabled']), 'level': level, 'notices_open': open_n,
                    'notices_alarm': alarm_n, 'bans': len(self.bans), 'generation': self.notices.generation}
        except Exception as ex:
            self.errors += 1
            logger.error(f'Security: state failed: {ex!r}')
            return dict(NULL_STATE)

    def is_active(self) -> bool:
        return bool(self._cfg['enabled'])

    # ------------------------------------------------------------------ setup check (C3)
    def register_lock_provider(self, service: str, rows_fnc, unlock_fnc):
        """ Login lock of another area (e.g. the BBS call lock, 'bbs_call'): its rows show beside the
            login waits, admin.login_unlock lifts them. rows_fnc() -> [{'call', 'fails', 'left'}],
            unlock_fnc(call) -> bool. Both are called outside the security locks and must be quick. """
        if not callable(rows_fnc) or not callable(unlock_fnc):
            raise TypeError('register_lock_provider needs two callables')
        self._lock_providers[str(service)] = (rows_fnc, unlock_fnc)

    def unregister_lock_provider(self, service: str):
        self._lock_providers.pop(str(service), None)

    def login_waits(self) -> list:
        """ Login waits of the LoginGuard and of the registered lock providers, longest wait first.
            A failing provider costs its rows only (one throttled ERROR line), never the others. """
        ret = self.logins.waiting()
        for service, (rows_fnc, _unlock) in list(self._lock_providers.items()):
            try:
                for ent in list(rows_fnc() or [])[:100]:
                    ret.append({'service': service, 'call': str(ent.get('call', ''))[:12],
                                'fails': int(ent.get('fails', 0) or 0),
                                'left': round(max(float(ent.get('left', 0) or 0), 0.0), 1)})
            except Exception as ex:
                self.errors += 1
                log_throttled(logger, logging.ERROR, ('sec_lock_provider', service, type(ex).__name__),
                              f'Security: lock provider {service} failed: {ex!r}')
        return sorted(ret, key=lambda ent: -ent['left'])

    def unlock_login(self, service: str, call: str) -> bool:
        """ Lift a login wait: of a lock provider for its service, else of the LoginGuard.
            An error is no unlock (False, logged): the caller never reports a lifted lock that is not. """
        provider = self._lock_providers.get(str(service))
        if provider is None:
            return self.logins.unlock(service, call)
        try:
            return provider[1](call) is True
        except Exception as ex:
            self.errors += 1
            log_throttled(logger, logging.ERROR, ('sec_lock_unlock', str(service), type(ex).__name__),
                          f'Security: unlock by lock provider {service} failed: {ex!r}')
            return False

    def register_check(self, name: str, fnc):
        """ Check of another area: fnc() -> [setup_check.hint(...)], quick, runs in the worker thread. """
        self._checks[str(name)] = fnc

    def run_checks(self) -> int:
        """ Run all setup checks: hints become notices (area 'setup'), hints no longer found are done.
            Returns the number of hints. Never raises. """
        now = self._clock()
        self._checked = now
        hints = []
        for fnc in setup_check.CHECKS:
            try:
                hints += fnc(self, now)
            except Exception as ex:
                self.errors += 1
                logger.error(f'Security: setup check {fnc.__name__} failed: {ex!r}')
        for name, fnc in list(self._checks.items()):
            try:
                hints += list(fnc() or [])
            except Exception as ex:
                self.errors += 1
                logger.error(f'Security: setup check {name!r} failed: {ex!r}')
        keys = []
        for h in hints:
            try:
                key = f"setup|{h['check']}|{h.get('obj', '')}"
                self.notices.add('setup', h['check'], h.get('text', ''), h.get('text_key', ''), h.get('args'),
                                 h.get('severity', 'warn'), h.get('ref', ''), key)
                keys.append(key[:200])
            except (KeyError, TypeError) as ex:
                self.errors += 1
                logger.error(f'Security: bad setup hint {str(h)[:80]!r}: {ex!r}')
        self.notices.close_missing('setup', keys, who='setup check')
        return len(keys)

    def _login_table_full(self, service: str):
        """ LoginGuard: a new call of a strict service (remote GUI) found the table full of waiting calls and waits
            too - many made-up calls, mostly an attack on the login. One notice per service and hour. """
        hour = int(self._clock() // 3600)
        self.notice('security', 'login_table_full', text_key='sec_ntc_login_table_full', args={'service': service},
                    severity='alarm', ref=f'service:{service}', key=f'security|login_table_full|{service}|{hour}')

    def login_wait(self, service: str, call: str) -> float:
        """ Seconds the login of `call` on `service` has to wait (0.0 = check the attempt now). Logins
            reported with a call raise it (login_guard); also while the system is switched off (the brake
            stays, HAERTE R40). An internal error is raised after it is counted and logged (AP-10 A2, fail closed): 0.0 would
            switch the brake off unseen. The caller then uses its own lock (PRP: local counter, BBS: call
            lock) or refuses the attempt - never 'no wait'. """
        try:
            return self.logins.wait(service, call)
        except Exception as ex:
            self.errors += 1
            log_throttled(logger, logging.ERROR, ('sec_login_wait', type(ex).__name__),
                          f'Security: login_wait failed, the caller uses its own lock: {ex!r}')
            raise

    def login_wait_ip(self, service: str, ip) -> float:
        """ Seconds the next login from address `ip` on `service` has to wait (0.0 = check it now), fed by
            report(..., 'login_fail'|'login_ok') with an ip (R38 T-b), also while the system is switched off.
            0.0 for addresses on the protect list. Like login_wait an internal error is raised after it is counted
            and logged (B-0318): the caller uses its own lock or refuses the attempt - never 'no wait'. """
        try:
            ip = hot_ip(ip)
            if not ip or self.is_protected(ip):
                return 0.0
            return self.ip_logins.wait(service, ip)
        except Exception as ex:
            self.errors += 1
            log_throttled(logger, logging.ERROR, ('sec_login_wait_ip', type(ex).__name__),
                          f'Security: login_wait_ip failed, the caller uses its own lock: {ex!r}')
            raise

    def call_allowed(self, port_id, call, kind: str = 'sabm', station: str = '') -> str:
        """ R39: allow list per port. '' = accept the connect; 'reject' = send DM; 'ignore' = send nothing
            (for kind 'digi' both mean: drop). The block list is checked before by the port. Never raises:
            an error with the list switched on answers the port's action (B-0318, never 'accept'). A refused
            connect gets one log book line per port and call and minute and an event 'call_not_allowed'. """
        if not self._cfg['enabled']:
            return ''
        try:
            ent = self.port_allow.entry(port_id)
            if ent is None or not ent['on']:
                return ''
        except Exception as ex:
            self.errors += 1
            log_throttled(logger, logging.ERROR, ('sec_call_allowed', type(ex).__name__),
                          f'Security: allow list of port {port_id!r} not readable, connect refused: {ex!r}')
            return 'reject'
        try:
            action = self.port_allow.check(port_id, call, kind, station)
        except Exception as ex:
            self.errors += 1
            log_throttled(logger, logging.ERROR, ('sec_call_allowed', type(ex).__name__),
                          f'Security: allow list check failed, connect refused: {ex!r}')
            action = ent['action']
        if action:
            self._allow_refused(port_id, call, kind, action)
        return action

    def _allow_refused(self, port_id, call, kind, action):
        try:
            port_id = int(port_id)
            call = str(call or '')[:12]
            now = self._clock()
            key = (port_id, call)
            with self._allow_lock:
                self._allow_hits[port_id] = self._allow_hits.get(port_id, 0) + 1
                log_it = now - self._allow_logged.get(key, -1e9) >= ALLOW_LOG_S
                if log_it:
                    self._allow_logged[key] = now
                    self._allow_logged.move_to_end(key)
                    while len(self._allow_logged) > ALLOW_LOG_MAX:
                        self._allow_logged.popitem(last=False)
            if log_it:
                what = {'sabm': 'Connection', 'digi': 'DIGI', 'l4': 'NET/ROM L4 connect'}.get(kind, kind)
                done = 'rejected' if action == 'reject' and kind != 'digi' else 'ignored'
                LOG_BOOK.info(f'*** {what} {done} (Allow List)! Port: {port_id}, Call: {call}')
            self.report('ax25', '', 'call_not_allowed', port_id, call=call, via=kind, action=action)
        except Exception as ex:      # only the record; the decision stands
            self.errors += 1
            log_throttled(logger, logging.WARNING, ('sec_allow_record', type(ex).__name__),
                          f'Security: refused connect not recorded: {ex!r}')

    def _allow_status(self) -> dict:
        """ Situation tab (R39): ports that take only their list, connects refused since start.
            None = unreadable, never shown as 0 (B-0318). """
        try:
            ports = len(self.port_allow.ports_on()) if self._cfg['enabled'] else 0
            return {'allow_ports': ports, 'allow_refused': sum(self._allow_hits.values())}
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('sec_allow_status', type(ex).__name__),
                          f'Security: allow list state unreadable: {ex!r}')
            return {'allow_ports': None, 'allow_refused': None}

    def port_allow_state(self, port_id) -> dict:
        """ For the port display (GUI/CLI): {'on', 'action', 'calls', 'stations', 'digi', 'netrom', 'refused'}
            ('on' False and no entries when nothing is set). """
        ent = self.port_allow.entry(port_id) or {}
        return {'on': bool(ent.get('on')) and self._cfg['enabled'], 'action': ent.get('action', 'reject'),
                'calls': len(ent.get('calls', [])), 'stations': list(ent.get('stations', [])),
                'digi': bool(ent.get('digi', True)), 'netrom': bool(ent.get('netrom', False)),
                'refused': self._allow_hits.get(int(port_id), 0),
                'global': self.incoming_mode()}     # R43: the global mode comes first (all ports)

    def incoming_mode(self) -> str:
        """ R43: the global mode for incoming connects of all ports (incoming.py). It holds whether the security
            system is switched on or not (a port setting, no rule). Unreadable: 'ignore' (B-0318). """
        try:
            return norm_incoming_mode(self._cfg.get('incoming_mode'))
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('sec_incoming_mode', type(ex).__name__),
                          f'Security: incoming mode unreadable, taken as ignore: {ex!r}')
            return INCOMING_FAIL_MODE

    def accept(self, service: str, ip, port_id: int = -1, **detail) -> bool:
        """ TCP servers: call right after accept(). False = close the socket at once (banned or
            not on the service whitelist - the latter is reported as 'not_whitelisted').
            Every accepted or refused connection is reported as 'tcp_connect' (rule conn_flood).
            detail (e.g. via='netrom_ip', PRIO 105) goes with both reports, as report(**detail) takes it. """
        ip = hot_ip(ip)
        if not ip or not self._cfg['enabled']:
            return True
        if self.bans.is_banned(ip):
            self._banned_hits[ip] = self._banned_hits.get(ip, 0) + 1
            return False
        self.report(service, ip, 'tcp_connect', port_id, **detail)
        if not self.is_whitelisted(service, ip):
            self.report(service, ip, 'not_whitelisted', port_id, **detail)
            return False
        return True

    def check_data(self, service: str, ip, data: bytes, expect: str = 'any', port_id: int = -1, **detail) -> bool:
        """ First bytes of a TCP session. A foreign protocol (HTTP, TLS, SSH ...) is always reported as
            'protocol_probe'. False = close the session: only if the rule protocol_probe is in mode
            'ban' (default; it then also bans). Modes 'off'/'warn' only report (user decision S2).
            detail (e.g. via='netrom_ip') goes with the report; its own fields (reason, probe, detail, head) win.
            Whether a session over radio closes on any foreign protocol is the caller's decision. """
        if not data or not self._cfg['enabled']:
            return True
        name = probe(data, expect)
        if not name:
            return True
        if name in SOFT:
            # e.g. https:// typed for a plain web port: no attack, no ban; the session cannot go on anyway
            self.report(service, ip, 'http_bad', port_id, **_merged(detail, reason=name))
            return False
        self.report(service, ip, 'protocol_probe', port_id,
                    **_merged(detail, probe=name, detail=describe(name), head=bytes(data[:32]).hex()))
        rule = self.rules.get('protocol_probe')
        return not (rule is not None and rule.matches(service, 'protocol_probe') and rule.at(service).mode == 'ban')

    def count(self, service: str, ip, rx: int = 0, tx: int = 0, port_id: int = -1, packets: int = 1):
        ip = hot_ip(ip)
        if self._cfg['enabled']:
            self.traffic.count(service, ip or '', rx, tx, port_id, packets)

    def register_service(self, service: str, proto: str = '', port_id: int = -1, local=None, state: str = ''):
        """ A service that reports to the security system, for the lines of the schema. proto 'tcp_client' is an
            outgoing client (PRIO 107 MQTT: local=(), port_id -1); its state (CLIENT_STATES) comes from the client,
            set_service_state() changes it. """
        self._services[(str(service), int(port_id))] = {'proto': proto, 'local': tuple(local or ()),
                                                        'since': self._clock(),
                                                        'state': state if state in CLIENT_STATES else ''}

    def set_service_state(self, service: str, state: str, port_id: int = -1) -> bool:
        """ PRIO 107: the state of a registered client ('connected', 'waiting', 'auth_failed', 'tls_failed').
            False when the service is not registered or the state is unknown (then '' - never a stale 'connected').
            Never raises. """
        try:
            ent = self._services.get((str(service), int(port_id)))
            if ent is None:
                return False
            ent['state'] = state if state in CLIENT_STATES else ''
            return bool(ent['state'])
        except (TypeError, ValueError):
            return False

    def unregister_service(self, service: str, port_id: int = -1):
        self._services.pop((str(service), int(port_id)), None)

    def add_tick_callback(self, fnc):
        """ fnc() – called once a second in the worker thread; must be cheap. """
        self._tick_callbacks.append(fnc)

    def add_alert_callback(self, fnc):
        """ fnc(alert_dict) – called in the worker thread (e.g. CoreAPI.sysmsg_to_gui). """
        self._alert_callbacks.append(fnc)

    def add_action_callback(self, fnc):
        """ fnc(rec) in the thread that made the action (worker for auto bans, caller for manual ones), once per
            ban/unban/... record as stored ('t', 'action', 'key', 'until', 'count', 'rule', 'source', 'reason',
            'service'). Never raises into the engine: errors are logged, throttled. """
        self._action_callbacks.append(fnc)

    def add_own_call_callback(self, fnc):
        """ O2: fnc(event) in the worker thread, once per own call notice (same throttle: one per call|path,
            then at most daily). event = {'event': 'own_call_suspect' | 'own_call_check', 'call', 'port', 'hop',
            'path' (AXIP host masked), 'n', 'level', 'first', 'notice_id'}. Never raises into the engine. """
        self._own_call_callbacks.append(fnc)

    # ================================================================== worker
    def start(self):
        if self._thread is not None:
            return
        self._load()
        self.store.start()
        self._running = True
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name='PoPT-Security', daemon=True)
        self._thread.start()
        logger.info(f'Security: started ({len(self.bans)} bans, {len(self.calls)} blocked calls)')

    def stop(self, timeout: float = 3.0):
        if self._thread is None:
            return
        self._running = False
        self._stop.set()
        self._q.put(None)
        self._thread.join(timeout=timeout)
        self._thread = None
        self.pump(10 ** 6)                  # events still queued at shutdown
        self._flush_minute(force=True)
        self._close_hour(partial=True)
        self._save(force=True)
        self.store.stop()
        self.f2b.set_enabled(False)
        logger.info('Security: stopped')

    def _run(self):
        while self._running:
            try:
                item = self._q.get(timeout=0.25)
            except queue.Empty:
                item = False
            try:
                if item:
                    self._process(item)
                    self.pump(MAX_QUEUE_PER_PUMP)
                if self._clock() - self._last_tick >= 1.0:
                    self.tick()
            except Exception as ex:
                self.errors += 1
                # the same error each pass would flood the log (LOGS S4)
                log_throttled(logger, logging.ERROR, ('sec_worker', type(ex).__name__), f'Security worker: {ex}',
                              exc_info=True)

    def pump(self, limit: int = MAX_QUEUE_PER_PUMP) -> int:
        """ Process queued events (worker; tests call it directly). """
        done = 0
        while done < limit:
            try:
                item = self._q.get_nowait()
            except queue.Empty:
                break
            if item:
                self._process(item)
            done += 1
        return done

    def _process(self, item):
        ts, service, ip, kind, port_id, detail = item
        if ip:
            ip = norm_ip(ip) or ip
        self._seq += 1
        event = {'n': self._seq, 't': ts, 'service': service, 'ip': ip, 'kind': kind, 'port': port_id}
        if detail:
            event['detail'] = {k: v for k, v in detail.items() if v not in (None, '')}
        self._record_event(event)
        if kind == 'call_blocked':
            self.calls.hit(port_id, detail.get('call', ''), ip, entry=str(detail.get('pattern', '') or ''))
        if kind == 'login_ok' and ip:
            # only the service of the login: a valid telnet login must not reset a PRP brute force
            for key in [key for key in self._windows
                        if key[0] == 'login_fail' and key[1] == ip and key[2] in (service, '')]:
                del self._windows[key]
        if not ip or kind in NO_RULE_KINDS:
            return
        for rule in rules_for(self.rules, service, kind):
            if rule.mode == 'off':
                continue
            key = (rule.rule_id, ip, service if rule.split else '')
            window = self._windows.get(key)
            if window is None:
                window = self._windows[key] = deque(maxlen=max(rule.count, 1))
                if len(self._windows) > MAX_WINDOWS:
                    self._windows.popitem(last=False)
            else:
                self._windows.move_to_end(key)
            window.append(ts)
            while window and window[0] < ts - rule.window:
                window.popleft()
            if len(window) >= rule.count:
                window.clear()
                self._fire(rule, ip, service, port_id, ts)

    def _svc_count(self, service: str, port_id: int, ts: float, alert: bool = False):
        """ Per-service minute counters (worker thread) for status['per_service']. """
        key = (service, port_id)
        ent = self._svc.get(key)
        if ent is None:
            if len(self._svc) >= MAX_SVC_KEYS:
                return
            ent = self._svc[key] = {'m': deque(maxlen=SVC_MINUTES), 'last': 0.0}
        minute = minute_floor(ts)
        minutes = ent['m']
        if not minutes or minutes[-1][0] < minute:
            minutes.append([minute, 0, 0])
        minutes[-1][2 if alert else 1] += 1
        if not alert and ts > ent['last']:
            ent['last'] = ts

    def _per_service(self, now: float, bans: list) -> dict:
        """ {(service, port_id): {'events_1h', 'alerts_1h', 'last'}} plus bans per service name. """
        since = minute_floor(now - 3600)
        ret = {}
        for key, ent in list(self._svc.items()):
            minutes = [m for m in list(ent['m']) if m[0] >= since]
            ret[key] = {'events_1h': sum(m[1] for m in minutes), 'alerts_1h': sum(m[2] for m in minutes),
                        'last': ent['last']}
        by_service = {}
        for ban in bans:
            name = ban.get('service') or ''
            by_service[name] = by_service.get(name, 0) + 1
        return {'lines': ret, 'bans': by_service}

    def _record_event(self, event: dict):
        self._events.append(event)
        self._svc_count(event['service'], event['port'], event['t'])
        key = f"{event['service']}:{event['kind']}"
        events = self._hour['events']
        events[key] = events.get(key, 0) + 1
        mkey = (event['ip'], event['service'], event['kind'], event['port'])
        ent = self._minute.get(mkey)
        if ent is None and len(self._minute) >= MAX_MINUTE_KEYS:
            # many source IPs in one minute (spoofed UDP): the rest is summed up under ip '*' (S4)
            mkey = ('*', event['service'], event['kind'], event['port'])
            ent = self._minute.get(mkey)
            if ent is None:
                self.overflow_minutes += 1
        if ent is None:
            self._minute[mkey] = [1, event['t'], event.get('detail', {}) if mkey[0] != '*' else {}]
        else:
            ent[0] += 1
        if event['kind'] in FAIL_KINDS and event['ip']:
            self.f2b.fail(event['ip'], event['service'], event['kind'], event['port'])

    def _evidence(self, ip: str, limit: int = 10) -> list:
        ret = []
        for event in reversed(list(self._events)):      # copy: the worker appends meanwhile (S3)
            if event['ip'] == ip:
                ret.append({k: event[k] for k in ('t', 'service', 'kind', 'port') if k in event})
                if len(ret) >= limit:
                    break
        return list(reversed(ret))

    def _fire(self, rule, ip: str, service: str, port_id: int, ts: float):
        protected = self.is_protected(ip)
        reason = (f"{rule.count}x {'/'.join(sorted(rule.events))} in {int(rule.window)} s "
                  f"({service}{'' if port_id < 0 else f', port {port_id}'})")
        if rule.rule_id == 'flood':
            reason = f'packet rate above {rule.pps}/s over {rule.pps_window} s ({service})'
        # PRIO 107 (SECURITY>WEB-53 MUSS 1): an MQTT event never bans - the broker is our own target, a ban would
        # cut the station off from it (and from every other service of that IP). Also when a rule for all services
        # ('*') or an edited config would say 'ban': only the alert below.
        if rule.mode == 'ban' and not protected and service not in NO_BAN_SERVICES and not self.bans.is_banned(ip):
            ban = self.bans.ban(ip, None, reason=reason, rule=rule.rule_id, source='auto', service=service,
                                evidence=self._evidence(ip))
            if ban:
                self._hour['bans'] += 1
                self._action('ban', ban, ts)
                self.f2b.ban(ip, ban['until'], rule.rule_id)
                span = 'permanent' if ban['until'] == PERMANENT else f"{int(ban['until'] - ts)} s"
                via = ' over the NET/ROM IP' if self._over_netrom_ip(ip) else ''
                logger.warning(f"Security: banned {ip}{via} ({reason}), {span}, ban #{ban['count']}")
            return
        akey = (rule.rule_id, ip, service if rule.split else '')
        last = self._alerted.get(akey, 0)
        if ts - last < rule.window:
            return
        self._alerted[akey] = ts
        if len(self._alerted) > MAX_WINDOWS:
            for key in sorted(self._alerted, key=self._alerted.get)[:len(self._alerted) - MAX_WINDOWS]:
                del self._alerted[key]
        alert = {'t': ts, 'ip': ip, 'rule': rule.rule_id, 'service': service, 'port': port_id,
                 'mode': rule.mode, 'protected': protected, 'reason': reason}
        self._alerts.append(alert)
        self._hour['alerts'] += 1
        self._svc_count(service, port_id, ts, alert=True)
        self.store.put('actions', dict(alert, action='alert'))
        if service not in NO_BAN_SERVICES:     # MQTT: its own notice per kind (report), not one more per broker IP
            self.notices.add('security', 'alert', text=reason, text_key='sec_ntc_alert',
                             args={'rule': rule.rule_id, 'ip': ip, 'service': service, 'protected': protected},
                             severity='warn', ref=f'ip:{ip}', key=f'alert|{rule.rule_id}|{ip}')
        # a security event (logging guide rule 7): the IP stays, but one line per rule and minute (LOGS S1)
        log_throttled(logger, logging.INFO, ('sec_alert', rule.rule_id),
                      f"Security: alert {rule.rule_id} for {ip}{' (protected)' if protected else ''}: {reason}")
        for fnc in list(self._alert_callbacks):
            try:
                fnc(dict(alert))
            except Exception as ex:
                logger.debug(f'Security: alert callback: {ex}')

    def _own_call_report(self, ntc: dict):
        """ PRIO 61: the hint as a security event (events tab, archive, statistics). Once per hint, so the hint's
            throttle holds (at most daily per call|path). No IP: the path is masked already (AXIP host), and no
            rule can ban on it. """
        try:
            args = ntc['args']
            self.report('ax25', '', 'own_call_foreign', int(args.get('port', -1)), call=str(args.get('call', '')),
                        path=str(args.get('path', '')), level=str(args.get('level', '')), n=int(args.get('n', 0)),
                        exact=ntc.get('kind') == 'foreign_use')
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('sec_own_call_report', type(ex).__name__),
                          f'Security: own call event not recorded: {ex!r}')

    def _own_call_event(self, ntc: dict, nid: int):
        """ O2: the notification center decides (its categories, off by default) how it goes further """
        if not self._own_call_callbacks:
            return
        args = ntc['args']
        event = {'event': 'own_call_suspect' if ntc['kind'] == 'foreign_use' else 'own_call_check',
                 'call': args['call'], 'port': args['port'], 'hop': args['hop'], 'path': args['path'],
                 'n': args['n'], 'level': args['level'], 'first': args['first'], 'notice_id': nid}
        for fnc in list(self._own_call_callbacks):
            try:
                fnc(dict(event))
            except Exception as ex:
                log_throttled(logger, logging.ERROR, ('sec_own_call_cb', type(ex).__name__),
                              f'Security: own call callback failed: {ex!r}')

    def _action(self, action: str, ban: dict, ts=None):
        rec = {'t': ts or self._clock(), 'action': action, 'key': ban.get('key', ''),
               'until': ban.get('until', 0), 'count': ban.get('count', 0), 'rule': ban.get('rule', ''),
               'source': ban.get('source', ''), 'reason': ban.get('reason', ''), 'service': ban.get('service', '')}
        self._actions.append(rec)
        self.store.put('actions', rec)
        for fnc in list(self._action_callbacks):
            try:
                fnc(dict(rec))
            except Exception as ex:
                log_throttled(logger, logging.ERROR, ('sec_action_cb', type(ex).__name__),
                              f'Security: action callback failed: {ex!r}')

    def _flood_check(self, rule, now: float):
        """ Packet rate against the limit of the service (A3, review R18 S1): a service with its own limit
            (web: one 'packet' per request) is measured on its own, the others together per IP. """
        checks = []
        if rule.mode != 'off' and rule.pps:
            checks.append((rule, None, frozenset(rule.overrides)))
        for service, view in rule.overrides.items():
            if view.mode != 'off' and view.pps:
                checks.append((view, {service}, ()))
        for view, services, exclude in checks:
            for ip, rate, service in self.traffic.flood_candidates(view.pps, view.pps_window, services, exclude):
                key = (ip, service)
                if now - self._flood_last.get(key, 0) < FLOOD_REPEAT or self.bans.is_banned(ip):
                    continue
                self._flood_last[key] = now
                self._process((now, service, ip, 'flood', -1, {'pps': round(rate, 1)}))

    # ------------------------------------------------------------------ once a second
    def tick(self):
        now = self._clock()
        self._last_tick = now
        self.traffic.tick()
        rule = self.rules.get('flood')
        if rule is not None:
            self._flood_check(rule, now)
            if len(self._flood_last) > MAX_WINDOWS:
                self._flood_last = {ip: ts for ip, ts in self._flood_last.items() if now - ts < 3600}
        for attr, kind in (('_banned_hits', 'banned_hit'), ('_tx_blocked', 'tx_blocked')):
            counts = getattr(self, attr)
            setattr(self, attr, {})
            for ip, num in list(counts.items()):        # a port thread may still write the old dict (S7)
                self._hour['banned_hits' if kind == 'banned_hit' else 'tx_blocked'] += num
                key = f'*:{kind}'
                self._hour['events'][key] = self._hour['events'].get(key, 0) + num
                mkey = (ip, '*', kind, -1)
                if mkey not in self._minute and len(self._minute) >= MAX_MINUTE_KEYS:
                    mkey = ('*', '*', kind, -1)
                ent = self._minute.get(mkey)
                if ent is None:
                    self._minute[mkey] = [num, now, {}]
                else:
                    ent[0] += num
        for ban in self.bans.expire():
            self._hour['unbans'] += 1
            self._action('expire', ban, now)
            self.f2b.unban(ban['key'])
        for port_id, call in self.calls.expire():
            self._actions.append({'t': now, 'action': 'call_expire', 'key': call, 'port': port_id})
            self.store.put('actions', {'t': now, 'action': 'call_expire', 'key': call, 'port': port_id})
        self._flush_minute()
        self.own_calls.tick(now)
        for ntc in self.own_calls.take_notices():       # O2: a hint and one event per hint (PRIO 61), no ban
            nid = self.notice('own_call', ntc['kind'], text_key=ntc['text_key'], args=ntc['args'],
                              severity=ntc['severity'], ref=ntc['ref'], key=ntc['key'])
            self._own_call_report(ntc)
            self._own_call_event(ntc, nid)
        if self._first_tick is None:
            self._first_tick = now
        if (self._checked is None and now - self._first_tick >= SETUP_FIRST_SEC) or \
                (self._checked is not None and now - self._checked >= SETUP_CHECK_SEC):
            self.run_checks()
        if hour_floor(now) != self._hour['t']:
            self._close_hour()
        self._save()
        for fnc in list(self._tick_callbacks):
            try:
                fnc()
            except Exception as ex:
                logger.debug(f'Security: tick callback: {ex}')
        self.publish_snapshot()

    def _flush_minute(self, force: bool = False):
        now = self._clock()
        if not force and minute_floor(now) == self._minute_start:
            return
        minute, self._minute = self._minute, {}
        start, self._minute_start = self._minute_start, minute_floor(now)
        for (ip, service, kind, port_id), (num, first, detail) in minute.items():
            rec = {'t': first, 'm': start, 'ip': ip, 'service': service, 'kind': kind, 'port': port_id, 'n': num}
            if detail:
                rec['detail'] = detail
            self.store.put('events', rec)

    def _close_hour(self, partial: bool = False):
        hour = self._hour
        if hour['events'] or hour['bans'] or hour['alerts'] or hour['unbans']:
            rec = dict(hour, end=self._clock(), partial=partial, bans_active=len(self.bans))
            self.store.put('hours', rec)
        self._hours.append(hour)
        self._hour = _new_hour(hour_floor(self._clock()))

    def _save(self, force: bool = False):
        now = self._clock()
        if not force and now - self._last_save < SAVE_DELAY:
            return
        if self.bans.dirty or force:
            if self.store.save_bans(self.bans.to_dict()):
                self.bans.dirty = False
            self._last_save = now
        if now - self._notice_pruned >= NOTICE_PRUNE_SEC:
            self._notice_pruned = now
            self.notices.prune()
        if (self.notices.dirty or force) and self._notices_due(now, force):
            try:
                make_private_dir(self.store.path)
                gen = self.notices.generation
                write_json_atomic(os.path.join(self.store.path, 'notices.json'), self.notices.to_dict())
                self._notices_saved = now
                if self.notices.generation == gen:      # an add() meanwhile stays dirty for the next write
                    self.notices.dirty = self.notices.urgent = False
            except OSError as ex:
                self.errors += 1
                log_throttled(logger, logging.ERROR, ('sec_save', 'notices'),
                              f'Security: saving notices.json failed: {ex}')
            self._last_save = now
        own = self.own_calls
        if own.on:                                       # O1b: only while measuring
            if not own.loaded:                           # switched on while running: keep the earlier counts
                self._load_own_calls()
            if own.dirty or force:
                try:
                    make_private_dir(self.store.path)
                    own.dirty = False
                    write_json_atomic(os.path.join(self.store.path, OWN_CALL_FILE), own.to_dict())
                except OSError as ex:
                    own.dirty = True
                    self.errors += 1
                    log_throttled(logger, logging.ERROR, ('sec_save', 'own_call'),
                                  f'Security: saving {OWN_CALL_FILE} failed: {ex}')
                self._last_save = now
        if self.calls.dirty or force:
            try:
                make_private_dir(self.store.path)
                write_json_atomic(os.path.join(self.store.path, 'call_bans.json'), self.calls.meta_to_dict())
            except OSError as ex:
                self.errors += 1
                log_throttled(logger, logging.ERROR, ('sec_save', 'call_bans'),
                              f'Security: saving call_bans.json failed: {ex}')
            self._last_save = now

    def _notices_due(self, now: float, force: bool) -> bool:
        """ P164 S3c (M9): notices.json at most every effective('stat_flush_s'), at once when urgent (a new warn or
        alarm notice) or forced (stop); the first write of a run at once """
        if force or self.notices.urgent or self._notices_saved is None:
            return True
        return now - self._notices_saved >= notice_flush_s()

    def _load(self):
        secure_dir(self.store.path)                 # B-0481: files written before with the umask
        self.bans.load_dict(self.store.load_bans())
        self.calls.load_meta(read_json(os.path.join(self.store.path, 'call_bans.json'), {}) or {})
        self.notices.load_dict(read_json(os.path.join(self.store.path, 'notices.json'), {}) or {})
        if self.own_calls.on:
            self._load_own_calls()
        self._report_load_problems()

    def _report_load_problems(self):
        """ L29: bans, call bans or notices that could not be read started empty (blocked hosts are let in
            again). Never only the log: a notice (alarm) in the Security Center; the core puts a line in the
            monitor (load_problems). """
        try:
            failed = dict(load_problems(self.store.path))
        except Exception as ex:                     # the start goes on; say it in the log
            logger.error(f'Security: load problems not known ({type(ex).__name__})')
            return
        self.load_problems = [(name, failed[name]) for name, _key in LOAD_FILES if name in failed]
        for name, kind in self.load_problems:
            self.notices.add('security', 'load_failed', text_key=dict(LOAD_FILES)[name],
                             args={'file': name, 'kind': kind}, severity='alarm', key=f'load_failed|{name}')

    def _load_own_calls(self):
        """ O1b: earlier counts of the measuring week. A bad file is moved to .bad by read_json; counting goes on. """
        self.own_calls.load_dict(read_json(os.path.join(self.store.path, OWN_CALL_FILE), None))

    # ================================================================== admin (any thread)
    def ban(self, target, duration=None, reason='', source='manual', note='', service=''):
        key = norm_target(target)[0]
        if not key:
            return None
        ban = self.bans.ban(key, duration, reason=reason or 'manual', rule='', source=source, note=note,
                            service=service, evidence=self._evidence(key))
        if ban:
            self._hour['bans'] += 1
            self._action('ban', ban)
            self.f2b.ban(key, ban['until'], 'manual')
            self.report('*', key if '/' not in key else '', 'manual', action='ban', source=source)
            logger.info(f"Security: {source} ban {key} ({reason})")
        return ban

    def unban(self, target, source='manual') -> bool:
        ban = self.bans.get(target)
        if not self.bans.unban(target):
            return False
        self._hour['unbans'] += 1
        self._action('unban', dict(ban or {'key': norm_target(target)[0]}, source=source))
        self.f2b.unban(norm_target(target)[0])
        logger.info(f'Security: {source} unban {norm_target(target)[0]}')
        return True

    def block_call(self, call, state=1, ports='all', duration=None, reason='', source='manual', note=''):
        port_ids = self.calls.block(call, state, ports, duration, reason, source, note)
        if port_ids:
            rec = {'t': self._clock(), 'action': 'call_block', 'key': norm_call(call), 'state': int(state),
                   'ports': port_ids, 'reason': reason, 'source': source}
            self._actions.append(rec)
            self.store.put('actions', rec)
        return port_ids

    def unblock_call(self, call, ports='all', source='manual'):
        port_ids = self.calls.unblock(call, ports)
        if port_ids:
            rec = {'t': self._clock(), 'action': 'call_unblock', 'key': norm_call(call), 'ports': port_ids,
                   'source': source}
            self._actions.append(rec)
            self.store.put('actions', rec)
        return port_ids

    # ================================================================== snapshot
    def publish_snapshot(self):
        now = self._clock()
        events = list(self._events)
        last_hour = sum(1 for ev in events if ev['t'] >= now - 3600)
        hours = list(self._hours) + [self._hour]
        day_events = sum(sum(h['events'].values()) for h in hours if h['t'] >= now - 86400)
        bans = sorted(self.bans.list(), key=lambda b: (b['until'] == PERMANENT, b['until']), reverse=True)
        self.snapshot_data = {
            't': now,
            'seq': self._seq,
            'generation': (self.bans.generation, self.calls.generation),
            'status': {
                'enabled': self._cfg['enabled'],
                'running': self._running,
                'bans': len(bans),
                'calls': len(self.calls),
                'protect': len(self.protect),
                'events_1h': last_hour,
                'events_24h': day_events,
                'alerts_24h': sum(h['alerts'] for h in hours if h['t'] >= now - 86400),
                'banned_hits_24h': sum(h['banned_hits'] for h in hours if h['t'] >= now - 86400),
                'tx_blocked_24h': sum(h.get('tx_blocked', 0) for h in hours if h['t'] >= now - 86400),
                'last_event': events[-1]['t'] if events else 0,
                'queue': self._q.qsize() if hasattr(self._q, 'qsize') else 0,
                'errors': self.errors + self.store.errors,
                'dropped': self.dropped_events + self.store.dropped,
                'f2b_log': self.f2b.enabled,
                'per_service': self._per_service(now, bans),
                'notices_open': self.notices.count('open'),
                'load_problems': [name for name, _kind in self.load_problems],
                **self._allow_status(),
                'incoming_mode': self.incoming_mode(),
            },
            'bans': bans[:SNAPSHOT_BANS],
            'calls': self.calls.list(),
            'events': events[-SNAPSHOT_EVENTS:],
            'alerts': list(self._alerts)[-100:],
            'actions': list(self._actions)[-100:],
            'audit': list(self._audit)[-SNAPSHOT_AUDIT:],
            'login_waits': self.login_waits()[:100],
            'notices': self.notices.list(limit=SNAPSHOT_NOTICES),
            'own_call': self.own_calls.snapshot(),
            'hours': [dict(h, events=dict(h['events'])) for h in hours],
            'traffic': self.traffic.snapshot(),
            'services': [dict(v, service=k[0], port_id=k[1]) for k, v in list(self._services.items())],
            'protect': self.protect.entries(),
        }
        return self.snapshot_data


def is_ip(text) -> bool:
    try:
        ipaddress.ip_address(str(text))
        return True
    except ValueError:
        return False
