"""
Printer output for old dot matrix and line printers (DEV-TNC, R40 stage 1; sketch planung/DRUCKER/
SKIZZE_NADELDRUCKER.md, agreed with DEV-Config CONFIG>TNC-5). Tk-free; imports nothing from ax25/core/gui
(cfg.popt_config loads it).

    POPT_CFG.get_printer_cfg() -> normalized copy of getNew_printer_cfg()

Target (where the bytes go):
  target        'device' (raw device: /dev/lp0, /dev/usb/lp0, Windows LPT1 or \\\\host\\printer),
                'serial' (pyserial), 'lpr' (lpr/lp of CUPS, only when installed), 'file' (append to a file)
  device, serial_*, lpr_queue, file: the target's parameters (machine-local: an import never takes them)
Form (user N108: as compatible as possible, everything adjustable; plain text with CR LF and FF by default):
  codec         'cp437', 'cp850', 'ascii' (umlauts transcribed) or 'germany' (ISO 646 German: umlauts on the
                ASCII positions [ \\ ] { | } ~ @; with ESC/P the printer is switched by ESC R 2)
  columns       characters per line (presets 80, 136); page_lines: lines per page (presets 66 = 11 inch,
                70 = A4, 72 = 12 inch); margin_left (columns), margin_top / margin_bottom (lines)
  eol           line end 'crlf' (default), 'lf', 'cr' (some printers add an LF to every CR themselves)
  form_feed     'page' (after every page), 'end' (after the print), 'never'
  header        header line with title and page on every page; timestamp: time before every line (stage 2)
  control       'none' (plain text, default), 'escp' (Epson ESC/P), 'ibm' (IBM Proprinter), 'custom' (own
                sequences custom_init before and custom_exit after the print: text with <ESC>-style names or
                hex bytes, parse_sequence(); machine-local like the paths)
  condensed     condensed print; bold_own: own lines bold (stage 2)
Echo printing (stage 2, kept over a restart): monitor, channels, buffer_lines, flush_s.

Everything is off by default ('on' False). Unknown keys are dropped, a value of the wrong type or outside its
choices gives the default, numbers are clamped. Old configs without the key get the defaults at load.
"""
import re

from cfg.constant import MAX_SYSOP_CH

TARGETS = ('device', 'serial', 'lpr', 'file')
CODECS = ('cp437', 'cp850', 'ascii', 'germany')
COLUMN_PRESETS = (80, 136)
PAGE_LINE_PRESETS = (66, 70, 72)
EOLS = ('crlf', 'lf', 'cr')
EOL_BYTES = {'crlf': '\r\n', 'lf': '\n', 'cr': '\r'}
FORM_FEEDS = ('page', 'end', 'never')
CONTROLS = ('none', 'escp', 'ibm', 'custom')
SERIAL_BAUDS = (300, 600, 1200, 2400, 4800, 9600, 19200)
SERIAL_BITS = (7, 8)
SERIAL_PARITIES = ('N', 'E', 'O')
SERIAL_STOPS = (1, 2)
SERIAL_FLOWS = ('none', 'rtscts', 'dsrdtr', 'xonxoff')

LIMITS = {
    'columns':       (20, 255),
    'page_lines':    (10, 144),
    'margin_left':   (0, 40),
    'margin_top':    (0, 20),
    'margin_bottom': (0, 20),
    'buffer_lines':  (100, 100000),
    'flush_s':       (5, 600),
}
MIN_TEXT_COLUMNS = 10       # columns - margin_left at least
HEADER_LINES = 2            # header line and the gap below it
SEQUENCE_MAX = 64           # bytes of an own control sequence
SEQUENCE_TEXT_MAX = 400     # characters of its text form
# names in own control sequences: <ESC>@ ... (case ignored); everything else is hex bytes or plain ASCII
SEQUENCE_NAMES = {'NUL': 0, 'BEL': 7, 'BS': 8, 'HT': 9, 'LF': 10, 'VT': 11, 'FF': 12, 'CR': 13, 'SO': 14,
                  'SI': 15, 'DC1': 17, 'DC2': 18, 'DC3': 19, 'DC4': 20, 'CAN': 24, 'ESC': 27, 'FS': 28, 'GS': 29,
                  'RS': 30, 'US': 31, 'DEL': 127}
_HEX_RE = re.compile(r'^\s*(?:[0-9A-Fa-f]{2}\s*)+$')
_NAME_RE = re.compile(r'<([A-Za-z0-9]+)>')
PATH_MAX = 260              # device, serial port, file (Windows MAX_PATH)
QUEUE_MAX = 64
LPR_QUEUE_RE = re.compile(r'^[A-Za-z0-9_.-]*$')       # printer name for lpr -P / lp -d ('' = default printer)
CHANNEL_RANGE = (1, MAX_SYSOP_CH)

CHOICES = {
    'target': TARGETS, 'codec': CODECS, 'eol': EOLS, 'form_feed': FORM_FEEDS,
    'control': CONTROLS, 'serial_baud': SERIAL_BAUDS, 'serial_bits': SERIAL_BITS,
    'serial_parity': SERIAL_PARITIES, 'serial_stop': SERIAL_STOPS, 'serial_flow': SERIAL_FLOWS,
}
BOOLS = ('on', 'header', 'timestamp', 'condensed', 'bold_own', 'monitor')
PATHS = ('device', 'serial_port', 'file')
SEQUENCES = ('custom_init', 'custom_exit')


def getNew_printer_cfg() -> dict:
    return dict(
        on=False,
        target='file',
        device='',
        serial_port='',
        serial_baud=9600,
        serial_bits=8,
        serial_parity='N',
        serial_stop=1,
        serial_flow='rtscts',
        lpr_queue='',
        file='',
        codec='cp437',
        columns=80,
        page_lines=66,
        margin_left=0,
        margin_top=0,
        margin_bottom=0,
        eol='crlf',
        form_feed='page',
        header=False,
        timestamp=False,
        control='none',
        condensed=False,
        bold_own=False,
        custom_init='',
        custom_exit='',
        monitor=False,
        channels=[],
        buffer_lines=5000,
        flush_s=60,
    )


def _int_in(value, low: int, high: int, default: int) -> int:
    """ int within low..high; out of range is clamped, no number (or bool) gives the default """
    if isinstance(value, bool):
        return default
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return min(max(number, low), high)


def _path(value) -> str:
    """ a path: str without control characters and not too long, else '' """
    if not isinstance(value, str) or len(value) > PATH_MAX or any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        return ''
    return value.strip()


def _channels(value) -> list:
    if not isinstance(value, (list, tuple)):
        return []
    low, high = CHANNEL_RANGE
    out = []
    for item in value:
        if isinstance(item, bool) or not isinstance(item, int) or not low <= item <= high or item in out:
            continue
        out.append(item)
    return sorted(out)


def parse_sequence(text):
    """ own control sequence -> bytes, None if invalid. Either hex bytes ('1B 40') or text in which <ESC>,
    <CR>, <27> (decimal) ... stand for single bytes and other printable ASCII characters for themselves. """
    if not isinstance(text, str) or len(text) > SEQUENCE_TEXT_MAX:
        return None
    if not text.strip():
        return b''
    if _HEX_RE.match(text):
        data = bytes.fromhex(''.join(text.split()))
        return data if len(data) <= SEQUENCE_MAX else None
    out = bytearray()
    pos = 0
    for match in _NAME_RE.finditer(text):
        plain = text[pos:match.start()]
        if any(not 32 <= ord(ch) < 127 for ch in plain):
            return None
        out += plain.encode('ascii')
        name = match.group(1).upper()
        if name.isdigit():
            if int(name) > 255:
                return None
            out.append(int(name))
        elif name in SEQUENCE_NAMES:
            out.append(SEQUENCE_NAMES[name])
        else:
            return None
        pos = match.end()
    rest = text[pos:]
    if any(not 32 <= ord(ch) < 127 for ch in rest) or '<' in rest:
        return None
    out += rest.encode('ascii')
    return bytes(out) if len(out) <= SEQUENCE_MAX else None


def fit_margins(cfg: dict) -> dict:
    """ margins that leave room for text (MIN_TEXT_COLUMNS, one body line); changes cfg and returns it """
    cfg['margin_left'] = min(cfg['margin_left'], cfg['columns'] - MIN_TEXT_COLUMNS)
    room = cfg['page_lines'] - 1 - (HEADER_LINES if cfg['header'] else 0)
    cfg['margin_top'] = min(cfg['margin_top'], room)
    cfg['margin_bottom'] = min(cfg['margin_bottom'], room - cfg['margin_top'])
    return cfg


def normalize_printer_cfg(raw) -> dict:
    """ Config value -> a new, valid dict (defaults for missing or invalid values, unknown keys dropped). """
    raw = raw if isinstance(raw, dict) else {}
    result = getNew_printer_cfg()
    for key in BOOLS:
        if isinstance(raw.get(key), bool):
            result[key] = raw[key]
    for key, choices in CHOICES.items():
        value = raw.get(key, result[key])
        if not isinstance(value, bool) and value in choices and type(value) is type(result[key]):
            result[key] = value
    for key in PATHS:
        if key in raw:
            result[key] = _path(raw[key])
    queue = raw.get('lpr_queue', '')
    result['lpr_queue'] = queue if isinstance(queue, str) and len(queue) <= QUEUE_MAX and LPR_QUEUE_RE.match(queue) else ''
    for key, (low, high) in LIMITS.items():
        result[key] = _int_in(raw.get(key, result[key]), low, high, result[key])
    result['channels'] = _channels(raw.get('channels', []))
    for key in SEQUENCES:
        value = raw.get(key, '')
        result[key] = value if parse_sequence(value) is not None else ''
    return fit_margins(result)


def target_ready(cfg: dict) -> bool:
    """ the target has what it needs (not whether the printer answers): GUI 'Print' greyed out without it """
    cfg = normalize_printer_cfg(cfg)
    target = cfg['target']
    if target == 'device':
        return bool(cfg['device'])
    if target == 'serial':
        return bool(cfg['serial_port'])
    if target == 'file':
        return bool(cfg['file'])
    return True                     # lpr: '' is the default printer (installed: checked when printing)
