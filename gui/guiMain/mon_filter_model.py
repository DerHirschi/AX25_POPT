"""Monitor filter – Tk-free, JSON-able model (DEV-GUI G4).

One filter for the text monitor and the monitor table. The configuration is a plain dict (stored as
``gui_cfg_mon_filter``), so the CLI (MONITOR) or a remote GUI can use the same model later (B-0049).

Configuration (all keys optional; ``normalize()`` fills defaults and drops unknown values)::

    {'version': 1, 'enabled': False,
     'calls': {'mode': 'off'|'show'|'hide', 'patterns': ['MD1*', 'TEST01-5'], 'fields': ['from', 'to', 'via']},
     'ctl':   {'mode': 'off'|'show'|'hide', 'types': ['I', 'RR', 'UI', ...]},
     'pid':   {'mode': 'off'|'show'|'hide', 'pids': ['0xf0', '0xcf', ...]}}

Rules
-----
* A frame is shown if every active part (mode not 'off') passes: 'show' = must match, 'hide' = must not match.
* Call patterns: case-insensitive, ``*`` and ``?`` as wildcards. Without SSID (``MD1TES``) the pattern matches
  every SSID (``MD1TES``, ``MD1TES-7``); with SSID (``MD1TES-7``) only that one. A call matches if one of the
  selected fields (from / to / any via) matches one pattern.
* Frame types: single types (I, RR, RNR, REJ, SREJ, SABM, SABME, DISC, DM, UA, FRMR, UI, TEST, XID) or the groups
  ``S`` (supervisory) and ``U`` (unnumbered without UI).
* PID: hex strings as in the frame (``pid_hex``, e.g. ``0xf0``). Only I and UI frames carry a PID; other frames
  are not affected by the PID part.

Frames are the monitor dicts from the core (``from_call_str``, ``to_call_str``, ``via_calls_str``, ``ctl_flag``,
``ctl_pid``, ``pid_hex``).
"""
import copy
import fnmatch
import re
from typing import Iterable, List, Optional

from cfg.constant import MAX_PORTS

VERSION = 1
MODES = ('off', 'show', 'hide')
CALL_FIELDS = ('from', 'to', 'via')

S_TYPES = ('RR', 'RNR', 'REJ', 'SREJ')
U_TYPES = ('SABM', 'SABME', 'DISC', 'DM', 'UA', 'FRMR', 'TEST', 'XID')
CTL_TYPES = ('I',) + S_TYPES + U_TYPES + ('UI',)
CTL_GROUPS = {'S': S_TYPES, 'U': U_TYPES}

# PIDs offered in the GUI (name for the label); other hex values are kept if configured
PID_NAMES = {
    '0xf0': 'Text',
    '0xcf': 'NET/ROM',
    '0xcc': 'IP',
    '0xcd': 'ARP',
    '0xce': 'FlexNet',
    '0x8':  'Segment',
    '0x1':  'X.25',
}

_PID_RE = re.compile(r'^0x[0-9a-f]{1,2}\Z')
_PATTERN_RE = re.compile(r'^[A-Z0-9*?]{1,9}(-[0-9*?]{1,2})?\Z')


def default_config() -> dict:
    return {
        'version': VERSION,
        'enabled': False,
        'calls': {'mode': 'off', 'patterns': [], 'fields': list(CALL_FIELDS)},
        'ctl':   {'mode': 'off', 'types': []},
        'pid':   {'mode': 'off', 'pids': []},
    }


def _mode(val) -> str:
    return val if val in MODES else 'off'


def _unique(items: Iterable) -> list:
    out = []
    for x in items:
        if x not in out:
            out.append(x)
    return out


def clean_pattern(text) -> str:
    """Upper case, no blanks; '' if it is not a usable call pattern."""
    pat = str(text or '').strip().upper().replace(' ', '')
    return pat if _PATTERN_RE.match(pat) else ''


def parse_patterns(text: str) -> List[str]:
    """'md1*, TEST01-5 ;x' -> ['MD1*', 'TEST01-5'] (invalid parts are dropped)."""
    parts = re.split(r'[\s,;]+', str(text or ''))
    return _unique(p for p in (clean_pattern(x) for x in parts) if p)


def clean_pid(val) -> str:
    """'F0', '0xF0', 240 -> '0xf0'; '' if not a PID byte."""
    if isinstance(val, bool):
        return ''
    if isinstance(val, int):
        num = val
    else:
        s = str(val or '').strip().lower()
        if not s:
            return ''
        try:
            num = int(s, 16)
        except ValueError:
            return ''
    if not 0 <= num <= 0xFF:
        return ''
    pid = hex(num)
    return pid if _PID_RE.match(pid) else ''


def normalize(cfg) -> dict:
    """A valid configuration from anything stored (missing, old or broken values -> defaults)."""
    out = default_config()
    if not isinstance(cfg, dict):
        return out
    out['enabled'] = bool(cfg.get('enabled', False))

    calls = cfg.get('calls')
    if isinstance(calls, dict):
        out['calls']['mode'] = _mode(calls.get('mode'))
        pats = calls.get('patterns', [])
        if isinstance(pats, (list, tuple)):
            out['calls']['patterns'] = _unique(p for p in (clean_pattern(x) for x in pats) if p)
        fields = calls.get('fields', CALL_FIELDS)
        if isinstance(fields, (list, tuple)):
            fields = [f for f in CALL_FIELDS if f in fields]
            out['calls']['fields'] = fields or list(CALL_FIELDS)

    ctl = cfg.get('ctl')
    if isinstance(ctl, dict):
        out['ctl']['mode'] = _mode(ctl.get('mode'))
        types = ctl.get('types', [])
        if isinstance(types, (list, tuple)):
            wanted = {str(t).upper() for t in types}
            out['ctl']['types'] = [t for t in ('S', 'U') + CTL_TYPES if t in wanted]

    pid = cfg.get('pid')
    if isinstance(pid, dict):
        out['pid']['mode'] = _mode(pid.get('mode'))
        pids = pid.get('pids', [])
        if isinstance(pids, (list, tuple)):
            out['pid']['pids'] = _unique(p for p in (clean_pid(x) for x in pids) if p)
    return out


def _call_regex(pattern: str):
    if '-' in pattern:
        body = fnmatch.translate(pattern)
    else:
        # no SSID in the pattern: any SSID (or none)
        body = fnmatch.translate(pattern + '-*') + '|' + fnmatch.translate(pattern)
    return re.compile(body, re.IGNORECASE)


class MonitorFilter:
    """Compiled filter; ``match(frame)`` True = show the frame."""

    def __init__(self, cfg: Optional[dict] = None):
        self.cfg = normalize(cfg)
        calls = self.cfg['calls']
        self._call_res = [_call_regex(p) for p in calls['patterns']]
        self._call_fields = set(calls['fields'])
        types = set()
        for t in self.cfg['ctl']['types']:
            types.update(CTL_GROUPS.get(t, (t,)))
        self._ctl_types = types
        self._pids = set(self.cfg['pid']['pids'])
        self._active = self.cfg['enabled'] and any((
            calls['mode'] != 'off' and self._call_res,
            self.cfg['ctl']['mode'] != 'off' and self._ctl_types,
            self.cfg['pid']['mode'] != 'off' and self._pids,
        ))

    @property
    def active(self) -> bool:
        """False: every frame is shown (filter off or nothing selected)."""
        return bool(self._active)

    def to_config(self) -> dict:
        return copy.deepcopy(self.cfg)

    def _calls_of(self, frame: dict) -> list:
        out = []
        if 'from' in self._call_fields:
            out.append(str(frame.get('from_call_str', '')))
        if 'to' in self._call_fields:
            out.append(str(frame.get('to_call_str', '')))
        if 'via' in self._call_fields:
            out.extend(str(c) for c in frame.get('via_calls_str', []) or [])
        return [c for c in out if c]

    @staticmethod
    def _passes(mode: str, hit: bool) -> bool:
        return hit if mode == 'show' else not hit

    def match(self, frame: dict) -> bool:
        if not self._active:
            return True
        calls_mode = self.cfg['calls']['mode']
        if calls_mode != 'off' and self._call_res:
            calls = self._calls_of(frame)
            hit = any(rx.match(c) for c in calls for rx in self._call_res)
            if not self._passes(calls_mode, hit):
                return False
        ctl_mode = self.cfg['ctl']['mode']
        if ctl_mode != 'off' and self._ctl_types:
            hit = str(frame.get('ctl_flag', '')) in self._ctl_types
            if not self._passes(ctl_mode, hit):
                return False
        pid_mode = self.cfg['pid']['mode']
        if pid_mode != 'off' and self._pids and frame.get('ctl_pid', False):
            hit = clean_pid(frame.get('pid_hex', '')) in self._pids
            if not self._passes(pid_mode, hit):
                return False
        return True

    def filter(self, frames: Iterable[dict]) -> List[dict]:
        if not self._active:
            return list(frames)
        return [f for f in frames if self.match(f)]

    def summary(self) -> dict:
        """Short description for a label: {'active': bool, 'calls': ..., 'ctl': ..., 'pid': ...} (texts are the
        caller's job – language tables)."""
        c = self.cfg
        return {
            'active': self.active,
            'calls': (c['calls']['mode'], list(c['calls']['patterns'])),
            'ctl': (c['ctl']['mode'], list(c['ctl']['types'])),
            'pid': (c['pid']['mode'], [PID_NAMES.get(p, p) for p in c['pid']['pids']]),
        }


def describe(flt: MonitorFilter, tr) -> str:
    """One line for the side bar, e.g. 'Filter: MD1*, TEST01 | −S | +NET/ROM'.
    ``tr(key)`` returns the language text (monf_info_off / monf_info_on / monf_info_empty)."""
    cfg = flt.cfg
    if not cfg['enabled']:
        return tr('monf_info_off')
    if not flt.active:
        return tr('monf_info_empty')
    parts = []
    for part, items in (('calls', cfg['calls']['patterns']), ('ctl', cfg['ctl']['types']),
                        ('pid', [PID_NAMES.get(p, p) for p in cfg['pid']['pids']])):
        mode = cfg[part]['mode']
        if mode == 'off' or not items:
            continue
        parts.append(('+' if mode == 'show' else '\u2212') + ', '.join(items))
    return tr('monf_info_on').format(' | '.join(parts))


def normalize_ports_off(val, known_ports: Optional[Iterable[int]] = None) -> List[int]:
    """Stored list of ports with monitor output off -> clean sorted int list, only 0..MAX_PORTS-1
    (unknown ports kept unless known_ports is given)."""
    if not isinstance(val, (list, tuple, set)):
        return []
    out = set()
    for p in val:
        if isinstance(p, bool) or isinstance(p, float) and not p.is_integer():
            continue
        try:
            port_id = int(p)
        except (TypeError, ValueError):
            continue
        if 0 <= port_id < MAX_PORTS:
            out.add(port_id)
    if known_ports is not None:
        out &= {int(p) for p in known_ports}
    return sorted(out)


def only_call_config(cfg, call: str) -> dict:
    """RM1 'Monitor: only this call': the filter cfg with the call filter set to show just this call
    (all call fields); the frame type and PID parts stay as they are."""
    cfg = normalize(cfg)
    pattern = clean_pattern(str(call or '').rstrip('*'))
    if not pattern:
        return cfg
    cfg['enabled'] = True
    cfg['calls'] = {'mode': 'show', 'patterns': [pattern], 'fields': list(CALL_FIELDS)}
    return cfg


# ---- Quick filter bar above the text monitor (GUI-71 / plan GUI-Ausbau §1) ----
# Frame-type presets of the bar: name -> ctl part of the filter config. 'all' = frame type part off.
QUICK_PRESETS = {
    'all':   {'mode': 'off', 'types': []},
    'ui':    {'mode': 'show', 'types': ['UI']},
    'no_ui': {'mode': 'hide', 'types': ['UI']},
    'no_su': {'mode': 'hide', 'types': ['S', 'U']},
    'i_ui':  {'mode': 'show', 'types': ['I', 'UI']},
}
QUICK_ORDER = ('all', 'ui', 'no_ui', 'no_su', 'i_ui')
QUICK_CUSTOM = 'custom'      # the dialog set something the presets cannot show
HIDE_PREFIX = '-'            # '-MD1*, TEST01' in the call field = hide these calls


def quick_calls_text(cfg) -> str:
    """Call part of a filter config as text for the bar: 'MD1*, TEST01', '-MD1*' (hide) or ''."""
    calls = normalize(cfg)['calls']
    if calls['mode'] == 'off' or not calls['patterns']:
        return ''
    text = ', '.join(calls['patterns'])
    return HIDE_PREFIX + text if calls['mode'] == 'hide' else text


def quick_preset(cfg) -> str:
    """Name of the preset that matches the frame type part, else QUICK_CUSTOM."""
    ctl = normalize(cfg)['ctl']
    if ctl['mode'] == 'off' or not ctl['types']:
        return 'all'
    for name in QUICK_ORDER:
        want = QUICK_PRESETS[name]
        if want['mode'] == ctl['mode'] and set(want['types']) == set(ctl['types']):
            return name
    return QUICK_CUSTOM


def quick_config(cfg, calls_text=None, preset=None) -> dict:
    """The filter config after an input in the bar. ``calls_text`` None = keep the call part, '' = call part off,
    else 'show' these calls (prefix '-' = 'hide'), in all call fields unless the dialog chose fields.
    ``preset`` None or QUICK_CUSTOM = keep the frame type part. PID part stays. A change switches the filter on;
    nothing left to filter (no calls, preset 'all', no PID rule) switches it off."""
    cfg = normalize(cfg)
    if calls_text is not None:
        text = str(calls_text).strip()
        mode = 'show'
        if text.startswith(HIDE_PREFIX):
            mode, text = 'hide', text[len(HIDE_PREFIX):]
        patterns = parse_patterns(text)
        if patterns:
            cfg['calls']['mode'], cfg['calls']['patterns'] = mode, patterns
        else:
            cfg['calls']['mode'], cfg['calls']['patterns'] = 'off', []
    if preset in QUICK_PRESETS:
        cfg['ctl'] = copy.deepcopy(QUICK_PRESETS[preset])
    if calls_text is not None or preset in QUICK_PRESETS:
        cfg['enabled'] = MonitorFilter(dict(cfg, enabled=True)).active
    return cfg
