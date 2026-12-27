"""
PoPT security: allow list per port for incoming connects (R39, TESTBBS>KOORDINATION-73, sketch
DEV-Security/berichte/SKIZZE_PORT_ALLOWLIST.md). Off by default.

Config (POPT_CFG['security']['port_allow'], LOCAL_ONLY like the whole 'security' section):

    {"<port_id>": {"on": False, "action": "reject" | "ignore",
                   "calls": ["MD7*", "MD1ABC-3"], "stations": [],
                   "digi": True, "netrom": False}}

Entries: 'MD7ABC-3' this SSID only, 'MD7ABC' every SSID, wildcards '*' and '?' in the base call
('MD7*', 'MD7AB?-2'). A lone '*' is refused (it would mean 'off'). The block list is checked first by
the port (blocked beats allowed); outgoing links, running links and UI frames are never checked here.

kind 'sabm': a new connect to an own station or routing alias of the port (station = its call);
'digi':      a connect of a foreign station through the port as digi (only if 'digi' is on);
'l4':        a NET/ROM L4 CONREQ whose L3 neighbour link is on the port (only if 'netrom' is on).
stations:    empty = the list covers every own station of the port, else only connects to these
             (e.g. node open, mailbox only for partners); 'digi' ignores it.
"""
import fnmatch
import re

ACTIONS = ('reject', 'ignore')
KINDS = ('sabm', 'digi', 'l4')
MAX_CALLS = 200             # entries per port
MAX_STATIONS = 32
MAX_PORT_ID = 255
NO_ALLOW_TYPES = ('TELNET',)  # own login there; BPQ offers VALIDCALLS on radio ports only, too (TestBBS point 8)
_ENTRY_RE = re.compile(r'^([A-Z0-9*?]{1,10})(?:-(\d{1,2}))?\Z')


def port_type(port_id) -> str:
    """ Type of a configured port ('' = not configured). Raises if the config cannot be read. """
    from cfg.popt_config import POPT_CFG
    cfg = POPT_CFG.get_port_CFG_fm_id(int(port_id)) or {}
    return str(cfg.get('parm_PortTyp', '') or '').upper()


def getNew_port_allow_entry() -> dict:
    return {'on': False, 'action': 'reject', 'calls': [], 'stations': [], 'digi': True, 'netrom': False}


def norm_entry(text):
    """ 'md7abc-03 ' -> 'MD7ABC-3'; None if not a valid entry (lone '*', bad SSID, other characters). """
    text = str(text or '').strip().upper()
    match = _ENTRY_RE.match(text)
    if match is None:
        return None
    base, ssid = match.group(1), match.group(2)
    if not base.strip('*?') or base.strip('*') == '':
        return None                         # only wildcards: would allow everyone
    if ssid is None:
        return base
    ssid = int(ssid)
    if ssid > 15:
        return None
    return f'{base}-{ssid}'


def entry_problem(text) -> str:
    """ '' if text is a valid entry, else the reason (English, for CLI/GUI) """
    raw = str(text or '').strip().upper()
    if not raw:
        return 'empty'
    if raw.split('-')[0].strip('*?') == '':
        return 'wildcards only (would allow every call)'
    if norm_entry(raw) is None:
        return 'not a call: A-Z 0-9 * ?, at most 10 characters, SSID 0-15'
    return ''


def _norm_list(values, limit) -> list:
    out = []
    for value in values or []:
        if not isinstance(value, str):
            continue
        entry = norm_entry(value)
        if entry and entry not in out:
            out.append(entry)
        if len(out) >= limit:
            break
    return out


def _port_key(port_id):
    try:
        port_id = int(port_id)
    except (TypeError, ValueError):
        return None
    return str(port_id) if 0 <= port_id <= MAX_PORT_ID else None


def normalize_port_allow(cfg) -> dict:
    """ Complete and clean the stored dict: unknown ports/keys dropped, bad entries dropped. """
    out = {}
    if not isinstance(cfg, dict):
        return out
    for port_id, ent in cfg.items():
        key = _port_key(port_id)
        if key is None or not isinstance(ent, dict):
            continue
        new = getNew_port_allow_entry()
        for flag in ('on', 'digi', 'netrom'):
            if flag in ent:
                new[flag] = bool(ent[flag])
        if ent.get('action') in ACTIONS:
            new['action'] = ent['action']
        new['calls'] = _norm_list(ent.get('calls'), MAX_CALLS)
        new['stations'] = _norm_list(ent.get('stations'), MAX_STATIONS)
        out[key] = new
    return out


def validate_port_allow(cfg) -> list:
    """ Errors as (path, message) for SecurityAdmin.set_cfg (no silent dropping of what a person typed). """
    errors = []
    if not isinstance(cfg, dict):
        return [('port_allow', 'no dict')]
    for port_id, ent in cfg.items():
        path = f'port_allow.{port_id}'
        if _port_key(port_id) is None:
            errors.append((path, f'port id 0..{MAX_PORT_ID}'))
            continue
        if not isinstance(ent, dict):
            errors.append((path, 'no dict'))
            continue
        if 'action' in ent and ent['action'] not in ACTIONS:
            errors.append((f'{path}.action', f'one of {ACTIONS}'))
        for key, limit in (('calls', MAX_CALLS), ('stations', MAX_STATIONS)):
            values = ent.get(key, []) or []
            if not isinstance(values, (list, tuple)):
                errors.append((f'{path}.{key}', 'no list'))
                continue
            if len(values) > limit:
                errors.append((f'{path}.{key}', f'more than {limit} entries'))
            for idx, value in enumerate(values):
                problem = entry_problem(value) if isinstance(value, str) else 'no text'
                if problem:
                    errors.append((f'{path}.{key}[{idx}]', f'{value!r}: {problem}'))
    return errors


def split_call(call) -> tuple:
    """ 'md7abc-3' -> ('MD7ABC', 3); no SSID -> 0 """
    base, _sep, ssid = str(call or '').strip().upper().partition('-')
    try:
        ssid = int(ssid) if ssid else 0
    except ValueError:
        ssid = -1                           # never matches an entry with SSID
    return base, ssid


class _Patterns:
    """ compiled entries of one list: exact keys for speed, wildcard entries checked in order """
    __slots__ = ('exact_any', 'exact_ssid', 'wild')

    def __init__(self, entries):
        self.exact_any, self.exact_ssid, self.wild = set(), set(), []
        for entry in entries:
            base, _sep, ssid = entry.partition('-')
            ssid = int(ssid) if ssid else None
            if '*' in base or '?' in base:
                self.wild.append((base, ssid))
            elif ssid is None:
                self.exact_any.add(base)
            else:
                self.exact_ssid.add((base, ssid))

    def __len__(self):
        return len(self.exact_any) + len(self.exact_ssid) + len(self.wild)

    def match(self, call) -> bool:
        base, ssid = split_call(call)
        if not base:
            return False
        if base in self.exact_any or (base, ssid) in self.exact_ssid:
            return True
        return any(fnmatch.fnmatchcase(base, pat) and (want is None or want == ssid) for pat, want in self.wild)


class PortAllow:
    """ The checking side. apply() swaps the compiled table as a whole (port threads read it lock free). """

    def __init__(self):
        self._table = {}                    # int port_id -> (entry dict, calls _Patterns, stations _Patterns)
        self.generation = 0

    def apply(self, cfg: dict):
        table = {}
        for key, ent in normalize_port_allow(cfg).items():
            table[int(key)] = (ent, _Patterns(ent['calls']), _Patterns(ent['stations']))
        self._table = table
        self.generation += 1

    def entry(self, port_id):
        row = self._table.get(int(port_id))
        return row[0] if row else None

    def check(self, port_id, call, kind='sabm', station='') -> str:
        """ '' = accept, else the port's action ('reject' / 'ignore'). May raise on bad input: the engine
            catches it and answers fail-closed. """
        if kind not in KINDS:
            raise ValueError(f'kind {kind!r}')
        row = self._table.get(int(port_id))
        if row is None:
            return ''
        ent, calls, stations = row
        if not ent['on']:
            return ''
        if kind == 'digi' and not ent['digi']:
            return ''
        if kind == 'l4' and not ent['netrom']:
            return ''
        if kind != 'digi' and len(stations) and station and not stations.match(station):
            return ''                       # the list covers other own stations of this port only
        return '' if calls.match(call) else ent['action']

    def action_of(self, port_id) -> str:
        """ the action for a failed check (B-0318: an error never means 'accept') """
        ent = self.entry(port_id)
        return ent['action'] if ent else 'reject'

    def ports_on(self) -> list:
        return sorted(pid for pid, row in self._table.items() if row[0]['on'])
