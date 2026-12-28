"""
Machine readable block at the end of the monthly status report (PRIO 54, C2). Spec:
doc/specs/popt_status_block.txt (format POPT-STATUS/1). Built from the same positive list as the text part
(core/notify/status_report.collect); read with parse_block(), a pure function with hard limits for the
evaluator of stage 2 (PRIO 63). Nothing in a block is ever executed or used as a path, pattern or format.

    -----BEGIN POPT-STATUS-----
    fmt=POPT-STATUS/1
    call=MD1ABC
    ...
    lines=17
    crc=3A5F09C2
    -----END POPT-STATUS-----

Tk-free, standard library only.
"""
import re
import time
import zlib

BEGIN = '-----BEGIN POPT-STATUS-----'
END = '-----END POPT-STATUS-----'
FMT = 'POPT-STATUS/1'
LINE_MAX = 64
KEY_RE = re.compile(r'^[a-z0-9._]{1,24}\Z')
VALUE_RE = re.compile(r'^[A-Za-z0-9.#/,:+\-]*\Z')
MAIL_MAX = 16 * 1024            # parse_block: longer mails are not looked at
BLOCK_MAX = 4 * 1024
BLOCK_LINES_MAX = 120
# rows per numbered key (the text part may show more)
MAX_PORTS, MAX_NB, MAX_RT, MAX_FWD = 16, 16, 20, 16
MAX_FR = 16                     # PRIO 129 b: forward routes (fr.<i>)


def _val(value) -> str:
    """ printable value without '=' and spaces; anything else dropped """
    if value is None:
        return ''
    if isinstance(value, float):
        value = f'{value:.1f}' if not value.is_integer() else str(int(value))
    return ''.join(ch for ch in str(value) if VALUE_RE.match(ch))[:LINE_MAX - 26]


def _fields(*values) -> str:
    return ','.join(_val(v).replace(',', '') for v in values)


def normalize(lines) -> list:
    """ strip, drop empty lines: CR/CRLF, trailing blanks and blank lines change nothing """
    return [ln.strip() for ln in lines if ln.strip()]


def checksum(lines) -> str:
    return f'{zlib.crc32(chr(10).join(normalize(lines)).encode("ascii", "replace")) & 0xFFFFFFFF:08X}'


def _period(period) -> str:
    if len(period) == 3:                # PRIO 129 e: weekly, ISO week
        return f'{period[0]:04d}-W{period[1]:02d}'
    return f'{period[0]:04d}-{period[1]:02d}'


def _seal(out) -> list:
    lines = [f'{k}={v}'[:LINE_MAX] for k, v in out]
    lines.append(f'lines={len(lines)}')
    lines.append(f'crc={checksum(lines)}')
    return lines


def _fits(lines) -> bool:
    """ the reader limits of version 1 (parse_block): body <= BLOCK_MAX, <= BLOCK_LINES_MAX lines """
    return len(lines) <= BLOCK_LINES_MAX and len('\n' + '\n'.join(lines) + '\n') <= BLOCK_MAX


def build_block(data: dict, now: float = None) -> str:
    """ The block (with BEGIN/END lines) from collect() data. PRIO 129 b: never over the reader limits -
        fr rows go first, then nr.rt rows; '' if it still does not fit """
    now = time.time() if now is None else now
    st = data.get('station') or {}
    period = data['period']
    out = [('fmt', FMT), ('call', _val(st.get('call'))), ('bbs', _val(st.get('bbs'))),
           ('sw', 'PoPT/' + _val(st.get('version'))), ('period', _period(period)),
           ('gen', time.strftime('%Y-%m-%dT%H:%MZ', time.gmtime(now)))]
    up = data.get('uptime')
    if up is not None:
        out += [('up_pct', _val(float(up['pct']))), ('up_down_s', _val(int(up['down_s']))),
                ('up_complete', '1' if up.get('complete') else '0')]
    state = data.get('state')
    if state is not None:
        ports = state.get('ports')
        out.append(('state', _fields(f'{ports[0]}/{ports[1]}' if ports else '', int(bool(state.get('bbs'))),
                                     int(bool(state.get('netrom'))))))
    for row in (data.get('ports') or [])[:MAX_PORTS]:
        out.append((f"port.{int(row['port'])}", _fields(row.get('type'), row.get('baud'), row.get('frames'),
                                                         None if row.get('frames') is None      # no data: empty
                                                         else float(row.get('load') or 0.0))))
    for row in (data.get('ports') or [])[:MAX_PORTS]:
        if row.get('tx') is not None:           # own TX share; left out when unknown (never 0 for 'no data')
            out.append((f"tx.{int(row['port'])}", _val(float(row['tx']))))
    conn = data.get('conn')
    if conn is not None:
        out.append(('conn', _fields(conn[0], conn[1])))
    heard = data.get('heard')
    if heard is not None:                       # left out when unknown (never 0 for 'no data')
        out.append(('heard', _val(int(heard))))
    bbs = data.get('bbs')
    if bbs is not None:
        out.append(('bbs.sum', _fields(bbs.get('mails'), bbs.get('partners'), bbs.get('queued'))))
    for i, row in enumerate((data.get('forward') or [])[:MAX_FWD], start=1):
        out.append((f'bbs.fwd.{i}', _fields(*row)))
    nr = data.get('netrom')
    if nr is not None:
        out.append(('nr.nodes', _val(nr.get('nodes'))))
        for i, (call, qual) in enumerate((nr.get('neighbours') or [])[:MAX_NB], start=1):
            out.append((f'nr.nb.{i}', _fields(call, qual)))
    for i, (dest, alias, via, qual) in enumerate((data.get('routes') or [])[:MAX_RT], start=1):
        out.append((f'nr.rt.{i}', _fields(dest, alias, via, qual)))
    for i, row in enumerate((data.get('fwd_routes') or [])[:MAX_FR], start=1):
        out.append((f'fr.{i}', _fields(*row[:5])))
    lines = _seal(out)
    for prefix in ('fr.', 'nr.rt.'):            # drop the last row of the kind until the block fits
        while not _fits(lines):
            idx = [n for n, (k, _v) in enumerate(out) if k.startswith(prefix)]
            if not idx:
                break
            del out[idx[-1]]
            lines = _seal(out)
    if not _fits(lines):
        return ''
    return '\n'.join([BEGIN] + lines + [END])


def parse_block(text: str):
    """ ('ok', {key: value}) | ('none', None) | ('damaged', reason) | ('unsupported', fmt).
        Hard limits: mail <= MAIL_MAX, block <= BLOCK_MAX and BLOCK_LINES_MAX lines, exactly one block. """
    if not isinstance(text, str) or len(text) > MAIL_MAX:
        return 'none', None
    if BEGIN not in text:
        return 'none', None
    if text.count(BEGIN) != 1 or text.count(END) != 1:
        return 'damaged', 'not exactly one block'
    body = text.split(BEGIN, 1)[1]
    if END not in body:
        return 'damaged', 'no end'
    body = body.split(END, 1)[0]
    if len(body) > BLOCK_MAX:
        return 'damaged', 'too long'
    lines = normalize(body.replace('\r', '\n').split('\n'))
    if len(lines) > BLOCK_LINES_MAX or len(lines) < 3:
        return 'damaged', 'line count'
    values = {}
    for ln in lines:
        key, sep, val = ln.partition('=')
        if not sep or not KEY_RE.match(key) or len(ln) > LINE_MAX or not VALUE_RE.match(val) or key in values:
            return 'damaged', 'bad line'
        values[key] = val
    if not lines[0].startswith('fmt='):
        return 'damaged', 'no fmt'
    fmt = values['fmt']
    if not fmt.startswith('POPT-STATUS/'):
        return 'damaged', 'no fmt'
    if fmt.split('/', 1)[1].split('.')[0] != '1':
        return 'unsupported', fmt
    if not (lines[-1].startswith('crc=') and lines[-2].startswith('lines=')):
        return 'damaged', 'no crc'
    if values['lines'] != str(len(lines) - 2):
        return 'damaged', 'lines'
    if values['crc'] != checksum(lines[:-1]):
        return 'damaged', 'crc'
    return 'ok', values
