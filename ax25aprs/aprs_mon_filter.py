"""
    PoPT - APRS monitor filter (PRIO 23 G3, SKIZZE_APRS_GUI §3.2). Tk-free, Python >= 3.8.

    One filter for all tables and the text monitor of the APRS monitor. It works on the decoded packet
    dicts (aprslib + PoPT keys: port_id, rx_time, locator, distance), so a changed filter can be applied
    to rows already shown.

        flt = APRSMonFilter({'calls': 'MD1*, MD2AB', 'types': ['pos', 'wx'], 'source': 'rf'})
        flt.matches(pack) -> bool

    Criteria (all set criteria must match):
      calls   patterns with * and ? (comma or space separated), case-insensitive, matched against
              from, to, object/item name and the message addressee
      types   pos wx msg obj status telem other (pack_type())
      source  all | rf | is (APRS-IS = port_id APRS_INET_PORT_ID)
      port    '' = all, else the port id as text
      digi    patterns against the path entries (the '*' of a used hop is ignored)
      text    in comment/status/message text or RAW; substring, or a regular expression with
              regex=True (at most MAX_REGEX_LEN characters, nested quantifiers refused, only the first
              MAX_TEXT_SCAN characters are searched)
    A criterion that cannot be used (bad regex) is ignored and named in .error.
"""
import fnmatch
import re

from ax25aprs.aprs_constant import APRS_INET_PORT_ID

PACK_TYPES = ('pos', 'wx', 'msg', 'obj', 'status', 'telem', 'other')
SOURCES = ('all', 'rf', 'is')
MAX_REGEX_LEN = 200
MAX_TEXT_SCAN = 1024
MAX_PATTERNS = 50
# a group with a quantifier inside that is repeated again: (a+)+, (.*)*, (x|y+){2,} ... (catastrophic
# backtracking); refused rather than risked in the Tk thread
_NESTED_QUANT = re.compile(r'\([^()]*[+*}][^()]*\)\s*[+*{]')
_POS_FORMATS = ('uncompressed', 'compressed', 'mic-e', 'nmea')


def pack_type(pack: dict) -> str:
    """ coarse type of a decoded APRS packet for the filter and the type column """
    if not isinstance(pack, dict):
        return 'other'
    fmt = str(pack.get('format', '') or '')
    if pack.get('weather') or fmt == 'wx':
        return 'wx'
    if fmt in ('message', 'bulletin', 'announcement', 'group-bulletin'):     # PRIO 37 B7
        return 'msg'
    if fmt in ('object', 'item'):
        return 'obj'
    if fmt == 'status':
        return 'status'
    if fmt.startswith('telemetry') or pack.get('telemetry') or fmt == 'telemetry-message':
        return 'telem'
    if fmt in _POS_FORMATS or pack.get('latitude') is not None:
        return 'pos'
    return 'other'


def pack_source(pack: dict) -> str:
    return 'is' if str(pack.get('port_id', '')) == APRS_INET_PORT_ID else 'rf'


def _split_patterns(text) -> list:
    if isinstance(text, (list, tuple)):
        parts = [str(p) for p in text]
    else:
        parts = re.split(r'[\s,;]+', str(text or ''))
    out = []
    for part in parts:
        part = part.strip().upper()
        if part and part not in out:
            out.append(part)
    return out[:MAX_PATTERNS]


def _compile_patterns(patterns: list):
    """ wildcard patterns -> one compiled regex (fnmatch, case-insensitive), None = no patterns """
    if not patterns:
        return None
    return re.compile('|'.join(f'(?:{fnmatch.translate(p)})' for p in patterns), re.IGNORECASE)


def check_regex(pattern: str):
    """ (compiled regex, '') or (None, reason) """
    if len(pattern) > MAX_REGEX_LEN:
        return None, 'too_long'
    if _NESTED_QUANT.search(pattern):
        return None, 'nested'
    try:
        return re.compile(pattern, re.IGNORECASE), ''
    except re.error:
        return None, 'invalid'


def getNew_mon_filter_cfg() -> dict:
    return {
        'calls': '',
        'types': list(PACK_TYPES),
        'source': 'all',
        'port': '',
        'digi': '',
        'text': '',
        'regex': False,
        'tables': True,         # apply to the tables
        'monitor': True,        # apply to the text monitor
    }


def normalize_mon_filter_cfg(cfg) -> dict:
    out = getNew_mon_filter_cfg()
    if not isinstance(cfg, dict):
        return out
    out['calls'] = ', '.join(_split_patterns(cfg.get('calls', '')))
    types = cfg.get('types')
    if isinstance(types, (list, tuple, set)):
        out['types'] = [t for t in PACK_TYPES if t in types]
    if cfg.get('source') in SOURCES:
        out['source'] = cfg['source']
    out['port'] = str(cfg.get('port', '') or '').strip()
    out['digi'] = ', '.join(_split_patterns(cfg.get('digi', '')))
    out['text'] = str(cfg.get('text', '') or '')[:MAX_REGEX_LEN]
    for key in ('regex', 'tables', 'monitor'):
        if key in cfg:
            out[key] = bool(cfg[key])
    return out


class APRSMonFilter:
    def __init__(self, cfg=None):
        self.cfg = normalize_mon_filter_cfg(cfg)
        self.error = ''
        self._calls = _compile_patterns(_split_patterns(self.cfg['calls']))
        self._digi = _compile_patterns(_split_patterns(self.cfg['digi']))
        self._types = set(self.cfg['types'])
        self._all_types = self._types == set(PACK_TYPES)
        self._text = None
        self._regex = None
        text = self.cfg['text']
        if text:
            if self.cfg['regex']:
                self._regex, self.error = check_regex(text)
            else:
                self._text = text.lower()

    def is_active(self) -> bool:
        cfg = self.cfg
        return bool(self._calls or self._digi or not self._all_types or cfg['source'] != 'all' or cfg['port']
                    or self._text or self._regex)

    def applies_to_tables(self) -> bool:
        return self.cfg['tables'] and self.is_active()

    def applies_to_monitor(self) -> bool:
        return self.cfg['monitor'] and self.is_active()

    def matches(self, pack: dict, check_type: bool = True) -> bool:
        """ check_type False: tables of stations/objects (the entry is no single packet) """
        if not isinstance(pack, dict):
            return False
        cfg = self.cfg
        if check_type and not self._all_types and pack_type(pack) not in self._types:
            return False
        if cfg['source'] != 'all' and pack_source(pack) != cfg['source']:
            return False
        if cfg['port'] and str(pack.get('port_id', '')) != cfg['port']:
            return False
        if self._calls is not None:
            names = (pack.get('from'), pack.get('to'), pack.get('object_name'), pack.get('name'),
                     pack.get('addresse'), pack.get('node_id'))
            if not any(n and self._calls.match(str(n).strip()) for n in names):
                return False
        if self._digi is not None:
            path = pack.get('path') or []
            if not any(self._digi.match(str(hop).rstrip('*')) for hop in path):
                return False
        if self._text is not None or self._regex is not None:
            hay = ' '.join(str(pack.get(k) or '') for k in ('comment', 'status', 'message_text', 'text', 'raw'))
            hay = hay[:MAX_TEXT_SCAN]
            if self._regex is not None:
                if not self._regex.search(hay):
                    return False
            elif self._text not in hay.lower():
                return False
        return True
