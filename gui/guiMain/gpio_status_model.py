"""
P182 (KOORDINATION>DIREWOLF-60, sketch DEV-Direwolf/planung/SKIZZE_GPIO_STATUS_TXSPERRE.md 1.3): the Tk-free model
of the frame "GPIO status" (B-0049). Input: the answer of the query ext.gpio_status ({'ports': [...]}, core/
ext_process/gpio_status.port_status); output: display rows with texts, a state key for colour AND symbol, and a
hint text - never colour alone (GUI-2 rule 5).

No answer, an error or an old answer: the last rows stay, marked stale (grey, with the text "stale"), never shown as
"off". Python >= 3.8, no Tk.
"""
from typing import Callable, List, Optional

POLL_MS = 500               # the frame asks this often while it is shown (GUI-2 rule 3)
STALE_S = 3.0               # an answer older than this is stale
SIG_ORDER = ('ptt', 'dcd_led', 'txinh', 'popt_dcd', 'popt_ptt')

# state key -> gui/settings/port_settings/common.STATE_COLORS / STATE_SYMBOL
STATE_ON = 'up'
STATE_OFF = 'off'
STATE_HINT = 'wait'
STATE_UNKNOWN = 'off'

TEXTS = {   # English fallback (the string table has the 11 languages, cfg/string_tab_direwolf.py)
    'dw_gs_title': 'GPIO status',
    'dw_gs_all': 'All Dire Wolf ports',
    'dw_gs_port': 'Port {}',
    'dw_gs_none': 'No port with Dire Wolf or a GPIO input of its own',
    'dw_gs_col_signal': 'Signal',
    'dw_gs_col_pin': 'Pin',
    'dw_gs_col_state': 'State',
    'dw_gs_col_since': 'Since',
    'dw_gs_col_changes': 'Changes',
    'dw_gs_sig_ptt': 'PTT (Dire Wolf)',
    'dw_gs_sig_dcd_led': 'DCD LED (Dire Wolf)',
    'dw_gs_sig_txinh': 'TXINH (Dire Wolf)',
    'dw_gs_sig_popt_dcd': 'DCD input (PoPT)',
    'dw_gs_sig_popt_ptt': 'PTT input (PoPT)',
    'dw_gs_on': 'on',
    'dw_gs_off': 'off',
    'dw_gs_unknown': 'unknown',
    'dw_gs_no_gpio': 'no GPIO',
    'dw_gs_stale': 'stale - no answer',
    'dw_gs_hint_mismatch': 'Dire Wolf and the pin disagree: wrong pin or polarity?',
    'dw_gs_hint_fallback': 'Input not in use (refused or given up), see the setup check',
    'dw_gs_hint_no_lines': 'No PTT/DCD lines from Dire Wolf yet (TX confirmation off?)',
    'dw_gs_hint_not_running': 'Dire Wolf is not running',
    'dw_gs_no_levels': 'Pin levels cannot be read on this computer (no pinctrl)',
    'dw_gs_open': 'Details …',
}


def since_text(seconds) -> str:
    """ '4 s', '12 min', '3 h', '' (not known); units are the same in every language """
    if seconds is None:
        return ''
    try:
        s = max(0, int(seconds))
    except (TypeError, ValueError):
        return ''
    if s < 120:
        return f'{s} s'
    if s < 7200:
        return f'{s // 60} min'
    return f'{s // 3600} h'


def pin_text(pin, tr) -> str:
    if pin is None:
        return tr('dw_gs_no_gpio')
    return f'GPIO {pin}' if isinstance(pin, int) else str(pin)


class GpioStatusModel:
    def __init__(self, text: Optional[Callable[[str], str]] = None, stale_s: float = STALE_S):
        self._t = text
        self._stale_s = float(stale_s)
        self._ports = []
        self._t_ok = None
        self._failed = False
        self.error = ''

    def tr(self, key: str) -> str:
        try:
            got = self._t(key) if self._t is not None else None
        except Exception:       # a missing key must not break the view: English
            got = None
        return got or TEXTS.get(key, key)

    # ---------------------------------------------------------------- input
    def update(self, answer, now: float):
        """ an answer of ext.gpio_status """
        ports = answer.get('ports') if isinstance(answer, dict) else None
        if not isinstance(ports, list):
            self.failed('bad answer', now)
            return
        self._ports = [p for p in ports if isinstance(p, dict)]
        self._t_ok = now
        self._failed = False
        self.error = ''

    def failed(self, error, now: float):
        """ refused, timed out, lost: the old rows stay, stale """
        self._failed = True
        self.error = str(error or '')

    def stale(self, now: float) -> bool:
        return self._failed or self._t_ok is None or now - self._t_ok > self._stale_s

    @property
    def has_answer(self) -> bool:
        return self._t_ok is not None

    def port_ids(self) -> List:
        return [p.get('port') for p in self._ports]

    def no_levels(self) -> bool:
        """ a port shows Dire Wolf pins but none of them could be read (no pinctrl here) """
        for p in self._ports:
            pins = [r for r in p.get('rows') or ()
                    if r.get('source') in ('dw', 'pin') and isinstance(r.get('pin'), int)]
            if pins and not p.get('gpio'):
                return True
        return False

    # ---------------------------------------------------------------- output
    def rows(self, now: float, port=None, all_ports: bool = True, stale_word: bool = True) -> List[dict]:
        """ display rows: {port, signal, pin, state, state_key, since, changes, hint, stale}; port None with
            all_ports: every port (signal text with the port number), else only that port; stale_word False: the
            "stale" word is not added to the state (the side tab shows it in its state line) """
        stale = self.stale(now)
        out = []
        for p in self._ports:
            pid = p.get('port')
            if not all_ports and pid != port:
                continue
            rows = sorted((r for r in p.get('rows') or () if isinstance(r, dict)),
                          key=lambda r: SIG_ORDER.index(r.get('sig')) if r.get('sig') in SIG_ORDER else 99)
            for r in rows:
                out.append(self._row(pid, r, stale, with_port=all_ports and len(self._ports) > 1,
                                     stale_word=stale_word))
        return out

    def _row(self, pid, r: dict, stale: bool, with_port: bool, stale_word: bool = True) -> dict:
        state = r.get('state')
        hint_key = r.get('hint') or ''
        if state == 'on':
            text, key = self.tr('dw_gs_on'), STATE_ON
        elif state == 'off':
            text, key = self.tr('dw_gs_off'), STATE_OFF
        else:
            text, key = self.tr('dw_gs_unknown'), STATE_UNKNOWN
        if hint_key in ('mismatch', 'fallback'):
            key = STATE_HINT
        hint = self.tr(f'dw_gs_hint_{hint_key}') if hint_key else ''
        if stale and stale_word:          # side tab: the word is in its state line (head) instead
            text = f"{text} ({self.tr('dw_gs_stale')})"
        signal = self.tr(f"dw_gs_sig_{r.get('sig')}")
        if with_port:
            signal = f"{self.tr('dw_gs_port').format(pid)}: {signal}"
        changes = r.get('changes')
        pin = pin_text(r.get('pin'), self.tr) if 'pin' in r else ''         # the viewer answer has no pins
        return dict(port=pid, signal=signal, pin=pin, state=text, state_key=key,
                    since='' if stale else since_text(r.get('since_s')),
                    changes='' if changes is None else str(changes), hint=hint, stale=stale)

    def head(self, now: float) -> str:
        """ the line above the table: nothing, 'none', 'stale' or the pin-level hint """
        if self.has_answer and not self._ports:
            return self.tr('dw_gs_none')
        if self.stale(now) and self.has_answer:
            return self.tr('dw_gs_stale')
        if self.no_levels():
            return self.tr('dw_gs_no_levels')
        return ''
