"""
PRIO 122 S3a: rule I (infrastructure) and field G (last heard) - doc/protokolle/bbs_netx.md 2.5,
SKIZZE_P122_USERDB_SYNC_AX25.md "Bauplan S3a", SECURITY>USERDB-56.

A call counts as infrastructure only from the own configuration (forward partners, the own node's NET/ROM
neighbours, the digis of the own paths, a type the sysop set). Never: an own call, a SYSOP station, a call that
logged in here as a user. G ("last heard on radio, YYMMDD") goes out only for infrastructure.

Fail closed (MUSS 1): an including source that cannot be read only leaves out its calls; an excluding source
(own calls, sysop types, user logins) that cannot be read makes infra_kind None for every call - no G, no NETX
links in that run.
APRS (S3b) adds nothing yet (MUSS 2): AprsSeen keeps its counters, infra_kind does not use them until the S3b
review.
Compare (SOLL): excluded by the base call (MD1ABC-7 a user: MD1ABC-10 is not infrastructure either), included only
by the full call.
Pure module: no Tk, no network; collect_sources() reads the running core once, each source on its own.
"""
import re
from datetime import datetime
from typing import Dict, Iterable, Optional

from cfg.logger_config import logger

KINDS = ('BBS', 'NODE', 'DIGI', 'IGATE', 'APRS-DIGI')
SOURCE_MAX = 2000               # calls per source (BBS>USERDB-12: fast enough for the tasker / a worker)
APRS_IN_RULE_I = False          # MUSS 2 (SECURITY>USERDB-56): the APRS kinds come with S3b and its own review
_SYSOP_KIND = {'BBS': 'BBS', 'SYS-BBS': 'BBS', 'NODE': 'NODE', 'DIGI': 'DIGI'}
_DAY = re.compile(r'^\d{6}\Z')
_CALL = re.compile(r'^[A-Z0-9]{1,6}(-\d{1,2})?\Z')


def _norm(call) -> str:
    return str(call or '').strip().upper()


def _base(call) -> str:
    return _norm(call).split('-', 1)[0]


def _calls(values) -> frozenset:
    out = []
    for value in list(values or ())[:SOURCE_MAX]:
        call = _norm(value)
        if _CALL.match(call):
            out.append(call)
    return frozenset(out)


class AprsSeen:
    """ S3b: own observation of APRS digis / IGates - (role, call) -> {source call: {UTC days}}; bounded """
    MIN_SOURCES = 3
    MIN_DAYS = 2
    MAX_CALLS = 2000
    MAX_SOURCES = 50

    def __init__(self):
        self._seen: Dict[tuple, Dict[str, set]] = {}

    def note(self, role: str, call: str, source_call: str, day: str):
        key = (str(role), _norm(call))
        if key not in self._seen and len(self._seen) >= self.MAX_CALLS:
            return
        sources = self._seen.setdefault(key, {})
        src = _norm(source_call)
        if src not in sources and len(sources) >= self.MAX_SOURCES:
            return
        sources.setdefault(src, set()).add(str(day))

    def counts(self, role: str, call: str) -> tuple:
        sources = self._seen.get((str(role), _norm(call))) or {}
        days = set()
        for got in sources.values():
            days |= got
        return len(sources), len(days)

    def met(self, role: str, call: str) -> bool:
        n_src, n_days = self.counts(role, call)
        return n_src >= self.MIN_SOURCES and n_days >= self.MIN_DAYS

    def last_day(self, role: str, call: str) -> str:
        days = set()
        for got in (self._seen.get((str(role), _norm(call))) or {}).values():
            days |= got
        return max(days) if days else ''


class Sources:
    """ the inputs of rule I. excluded_ok False (an excluding source was not readable): nothing is infrastructure """

    def __init__(self, partners=(), netrom_neighbours=(), own_path_digis=(), sysop_types=None, aprs=None,
                 user_logins=(), own_calls=(), excluded_ok: bool = True):
        self.partners = _calls(partners)
        self.netrom_neighbours = _calls(netrom_neighbours)
        self.own_path_digis = _calls(own_path_digis)
        self.sysop_types = {_norm(k): str(v or '').upper()
                            for k, v in list(dict(sysop_types or {}).items())[:SOURCE_MAX]}
        self.aprs = aprs
        self.excluded_ok = bool(excluded_ok)
        excluded = {_base(c) for c in own_calls or () if c}
        excluded |= {_base(c) for c in list(user_logins or ())[:SOURCE_MAX] if c}
        excluded |= {_base(c) for c, typ in self.sysop_types.items() if typ == 'SYSOP'}
        self.excluded = frozenset(excluded)


def infra_kind(call: str, sources: Sources) -> Optional[str]:
    """ 'BBS' / 'NODE' / 'DIGI' (/ 'IGATE' / 'APRS-DIGI' from S3b) or None """
    call = _norm(call)
    if not call or not sources.excluded_ok or _base(call) in sources.excluded:
        return None
    typ = _SYSOP_KIND.get(sources.sysop_types.get(call, ''))
    if call in sources.partners or typ == 'BBS':
        return 'BBS'
    if call in sources.netrom_neighbours or typ == 'NODE':
        return 'NODE'
    if call in sources.own_path_digis or typ == 'DIGI':
        return 'DIGI'
    if APRS_IN_RULE_I and sources.aprs is not None:
        for role in ('IGATE', 'APRS-DIGI'):
            if sources.aprs.met(role, call):
                return role
    return None


def last_heard(call: str, sources: Sources, mh_days: dict) -> str:
    """ G of call: 'YYMMDD' for infrastructure heard on radio, else '' (users never) """
    kind = infra_kind(call, sources)
    if kind is None:
        return ''
    if kind in ('IGATE', 'APRS-DIGI'):              # the day seen in that role (SECURITY>PLAN-PROTOKOLL-3)
        day = sources.aprs.last_day(kind, call) if sources.aprs is not None else ''
    else:
        day = str((mh_days or {}).get(_norm(call), '') or '')
    return day if _DAY.match(day) else ''


# ------------------------------------------------------------------------------------------- the running core
def _read(name: str, fnc, excluded: bool, state: dict):
    try:
        return fnc()
    except Exception as ex:     # noqa: BLE001 - one source: its calls are left out
        logger.warning(f"User-DB sync: rule I source {name} not readable ({type(ex).__name__})")
        if excluded:
            state['excluded_ok'] = False
        return ()


def _partners_and_digis():
    from cfg.popt_config import POPT_CFG
    fwd = (POPT_CFG.get_BBS_cfg() or {}).get('fwd_bbs_cfg') or {}
    partners, digis = [], []
    for key, ent in fwd.items():
        if key == 'NOCALL' or not isinstance(ent, dict):
            continue
        partners.append(key)
        digis.extend(ent.get('via_calls') or ())
    return partners, digis


def _netrom_neighbours(core):
    engine = core.get_routing_engine()
    if engine is None or not getattr(engine, 'enabled', False):
        return ()
    return [getattr(peer, 'call', '') for peer in list(getattr(engine.db, 'peers', ()) or ())]


def _sysop_types(user_db):
    """ TYP set by the sysop (meta source M of 'typ'); without meta: the TYP of an entry the sysop edited is
        not known - left out (a guessed type never counts) """
    from UserDB.userdb_meta import clean_meta
    out = {}
    for call, ent in list(getattr(user_db, 'db', {}).items()):
        meta = clean_meta(getattr(ent, 'meta', None)).get('typ')
        if meta and meta[1] == 'M' and not meta[2] and meta[3] == 0:     # set here by the sysop, not synced
            out[call] = getattr(ent, 'TYP', '')
        elif str(getattr(ent, 'TYP', '') or '').upper() == 'SYSOP':
            out[call] = 'SYSOP'                     # SYSOP from any source excludes (never includes)
    return out


def _user_logins(core, not_users: Iterable[str]):
    """ calls that connected to us (incoming), minus the configured partners / neighbours (they connect for
        forward and links) """
    skip = {_base(c) for c in not_users}
    out = set()
    for ent in list(core.get_mh().get_conn_hist() or ()):
        if ent.get('conn_incoming') and _base(ent.get('from_call')) not in skip:
            out.add(_norm(ent.get('from_call')))
    return out


def _own_calls():
    from UserDB.sync.hub import _own_calls as own
    calls = list(own() or ())
    if not calls:
        raise ValueError('no own call')
    return calls


def mh_days(core) -> dict:
    """ {call: 'YYMMDD'} last heard on radio ports (not AXIP / Telnet) """
    mh = core.get_mh()
    radio = set()
    for port_id, port in dict(core.get_all_ports() or {}).items():
        if str(getattr(port, 'port_kind', '') or '').upper() not in ('AXIP', 'TELNET'):
            radio.add(port_id)
    out = {}
    for port_id, port_db in list((getattr(mh, '_MH_db', None) or {}).items()):
        if port_id not in radio:
            continue
        for call, ent in list(port_db.items()):
            seen = getattr(ent, 'last_seen', None)
            if isinstance(seen, datetime):
                day = seen.strftime('%y%m%d')
                key = _norm(call)
                if day > out.get(key, ''):
                    out[key] = day
    return out


def g_table(sources: Sources, days: dict) -> dict:
    """ {call: 'YYMMDD'} of every infrastructure call heard on radio - what field G may carry """
    out = {}
    if not sources.excluded_ok:
        return out
    cands = set(sources.partners) | set(sources.netrom_neighbours) | set(sources.own_path_digis)
    cands |= {c for c, typ in sources.sysop_types.items() if typ in _SYSOP_KIND}
    for call in cands:
        day = last_heard(call, sources, days)
        if day:
            out[call] = day
    return out


def g_source(core, user_db=None):
    """ for SyncHub.g_source: a callable giving the G table of the running station (the core wires it) """
    return lambda: g_table(collect_sources(core, user_db), mh_days(core))


def collect_sources(core, user_db=None) -> Sources:
    """ the rule I inputs of the running station, each source on its own (fail closed for the excluding ones) """
    state = {'excluded_ok': True}
    if core is None:
        state['excluded_ok'] = False                # no core: no user logins known - nothing counts
    if user_db is None:
        from UserDB.UserDBmain import get_user_db
        user_db = get_user_db()
    got = _read('partners', _partners_and_digis, False, state) or ((), ())
    partners, digis = got
    neighbours = _read('netrom', lambda: _netrom_neighbours(core), False, state)
    own = _read('own_calls', _own_calls, True, state)
    types = _read('sysop_types', lambda: _sysop_types(user_db), True, state)
    logins = _read('user_logins', lambda: _user_logins(core, list(partners) + list(neighbours)), True, state)
    return Sources(partners=partners, netrom_neighbours=neighbours, own_path_digis=digis,
                   sysop_types=dict(types or {}), user_logins=logins, own_calls=own,
                   excluded_ok=state['excluded_ok'])
