"""Monitor colours by category (DEV-GUI G6b, question 12) – Tk-free, JSON-capable.

On top of the port colours (parm_mon_clr_*), a frame of a switched-on category gets its own foreground
colour. Stored in gui_main_parm['gui_cfg_mon_cat_colors']::

    {'pms': {'on': False, 'fg': '#ffb000'}, 'prp': {...}, 'netrom': {...}, 'aprs': {...}}

Default: all off, so the monitor looks as before.
Categories, first match wins (CATEGORIES order):
    pms     from or to the own PMS/BBS call (any SSID; exactly that call when its base call is also one of the
            own station calls, KOORDINATION>GUI-2-43: else every frame of the own station got the PMS colour)
    prp     frame carries PRP data (prp_mon)
    netrom  NET/ROM (netrom_cfg or PID 0xcf)
    aprs    UI frame, PID 0xf0, destination APxxxx or ALL/QST/CQ/BEACON
"""
import re

CFG_KEY = 'gui_cfg_mon_cat_colors'     # in gui_main_parm; proposed to DEV-Config (GUI>CONFIG-6), rename here only
CATEGORIES = ('pms', 'prp', 'netrom', 'aprs')
DEFAULT_FG = {
    'pms':    '#ffb000',
    'prp':    '#ff6ec7',
    'netrom': '#00d0ff',
    'aprs':   '#b0ff40',
}
APRS_DEST_EXTRA = ('ALL', 'QST', 'CQ', 'BEACON')
_COLOR_RE = re.compile(r'^#[0-9a-fA-F]{6}\Z')


def default_config() -> dict:
    return {cat: {'on': False, 'fg': DEFAULT_FG[cat]} for cat in CATEGORIES}


def clean_color(val, default: str) -> str:
    if isinstance(val, str) and _COLOR_RE.match(val.strip()):
        return val.strip().lower()
    return default


def normalize(cfg) -> dict:
    """Any stored value (old, broken, partial) -> complete config."""
    out = default_config()
    if not isinstance(cfg, dict):
        return out
    for cat in CATEGORIES:
        ent = cfg.get(cat)
        if not isinstance(ent, dict):
            continue
        out[cat]['on'] = bool(ent.get('on', False))
        out[cat]['fg'] = clean_color(ent.get('fg'), DEFAULT_FG[cat])
    return out


def check(cfg: dict) -> list:
    """Form values -> [(category, bad value)]; empty = ok. Colours must be #rrggbb."""
    bad = []
    for cat in CATEGORIES:
        fg = (cfg.get(cat) or {}).get('fg')
        if not (isinstance(fg, str) and _COLOR_RE.match(fg.strip())):
            bad.append((cat, str(fg)))
    return bad


def base_call(call) -> str:
    return str(call or '').split('-')[0].strip().upper()


def full_call(call) -> str:
    """ call with SSID as in the monitor: upper case, '-0' dropped """
    call = str(call or '').strip().upper()
    return call[:-2] if call.endswith('-0') else call


def tag_name(cat: str) -> str:
    return f'cat_{cat}'


class MonitorColors:
    def __init__(self, cfg=None, pms_calls=(), own_calls=()):
        self.cfg = normalize(cfg)
        self.set_pms_calls(pms_calls, own_calls)

    def set_pms_calls(self, calls, own_calls=()):
        """ own_calls: the station calls; a PMS sharing their base call is matched with its SSID only """
        own = {base_call(c) for c in (own_calls or ())}
        calls = [c for c in (calls or ()) if base_call(c) and base_call(c) != 'NOCALL']
        self._pms = {base_call(c) for c in calls if base_call(c) not in own}
        self._pms_exact = {full_call(c) for c in calls if base_call(c) in own}

    def _pms_call(self, call) -> bool:
        return base_call(call) in self._pms or full_call(call) in self._pms_exact

    @property
    def active(self) -> bool:
        return any(ent['on'] for ent in self.cfg.values())

    def to_config(self) -> dict:
        return normalize(self.cfg)

    def category(self, frame: dict):
        """Category of a monitor frame dict (ax25frame conf), or None. Only switched-on categories count."""
        if not self.active or not isinstance(frame, dict):
            return None
        for cat in CATEGORIES:
            if self.cfg[cat]['on'] and self._is(cat, frame):
                return cat
        return None

    def _is(self, cat: str, frame: dict) -> bool:
        if cat == 'pms':
            return self._pms_call(frame.get('from_call_str')) or self._pms_call(frame.get('to_call_str'))
        if cat == 'prp':
            return frame.get('prp_mon') is not None
        if cat == 'netrom':
            return bool(frame.get('netrom_cfg')) or frame.get('pid_hex') == '0xcf'
        if cat == 'aprs':
            if frame.get('ctl_flag') != 'UI' or frame.get('pid_hex') != '0xf0':
                return False
            dest = base_call(frame.get('to_call_str'))
            return dest.startswith('AP') or dest in APRS_DEST_EXTRA
        return False
