"""
UDB GET, the file transfer side (PRIO 91 S3f, doc/protokolle/userdb_sync.md 3.3, case b). The data side is
UserDB/sync/udb_file.py (DEV-UserDB); the CLI command is cli/cli_commands/cli_cmd_userDB.py (UDB GET / UDB PRIVAT).

    send_file(conn, data, name, proto)   BBS: the UDS1 FILE (bytes in memory, never on disk) as a TX of this
                                         connection - DIDADIT or AutoBIN; on_end runs when the transfer ends
    is_uds_name(name)                    a received file that may be a user DB file (<BBS>_udb_<YYMMDD>.uds)
    review_received(ft)                  receiving PoPT, from FileTransport.ft_end: a complete .uds file is read
                                         (at most FILE_READ_MAX bytes) and checked (udb_file.read_file against
                                         the call of the connection), then it goes into a preview
                                         (get_hub(core).file_review). Never applied by itself.

The body of a UDS1 FILE is compressed already (2.4, z=1); DIDADIT packs again only if that saves bytes.
Errors never reach the port thread: they are logged (cleaned) and the file stays where it was received.
"""
import os
import threading

from cfg.log_helpers import safe_text
from cfg.logger_config import logger

UDS_SUFFIX = '.uds'
FILE_READ_MAX = 64 * 1024 + 1024    # udb_file: at most 64 KiB on the wire (uds1.FILE_MAX_WIRE), some slack
PROTO_AUTOBIN, PROTO_DIDADIT = 'AutoBin', 'DIDADIT'


class BytesOpener:
    """ FileTransport(opener=...) for bytes in memory: .size and .open() -> a binary file object """

    def __init__(self, data: bytes):
        self._data = bytes(data)
        self.size = len(self._data)

    def open(self):
        import io
        return io.BytesIO(self._data)


def is_uds_name(name) -> bool:
    return isinstance(name, str) and name.lower().endswith(UDS_SUFFIX)


def send_file(conn, data: bytes, name: str, proto: str, on_end=None):
    """ (FileTransport, '') or (None, reason): queue the TX of data under name on conn. on_end() runs once when the
        transfer ends (done, aborted or failed) - also when it cannot start """
    def fail(reason):
        if callable(on_end):
            on_end()
        return None, reason
    if proto not in (PROTO_AUTOBIN, PROTO_DIDADIT):
        return fail('protocol')
    if not data:
        return fail('empty')
    if not hasattr(conn, 'ft_queue'):
        return fail('no file transfer on this connection')
    if getattr(conn, 'ft_obj', None) is not None or conn.ft_queue:
        return fail('a transfer is running')
    from ax25.ax25_ft.ax25FileTransfer import FileTransport
    ft = FileTransport(filename=name, protocol=proto, connection=conn, tx_wait=0, direction='TX',
                       opener=BytesOpener(data), read_limit=FILE_READ_MAX)
    if ft.e:
        return fail('cannot send')
    ft.end_hook = on_end
    ft.ft_init()
    conn.ft_queue.append(ft)
    return ft, ''


def link_call(conn) -> str:
    """ the call the file came from: the trusted L2 call; through a node (outgoing, the text names the station)
        the station's call; never a telnet guest (its call is only claimed). A call taken from a typed alias or a
        'reconnected to' line (conn.call_unproven, Security SOLL 1) gives '': the preview then caps it as of
        unknown origin. The text call is only ever the destination of our own connect command: fwd_connect
        (ax25Connection) takes a 'connected to' line only when it matches the target we typed """
    from ax25.ax25_ft.ft_rx_guard import is_guest, peer_calls
    trusted, calls = peer_calls(conn)
    if trusted:
        return trusted
    if conn is None or is_guest(conn):
        return ''
    # ax25Connection.call_unproven is a property (bool): read, never called (SECURITY>KOORDINATION-340 MUSS 1)
    try:
        unproven = getattr(conn, 'call_unproven', False)
    except Exception:                   # noqa: unknown -> unproven (fail closed, B-0318)
        unproven = True
    unproven = unproven is not False
    if unproven:
        return ''
    text = str(getattr(conn, 'to_call_str', '') or '')
    return text if text and not getattr(conn, 'is_incoming_conn', False) else ''


def _read(path: str):
    """ (bytes, '') or (b'', reason): at most FILE_READ_MAX bytes of a regular file, no link followed """
    try:
        flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0)
        fd = os.open(path, flags)
    except OSError as ex:
        return b'', f'open: {ex.strerror or ex}'
    with os.fdopen(fd, 'rb') as f:
        import stat
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            return b'', 'not a file'
        data = f.read(FILE_READ_MAX + 1)
    if len(data) > FILE_READ_MAX:
        return b'', 'too large'
    return data, ''


def review(path: str, call: str):
    """ (review id, '') or (0, reason): the received file into the User-DB preview. Never raises """
    if not call:
        return 0, 'no trusted call'
    data, reason = _read(path)
    if reason:
        return 0, reason
    try:
        from UserDB.sync import udb_file, uds1
        from UserDB.sync.hub import get_hub
        try:
            msg = udb_file.read_file(data, call)
        except uds1.UDSError as ex:
            return 0, f'file: {ex}'
        return get_hub().file_review(msg, call), ''
    except Exception as ex:             # noqa: the data side must never cost the transfer; logged as the reason
        return 0, f'{type(ex).__name__}'


def review_received(ft, result: str):
    """ FileTransport.ft_end: a complete RX file named *.uds goes into a preview, in a worker thread (the hub of
        the running PoPT: get_hub() knows the user DB). None if it is no such file """
    path = getattr(getattr(ft, 'class_protocol', None), 'final_path', None) or ''
    if getattr(ft, 'dir', '') != 'RX' or result != 'DONE' or not path or not is_uds_name(os.path.basename(path)):
        return None
    call = link_call(getattr(ft, 'connection', None))

    def work():
        rid, reason = review(path, call)
        name = safe_text(os.path.basename(path), 80)
        if rid:
            logger.info(f"FT-UDB: {name!r} from {safe_text(call, 12)} is in the User-DB preview (review {rid})")
        else:
            logger.warning(f"FT-UDB: {name!r} from {safe_text(call, 12) or '?'} not offered: {safe_text(reason, 80)}")
    t = threading.Thread(target=work, name='FT-UDB-review', daemon=True)
    t.start()
    return t


# ------------------------------------------------------------------ BBS side: UDB GET
def parse_since(args) -> tuple:
    """ UDB GET [since YYMMDD] [WP]: (since_ts, wp, error) - since 0 = everything; error '' or 'syntax' """
    import calendar
    import time
    words = [str(a).strip().upper() for a in args if str(a).strip()]
    wp = 'WP' in words
    words = [w for w in words if w != 'WP']
    if words and words[0] == 'SINCE':
        words = words[1:]
        if not words:
            return 0, wp, 'syntax'
    if not words:
        return 0, wp, ''
    if len(words) > 1 or len(words[0]) != 6 or not words[0].isascii() or not words[0].isdigit():
        return 0, wp, 'syntax'
    try:
        day = time.strptime(words[0], '%y%m%d')
    except ValueError:
        return 0, wp, 'syntax'
    return calendar.timegm(day), wp, ''


def _spawn(fnc):
    """ the worker of UDB GET (tests replace it) """
    threading.Thread(target=fnc, name='FT-UDB-build', daemon=True).start()


BUILD_FAILED = 'UDB GET: the file could not be built, try again later'
NO_ENTRIES = 'UDB GET: no entries'


def fetch(conn, db, sender: str, call: str, args, didadit: bool, now: float, tell=None, deliver=None) -> str:
    """ UDB GET of call on conn (the CLI checked switch, right and proven call): the reply line. One fetch per call
        and UTC day, 2 at once (udb_file.GATE). The file is built in a worker, never in the port thread (Security
        SOLL 4); the worker hands the ready bytes to deliver(job) - a thread-safe queue the port thread empties and
        then calls start_send(job) (SECURITY>KOORDINATION-340 SOLL 1: the transfer is queued in the port thread).
        The gate stays taken until the transfer ends (on_end) or the build / start fails. tell(line): a queued line
        for the user when no file goes out (never a silent wait). Every fetch is logged """
    from UserDB.sync import udb_file
    since_ts, wp, error = parse_since(args)
    if error:
        return 'Syntax: UDB GET [SINCE YYMMDD]'
    if wp:
        return 'UDB GET WP: not available yet'
    if not callable(deliver):
        return 'User DB file not available'            # no way back into the port thread: nothing starts
    if getattr(conn, 'ft_obj', None) is not None or getattr(conn, 'ft_queue', None):
        return 'A transfer is running, try again later'
    refused = udb_file.GATE.begin(call, now)
    if refused == udb_file.E_DAY:
        return 'Already fetched today, try again tomorrow'
    if refused:
        return 'Busy, try again later'
    try:
        _spawn(lambda: _build(db, sender, call, since_ts, didadit, now, tell, deliver))
    except Exception as ex:             # noqa: no worker -> the gate is freed, the kind is logged
        udb_file.GATE.end(call)
        logger.warning(f"FT-UDB: no worker for {safe_text(call, 12)}: {type(ex).__name__}")
        return 'User DB file not available'
    return 'Building the user DB file, it is sent when it is ready'


def _tell(tell, line: str):
    if tell is None:
        return
    try:
        tell(line)
    except Exception as ex:             # noqa: no line for the user; the outcome is logged by the caller
        logger.warning(f"FT-UDB: line for the user not queued: {type(ex).__name__}")


def _build(db, sender, call, since_ts, didadit, now, tell, deliver):
    """ the worker: only builds the bytes and hands them over (deliver); it never touches the connection. Any end
        without a file frees the gate at once and queues a line for the user """
    from UserDB.sync import udb_file
    try:
        data, records, cut = udb_file.build_file(db, sender, now, since_ts)
    except Exception as ex:             # noqa: any error frees the gate; the kind is logged
        udb_file.GATE.end(call)
        logger.warning(f"FT-UDB: file for {safe_text(call, 12)} not built: {type(ex).__name__}")
        _tell(tell, BUILD_FAILED)
        return
    if not records:
        udb_file.GATE.end(call)
        logger.info(f"FT-UDB: {safe_text(call, 12)} fetches nothing (no entries)")
        _tell(tell, NO_ENTRIES)
        return
    job = dict(call=call, data=data, records=records, cut=cut, since_ts=since_ts,
               name=udb_file.file_name(sender, now), proto=PROTO_DIDADIT if didadit else PROTO_AUTOBIN)
    try:
        deliver(job)
    except Exception as ex:             # noqa: not handed over -> the gate is freed, the user told
        udb_file.GATE.end(call)
        logger.warning(f"FT-UDB: file for {safe_text(call, 12)} not handed over: {type(ex).__name__}")
        _tell(tell, BUILD_FAILED)


def start_send(conn, job: dict, tell=None) -> bool:
    """ the port thread (cli_cron): queue the built file on the connection; the gate is freed when it ends """
    from UserDB.sync import udb_file
    call = job['call']
    ft, reason = send_file(conn, job['data'], job['name'], job['proto'], on_end=lambda: udb_file.GATE.end(call))
    if ft is None:
        logger.warning(f"FT-UDB: {job['name']} for {safe_text(call, 12)} not sent: {reason}")
        _tell(tell, f'UDB GET: not sent: {reason}')
        return False
    since_ts = job.get('since_ts')
    logger.info(f"FT-UDB: {safe_text(call, 12)} fetches {job['name']} ({job['records']} records, "
                f"{len(job['data'])} bytes, {job['proto']}{', cut' if job['cut'] else ''}"
                f"{', since ' + time_text(since_ts) if since_ts else ''})")
    return True


def time_text(ts) -> str:
    import time
    return time.strftime('%y%m%d', time.gmtime(int(ts)))


PRIVAT_PER_HOUR = 4             # UDB PRIVAT changes of one call per hour (brake, KOORDINATION)
PRIVAT_CALLS_MAX = 500          # calls remembered for the brake; a new one pushes out the oldest (Security KANN 2)
_privat = {}                    # base call -> [times of UDB PRIVAT in the last hour]
_privat_lock = threading.Lock()


def _privat_brake(call: str, now: float) -> bool:
    """ True: this call may change UDB PRIVAT now (and it is counted) """
    with _privat_lock:
        for key in [k for k, ts in _privat.items() if not ts or now - ts[-1] >= 3600]:
            del _privat[key]
        hist = [t for t in _privat.get(call, ()) if now - t < 3600]
        if len(hist) >= PRIVAT_PER_HOUR:
            return False
        if call not in _privat and len(_privat) >= PRIVAT_CALLS_MAX:
            del _privat[min(_privat, key=lambda k: _privat[k][-1])]     # forged calls never lock out the others
        _privat.pop(call, None)
        _privat[call] = hist + [now]
        return True


def _audit(base: str, on: bool, result: str, checked: bool):
    """ UDB PRIVAT into the security audit (archive, Security KANN 1) and the log; no other data """
    logger.info(f"UI audit: UDB PRIVAT {safe_text(base, 12)} {'on' if on else 'off'} {result}"
                f"{'' if checked else ' (no password stored: not checked)'}")
    try:
        from core.security import get_security
        get_security().audit('userdb', 'udb_privat', call=base, on=bool(on), result=result, checked=bool(checked))
    except Exception as ex:             # noqa: no security core (tests, tools): the log line above stays
        logger.debug(f"FT-UDB: no audit: {type(ex).__name__}")


def set_private(db, call: str, on: bool, now: float = None, checked: bool = True) -> str:
    """ UDB PRIVAT [ON|OFF]: the reply line; braked (PRIVAT_PER_HOUR), every change audited; the entry is never
        made by this. ON takes the entry out of every file and is saved at once by udb_file.set_private (Security
        SOLL 2, PRIO 67).
        checked=False: OFF without a password stored for the call (the CLI asks a login where one is) - allowed,
        the audit says so, so the sysop sees an unwanted OFF (Security SOLL 3) """
    import time
    from UserDB.sync import udb_file
    base = str(call or '').strip().upper().split('-')[0]
    if not _privat_brake(base, time.time() if now is None else now):
        logger.warning(f"UI audit: UDB PRIVAT {safe_text(base, 12)} braked ({PRIVAT_PER_HOUR} per hour)")
        return 'Too many changes, try again later'
    result = udb_file.set_private(db, base, on)    # '' done, 'none' no entry, 'save' ON not written (43654d4fb)
    if result == 'none':
        return 'No entry for your call'
    if result != '':                    # 'save' and anything unknown: never reported as kept (fail closed)
        _audit(base, on, 'not saved', checked)
        logger.warning(f"FT-UDB: UDB PRIVAT {safe_text(base, 12)} not kept ({safe_text(result, 8)})")
        return 'Error: not saved, please try again later'
    _audit(base, on, 'ok', checked)
    if not checked:
        logger.warning(f"FT-UDB: UDB PRIVAT OFF of {safe_text(base, 12)} without a password check")
    return 'Your entry is never in a user DB file' if on else 'Your entry may be in a user DB file again'


def udb_get_enabled() -> bool:
    """ the UDB GET switch bbs_main.udb_get_enabled (decision E8: BBS settings), off ex works; any error: off """
    try:
        from cfg.popt_config import POPT_CFG
        return POPT_CFG.get_BBS_cfg().get('udb_get_enabled') is True
    except Exception:                   # noqa: no config readable -> the switch counts as off (fail closed)
        return False
