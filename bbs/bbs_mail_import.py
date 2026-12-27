import hashlib
import logging
import os
import re
import time
from collections import OrderedDict, namedtuple

from bbs import bbs_submit as submit
from bbs.bbs_charset import cut_bytes, subject_from_bytes, subject_to_bytes
from bbs.bbs_constant import GET_MSG_STRUC
from bbs.bbs_private_files import open_new, private_dir, private_file
from fnc.str_fnc import find_eol
from cfg.constant import CFG_bbs_import_path, CFG_bbs_import_file
from cfg.log_helpers import log_throttled
from cfg.logger_config import BBS_LOG

LOG_TAG = "Mail import> "


Taken = namedtuple('Taken', 'mails bad_file error failed_file failed whole skipped', defaults=(False, 0))
Taken.__doc__ = """ take_mail_import: mails stored (each with its 'mid'); bad_file: the whole file kept for a
    format error (error: its reason), nothing stored; failed_file: the mails the store refused (failed: how many),
    the stored ones are not in it - the sysop can put it back as it is; whole: failed_file could not be written,
    the whole file is kept under its name (the stored mails are in it too); skipped: mails left out because they
    were stored already from such a whole file (R66 B12) """
NOTHING = Taken([], '', '', '', 0)

# R66 B12 (spec 4.3): mails stored from a file that was then kept whole (the '.failed' could not be written) -
# sha256 of their raw lines. Put back, they are left out instead of stored twice (a mail with a BID is refused
# by its BID anyway). Kept in memory only: after a restart the PN of that import is the warning.
_STORED_OF_WHOLE = OrderedDict()
STORED_OF_WHOLE_MAX = 5000


def _raw_key(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _note_stored_of_whole(raws):
    for raw in raws:
        _STORED_OF_WHOLE[_raw_key(raw)] = True
        _STORED_OF_WHOLE.move_to_end(_raw_key(raw))
    while len(_STORED_OF_WHOLE) > STORED_OF_WHOLE_MAX:
        _STORED_OF_WHOLE.popitem(last=False)


# '.work' files that could be neither removed nor renamed (read-only dir): path -> (size, mtime). Without this
# mark the same file would be imported (or reported) again every round (Cleanup NIT on dd816743).
_STUCK = {}


def _stat_key(path):
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_size, st.st_mtime_ns


def _mark_stuck(work_file, why):
    _STUCK[work_file] = _stat_key(work_file)
    BBS_LOG.error(LOG_TAG + f"{why}; {work_file} is skipped until it changes, please move it away by hand")


def import_state(last=None) -> dict:
    """ R66 (gap audit): {folder, file, last} for the settings tab - folder absolute on this computer (fixed, from
        cfg.constant: never from a request), last a copy of the last import that did something ({} none yet):
        time (epoch), stored, failed, skipped, bad (format error, file kept), not_queued """
    keys = ('time', 'stored', 'failed', 'skipped', 'bad', 'not_queued')
    last = last if isinstance(last, dict) else {}
    return dict(folder=os.path.abspath(CFG_bbs_import_path), file=CFG_bbs_import_file,
                last={k: last[k] for k in keys if k in last})


def take_mail_import(store, import_file: str = '') -> Taken:
    """ L28 (Lücken-Audit R42 T2): the file is renamed to '.work' first (atomic: a writer starts a new file), then
        parsed. A format error keeps it whole as '.bad-<time>' and stores nothing. Else store(mail) -> mid (0: not
        stored) is called for each mail; the file is only removed when every mail was stored (BBS hunt R65: it
        was removed before, a refused store lost the mail). The mails the store refused are kept as
        '.failed-<time>', in the import format. See doc/protokolle/bbs_mail_import.md """
    import_file = import_file or CFG_bbs_import_path + CFG_bbs_import_file
    work_file = import_file + '.work'
    private_dir(os.path.dirname(import_file) or '.')    # R67 hunt: 0o700, the kept files may hold private mail
    if work_file in _STUCK:
        if _STUCK[work_file] is not None and _STUCK[work_file] == _stat_key(work_file):
            log_throttled(BBS_LOG, logging.WARNING, ('mail_import', 'stuck'),
                          LOG_TAG + f"{work_file} already handled but not removable, import paused")
            return NOTHING
        del _STUCK[work_file]                   # changed or gone: handle it again
    try:
        if not os.path.exists(work_file):       # a '.work' left by a crash is taken first
            if not os.path.getsize(import_file):
                return NOTHING
            os.replace(import_file, work_file)
        with open(work_file, 'rb') as inp:
            import_data = inp.read()
    except FileNotFoundError:
        return NOTHING
    except OSError as e:
        log_throttled(BBS_LOG, logging.ERROR, ('mail_import', type(e).__name__),
                      LOG_TAG + f"import file not readable: {e!r}")
        return NOTHING
    mails, error = _parse(import_data)
    if error:
        return _keep_bad(import_file, work_file, error)
    stored, failed, stored_raw, skipped = [], [], [], 0
    for mail in mails:
        raw = mail.pop('_raw')
        if _raw_key(raw) in _STORED_OF_WHOLE:
            skipped += 1
            BBS_LOG.warning(LOG_TAG + f"mail to {mail.get('receiver', '')} left out: stored already "
                                      f"from the file kept whole")
            continue
        try:
            mid = store(mail)
        except Exception as e:      # noqa: BLE001  the next mails and the file must not be lost for it
            BBS_LOG.error(LOG_TAG + f"mail to {mail.get('receiver', '')} not stored: {e!r}")
            mid = 0
        if mid:
            mail['mid'] = mid
            stored.append(mail)
            stored_raw.append(raw)
        else:
            failed.append(raw)
    if failed:
        kept, whole = _keep_failed(import_file, work_file, failed, len(stored))
        if whole:
            _note_stored_of_whole(stored_raw)
        return Taken(stored, '', '', kept, len(failed), whole, skipped)
    _remove(work_file, import_file)
    return Taken(stored, '', '', '', 0, False, skipped)


def _remove(work_file, import_file):
    try:
        os.remove(work_file)
    except OSError as e:
        try:
            os.replace(work_file, import_file + time.strftime('.done-%Y%m%d-%H%M%S'))
        except OSError:
            _mark_stuck(work_file, f"can't remove {work_file}: {e!r}, the mails are imported anyway")


def _keep_bad(import_file, work_file, error) -> Taken:
    bad_file = import_file + time.strftime('.bad-%Y%m%d-%H%M%S')
    try:
        os.replace(work_file, bad_file)
    except OSError as e:
        _mark_stuck(work_file, f"format error, can't rename the bad import file {work_file}: {e!r}")
        return Taken([], work_file, error, '', 0)
    private_file(bad_file)
    BBS_LOG.error(LOG_TAG + f"format error ({error}), nothing imported, kept: {bad_file}")
    return Taken([], bad_file, error, '', 0)


def _keep_failed(import_file, work_file, failed: list, n_stored: int) -> tuple:
    """ the refused mails into '.failed-<time>' (the stored ones not: put back, nothing comes twice); can it not
        be written, the whole file is kept under that name (the stored mails would come twice: the PN says so).
        -> (file kept, whole) """
    failed_file = import_file + time.strftime('.failed-%Y%m%d-%H%M%S')
    try:
        with open_new(failed_file) as out:          # 0o600: PN texts (R67 hunt)
            out.write(b''.join(failed))
    except OSError as e:
        BBS_LOG.error(LOG_TAG + f"can't write {failed_file}: {e!r}, the whole file is kept")
        try:
            os.replace(work_file, failed_file)
        except OSError as e2:
            _mark_stuck(work_file, f"{len(failed)} mail(s) not stored, can't keep them: {e2!r}")
            return work_file, True
        private_file(failed_file)
        return failed_file, True
    BBS_LOG.error(LOG_TAG + f"{len(failed)} mail(s) not stored ({n_stored} stored), kept: {failed_file}")
    _remove(work_file, import_file)
    return failed_file, False


def _bad_call(call: str) -> bool:
    return not submit.is_call(call)


def _bad_bbs(addr: str) -> bool:
    return bool(addr) and (not submit.ADDRESS_RE.fullmatch(addr) or not submit.is_call(addr.split('.')[0]))


def _head(line: str):
    """ 'SP|SB to [@ bbs] < from[@bbs] [$BID]' (any case, spaces around the parts) -> (msg, '') | (None, reason) """
    typ = 'B' if line[:2].upper() == 'SB' else 'P'
    rest = line[3:]
    if ' < ' not in rest:
        return None, "no ' < ' (sender)"
    to_add, from_add = rest.split(' < ', 1)
    to_call, _, to_bbs = to_add.partition('@')
    from_add, _, bid = from_add.partition('$')
    from_call, _, from_bbs = from_add.partition('@')
    to_call, to_bbs, from_call, from_bbs = (part.strip().upper() for part in (to_call, to_bbs, from_call, from_bbs))
    if typ == 'B' and not to_bbs:
        return None, "SB without ' @ ' (distribution)"
    for what, bad in (('recipient', _bad_call(to_call)), ('recipient BBS', _bad_bbs(to_bbs)),
                      ('sender', _bad_call(from_call)), ('sender BBS', _bad_bbs(from_bbs))):
        if bad:
            return None, f'invalid {what}'
    msg = GET_MSG_STRUC()
    msg.update(sender=from_call, sender_bbs=from_bbs, receiver=to_call, recipient_bbs=to_bbs, message_type=typ,
               bid=bid.strip(), x_info="*** PoPT-Box Mail Import ***")
    return msg, ''


def origin_bbs(text: bytes) -> str:
    """ R66 Fund 4 (A): the R: lines at the very start of the text (no blank line before them) -> the address of
        the lowest one (the box the mail came from), upper case; '' without such a line or with a bad address.
        The lines stay in the text (doc/protokolle/bbs_mail_import.md 5.) """
    from bbs.bbs_net_data import parse_r_line
    origin = ''
    for line in bytes(text or b'').replace(b'\r\n', b'\r').replace(b'\n', b'\r').split(b'\r'):
        hop = parse_r_line(line)
        if hop is None:
            break
        origin = hop[1]
    return origin if origin and not _bad_bbs(origin) else ''


# KOORDINATION>BBS-151 (1), doc/protokolle/bbs_forward.md 3.15: the R: block at the start of the text goes into
# the forward header. A block beyond a limit stays in the text as before.
R_LINES_MAX = 50
R_LINE_CHARS = 255
_LINE_RE = re.compile(rb'([^\r\n]*)(\r\n|\r|\n|$)')


def r_block(text: bytes):
    """ -> (moved, rest, found): found = the R: lines at the very start of `text` (one after the other, as
        origin_bbs reads them); moved = found within R_LINES_MAX / R_LINE_CHARS / ASCII, else []; rest = the text
        after them and after ONE blank line right after them, byte for byte (the whole text if nothing moves). """
    from bbs.bbs_net_data import parse_r_line
    text = bytes(text or b'')
    lines, pos = [], 0
    for m in _LINE_RE.finditer(text):
        if m.start() >= len(text) or parse_r_line(m.group(1)) is None:
            break
        lines.append(m.group(1))
        pos = m.end()
        if not m.group(2):
            break
    if not lines:
        return [], text, []
    ok = (len(lines) <= R_LINES_MAX
          and all(len(line) <= R_LINE_CHARS and line.isascii() for line in lines))
    if not ok:
        return [], text, lines
    blank = _LINE_RE.match(text, pos)
    if blank and blank.group(2) and not blank.group(1).strip():
        pos = blank.end()           # R67 hunt: a line of blanks only counts as the blank line
    return [_r_norm(line) for line in lines], text[pos:], lines


def _r_norm(line: bytes) -> bytes:
    """ R67 hunt: a moved R: line as a partner reads it in the header - 'R:' in column 1 (parse_r_line takes
        ' R:' and 'r:' too, the path list and FBB do not), blanks and tabs at the ends cut, tabs as blanks """
    line = bytes(line).replace(b'\t', b' ').strip()
    return b'R:' + line[2:] if line[:2] == b'r:' else line


def r_header(subject: str, lines: list, from_addr: str, to_addr: str) -> bytes:
    """ the header of an imported mail with an R: block, in the form of a received mail's header (3.15 step 3).
        R72 hunt: the title line as the forward cuts it off again (bbs_main: subject_to_bytes(subject) + eol) and
        as bbs_fnc.build_msg_header writes it - it was UTF-8: a subject with an umlaut stayed in the sent text,
        above the R: lines, so the partner read no path """
    crlf = b'\r\n'
    return (subject_to_bytes(subject) + crlf + b''.join(line + crlf for line in lines) + crlf
            + f'From: {from_addr}'.encode('ASCII', 'ignore') + crlf
            + f'To: {to_addr}'.encode('ASCII', 'ignore') + crlf)


def header_r_lines(header) -> list:
    """ the R: lines of a stored header (bytes) as text, top first: the path of an imported mail with a moved R:
        block (3.15, path check), for build_msg_header, which takes the path from 'path' only """
    from bbs.bbs_net_data import parse_r_line
    out = []
    for line in bytes(header or b'').replace(b'\r\n', b'\r').replace(b'\n', b'\r').split(b'\r'):
        if parse_r_line(line) is not None:
            out.append(line.decode('ASCII', 'ignore'))
    return out


# R72 (KOORDINATION F5): a subject line longer than this is cut (bytes, a UTF-8 char kept whole), with a log line.
# Without a subject line in the file a long text line became the subject. As the core facade (bbs_ui_port_msg).
SUBJECT_MAX = 200


def subject_text(raw: bytes) -> str:
    """ R72 (KOORDINATION F4, spec 2.): the subject line as stored - UTF-8 when it is valid UTF-8, else lossless as a
        received subject (bbs_charset.subject_from_bytes, B0.11): old box files are latin-1 or CP437 and lost
        their umlauts here ('Grüße' -> 'Gre'). display_text shows it, the forward sends the bytes back """
    try:
        return bytes(raw).decode('UTF-8')
    except UnicodeDecodeError:
        return subject_from_bytes(raw)


BOM = b'\xef\xbb\xbf'
DOS_EOF = b'\x1a'


def _file_ends(import_data: bytes) -> bytes:
    """ R73 (KOORDINATION F8/F9, spec 2.): what Windows and DOS put around a text file - a UTF-8 BOM at the very
        start (Notepad) and a ^Z after the last line (DOS end of file, old FBB / BayCom exports, DOS editors),
        with blanks and line ends around it - is not part of the mails. A ^Z anywhere else stays as before (in a
        mail's text: text; outside a mail: the error of the line). One INFO line when something was dropped. """
    data = bytes(import_data)
    dropped = []
    if data.startswith(BOM):
        data = data[len(BOM):]
        dropped.append('BOM')
    tail = data.rstrip(b' \t\r\n' + DOS_EOF)
    if DOS_EOF in data[len(tail):]:
        data = tail
        dropped.append('^Z at the end')
    if dropped:
        BBS_LOG.info(LOG_TAG + f"{' and '.join(dropped)} of the file dropped")
    return data


def _parse(import_data: bytes):
    """ -> (mails, error ''): every mail 'SP/SB' line, subject line, text, '/EX' line (doc/protokolle/
        bbs_mail_import.md). Each mail keeps its lines in '_raw'. Any error (a line outside a mail other than
        blank, a bad SP/SB line, an empty text, a mail without '/EX'): ([], 'line N: reason') """
    import_data = _file_ends(import_data)
    if not import_data.strip():
        return [], 'no mail in the file'
    eol = find_eol(import_data)
    data_lines = import_data.split(eol)
    if len(data_lines) < 4:
        return [], f'{len(data_lines)} line(s), a mail needs 4'
    imported_msgs = []
    msg = {}
    head_no = 0
    has_subject = False
    for no, line in enumerate(data_lines, 1):
        dec_line = line.decode('UTF-8', 'ignore')
        if not msg:
            if not dec_line.strip():
                continue
            if dec_line[:3].upper() not in ('SP ', 'SB '):
                return [], f'line {no}: text outside a mail (a mail starts with SP or SB)'
            msg, why = _head(dec_line.strip())
            if not msg:
                return [], f'line {no}: {why}'
            msg['_raw'] = line + eol
            head_no, has_subject = no, False
            continue
        msg['_raw'] += line + eol
        if not has_subject:
            if len(line) > SUBJECT_MAX:
                BBS_LOG.info(LOG_TAG + f'line {no}: subject of {len(line)} bytes cut to {SUBJECT_MAX}')
                line_subject = cut_bytes(line, SUBJECT_MAX)
            else:
                line_subject = line
            msg['subject'], has_subject = subject_text(line_subject) or ' ', True
        elif line.strip().upper() == b'/EX':
            if not msg.get('msg'):
                return [], f'line {head_no}: mail without text'
            msg['message_size'] = len(msg['msg'])
            imported_msgs.append(msg)
            msg = {}
        else:
            msg['msg'] += line + eol
    if msg:
        return [], f"line {head_no}: mail without '/EX'"
    return imported_msgs, ''
