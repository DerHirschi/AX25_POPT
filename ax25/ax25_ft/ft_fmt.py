"""
Pure texts and formats of the file transfer front ends (DEV-FileTransfer, R58 S2): sizes, times, the progress
bar, reasons in the user's language, rows of history entries. Taken out of ax25_ft/ft_status.py unchanged, so
the FT windows (gui/ft) can import them without the core: no core state, no Tk, nothing done at import
(IMPORT_PURE, proof in tests/test_import_allowed_pure.py). ft_status imports them from here.
"""
import os
import time

BAR_WIDTH = 10


def fmt_secs(seconds) -> str:
    """ 'm:ss' or 'h:mm:ss'; '--:--' unknown """
    try:
        seconds = int(round(float(seconds)))
    except (TypeError, ValueError, OverflowError):
        return '--:--'
    if seconds < 0:
        return '--:--'
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


BAR_FULL, BAR_EMPTY = '▮', '▯'     # narrow marks: a full block glared white in dark themes (GUI KANN-4)


def progress_bar(pct, width: int = BAR_WIDTH) -> str:
    """ '▮▮▮▮▮▮▮▮▯▯  81 %' (text: no colour needed) """
    try:
        pct = max(0.0, min(100.0, float(pct)))
    except (TypeError, ValueError):
        pct = 0.0
    full = int(round(pct / 100 * width))
    return f"{BAR_FULL * full}{BAR_EMPTY * (width - full)} {pct:5.1f} %"


def fmt_size(nbytes, get=None) -> str:
    """ size for the FT windows (GUI>FILETRANSFER-2 SOLL-3): below 1 KiB bytes, below 1 MiB KiB, else MiB;
    get: string table getter (get(key) -> text) for the units, default English """
    get = get or (lambda key: _UNITS_EN[key])
    try:
        n = max(0, int(nbytes or 0))
    except (TypeError, ValueError, OverflowError):
        n = 0
    if n < 1024:
        return f"{n} {get('ft_unit_b')}"
    if n < 1024 * 1024:
        return f"{n / 1024:.2f} {get('ft_unit_kib')}"
    return f"{n / (1024 * 1024):.2f} {get('ft_unit_mib')}"


_UNITS_EN = {'ft_unit_b': 'B', 'ft_unit_kib': 'KiB', 'ft_unit_mib': 'MiB'}

# reasons the core writes (ft_rx_guard.REASON_*, YAPP/DIDADIT engines, DIDADIT check) -> string key
# (GUI>FILETRANSFER-2 SOLL-1). Compared in lower case; anything else came from the peer and stays as it is.
REASON_KEYS = {
    'not accepted': 'ft_rsn_denied',
    'file too large': 'ft_rsn_size',
    'file too large for didadit': 'ft_rsn_size',
    'not enough space': 'ft_rsn_space',
    'not enough space to unpack': 'ft_rsn_space',
    'cannot store file': 'ft_rsn_store',
    'no such upload': 'ft_rsn_upl_changed',         # share_upload.discard
    'upload changed': 'ft_rsn_upl_changed',
    'cannot store the file': 'ft_rsn_store',
    'no file': 'ft_rsn_store',
    'write': 'ft_rsn_store',
    'bad header': 'ft_rsn_header',
    'too many files': 'ft_rsn_batch',
    'not ready': 'ft_rsn_not_ready',
    'cancelled': 'ft_rsn_cancelled',
    'timeout': 'ft_rsn_timeout',
    'protocol error': 'ft_rsn_protocol',
    'unexpected block': 'ft_rsn_protocol',
    'bad req': 'ft_rsn_protocol',
    'req rounds': 'ft_rsn_protocol',
    'bad start': 'ft_rsn_protocol',
    'bad data': 'ft_rsn_protocol',
    'gaps': 'ft_rsn_protocol',
    'bad resume': 'ft_rsn_resume',
    'partmd5': 'ft_rsn_resume',
    'checksum error': 'ft_rsn_checksum',
    'md5 of the received file differs': 'ft_rsn_checksum',
    'incomplete file': 'ft_rsn_incomplete',
    'compression': 'ft_rsn_compress',
    'gzip data damaged': 'ft_rsn_compress',
    'unpacked size differs from size': 'ft_rsn_compress',
    'internal error': 'ft_rsn_internal',
    'link ended before start': 'ft_rsn_link_unstarted',     # ft_transport.REASON_LINK_UNSTARTED
}
REASON_PREFIX_KEYS = {
    'cannot read the partial file': 'ft_rsn_store',
}
_WHO_KEYS = {'local': 'ft_rsn_local', 'peer': 'ft_rsn_peer'}     # 'local: Timeout', 'peer: <text of the peer>'


def reason_text(reason, get) -> str:
    """ a reason of the history in the GUI language; get(key) -> text. The raw English text stays in the log """
    text = str(reason or '').strip()
    if not text:
        return ''
    low = text.lower()
    who, sep, rest = text.partition(':')
    if who.strip().lower() in _WHO_KEYS:
        head = get(_WHO_KEYS[who.strip().lower()])
        rest = rest.strip()
        return f"{head}: {reason_text(rest, get)}" if sep and rest else head
    if low in _WHO_KEYS:
        return get(_WHO_KEYS[low])
    key = REASON_KEYS.get(low)
    if key is None:
        key = next((k for prefix, k in REASON_PREFIX_KEYS.items() if low.startswith(prefix)), None)
    return get(key) if key else text


def file_name(path) -> str:
    return str(path or '').replace('\\', '/').split('/')[-1]


def history_rows(entries) -> list:
    rows = []
    for e in entries or ():
        try:
            when = time.strftime('%d.%m. %H:%M', time.localtime(float(e.get('time', 0) or 0)))
        except (OverflowError, OSError, ValueError):
            when = '--.--. --:--'
        rows.append(dict(entry=e, time=when, dir=str(e.get('dir', '')), call=str(e.get('call', '')),
                         direct=bool(e.get('direct')), name=str(e.get('name', '')),
                         proto=str(e.get('proto', '')), size=int(e.get('size', 0) or 0),
                         result='ft_st_' + str(e.get('result', 'ERROR')), reason=str(e.get('reason', '')),
                         path=str(e.get('path', '') or '')))
    return rows


def can_show(row) -> bool:
    """ history: 'show file' only for a stored file that still exists """
    path = row.get('path') if row else ''
    return bool(path) and os.path.isfile(path)


def can_allow(row) -> bool:
    """ history: 'allow this call' for a refused RX from a checked call """
    return bool(row) and row['dir'] == 'RX' and row['result'] == 'ft_st_REFUSED' and row['direct']
