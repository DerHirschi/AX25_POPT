import logging
import os
import time

from bbs.bbs_constant import GET_MSG_STRUC
from fnc.str_fnc import find_eol
from cfg.constant import CFG_bbs_import_path, CFG_bbs_import_file
from cfg.log_helpers import log_throttled
from cfg.logger_config import BBS_LOG

LOG_TAG = "Mail import> "


def get_mail_import():
    """ the mails of the import file (list); see take_mail_import """
    return take_mail_import()[0]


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


def take_mail_import(import_file: str = ''):
    """ L28 (Lücken-Audit R42 T2): the import file was emptied before it was parsed; a file with a format error
        was lost. Now it is renamed to '.work' first (atomic: a writer starts a new file), parsed, and only
        removed when every mail in it was complete. Else it is kept as '.bad-<time>' and nothing of it imported.
        Returns (mails, bad_file or '') """
    import_file = import_file or CFG_bbs_import_path + CFG_bbs_import_file
    work_file = import_file + '.work'
    if work_file in _STUCK:
        if _STUCK[work_file] is not None and _STUCK[work_file] == _stat_key(work_file):
            log_throttled(BBS_LOG, logging.WARNING, ('mail_import', 'stuck'),
                          LOG_TAG + f"{work_file} already handled but not removable, import paused")
            return [], ''
        del _STUCK[work_file]                   # changed or gone: handle it again
    try:
        if not os.path.exists(work_file):       # a '.work' left by a crash is taken first
            if not os.path.getsize(import_file):
                return [], ''
            os.replace(import_file, work_file)
        with open(work_file, 'rb') as inp:
            import_data = inp.read()
    except FileNotFoundError:
        return [], ''
    except OSError as e:
        log_throttled(BBS_LOG, logging.ERROR, ('mail_import', type(e).__name__),
                      LOG_TAG + f"import file not readable: {e!r}")
        return [], ''
    mails, complete = _parse(import_data)
    if mails and complete:
        try:
            os.remove(work_file)
        except OSError as e:
            try:
                os.replace(work_file, import_file + time.strftime('.done-%Y%m%d-%H%M%S'))
            except OSError:
                _mark_stuck(work_file, f"can't remove {work_file}: {e!r}, the mails are imported anyway")
        return mails, ''
    bad_file = import_file + time.strftime('.bad-%Y%m%d-%H%M%S')
    try:
        os.replace(work_file, bad_file)
    except OSError as e:
        _mark_stuck(work_file, f"format error, can't rename the bad import file {work_file}: {e!r}")
        return [], work_file
    BBS_LOG.error(LOG_TAG + f"format error ({len(mails)} complete mail(s)), nothing imported, kept: {bad_file}")
    return [], bad_file


def _parse(import_data: bytes):
    """ (mails, complete): complete is False when a mail has no /EX or the file has too few lines """
    if not import_data.strip():
        return [], False
    eol = find_eol(import_data)
    data_lines = import_data.split(eol)
    if len(data_lines) < 4:
        BBS_LOG.error(LOG_TAG + f"len(lines) < 4:  {len(data_lines)}")
        return [], False

    imported_msgs = []
    msg   = {}
    for line in data_lines:
        dec_line = line.decode('UTF-8', 'ignore')
        if not msg:
            if dec_line.startswith('SP ') or dec_line.startswith('SB '):
                # SB ALL @ EU < LA6CU $12345ABCD
                if not ' < ' in dec_line:
                    continue
                if dec_line.startswith('SB '):
                    msg_typ = 'B'
                    if not ' @ ' in dec_line:
                        continue
                else:
                    msg_typ = 'P'
                tmp_line         = dec_line[3:]
                to_add, from_add = tmp_line.split(' < ')
                to_address_list  = to_add.split(' @ ')
                if len(to_address_list) == 2:
                    to_call, to_bbs = to_address_list
                else:
                    to_call, to_bbs = to_address_list[0], ''

                if ' $' in from_add:
                    from_call, bid = from_add.split(' $')
                else:
                    from_call, bid = from_add, ''

                if '@' in from_call:
                    from_call, from_bbs = from_call.split('@')
                    from_call = from_call.replace(' ', '')
                    from_bbs  = from_bbs.replace(' ', '')
                else:
                    from_call, from_bbs = from_call, ''

                if any((
                    not to_call,
                    not from_call
                )):
                    continue

                msg = GET_MSG_STRUC()

                msg['sender']       = str(from_call).upper()
                msg['sender_bbs']   = str(from_bbs).upper()
                msg['receiver']     = str(to_call).upper()
                msg['recipient_bbs']= str(to_bbs).upper()
                msg['message_type'] = str(msg_typ)
                msg['bid']          = str(bid)
                msg['x_info']       = "*** PoPT-Box Mail Import ***"
            else:
                continue
        elif not msg.get('subject', ''):
            if not dec_line:
                dec_line = ' '
            msg['subject'] = dec_line

        else:
            if not msg.get('msg', b''):
                if line in (b'/EX', b'/ex'):
                    msg = {}
                    continue
                msg['msg'] = line + eol
            else:
                if line in (b'/EX', b'/ex'):
                    # End
                    msg['message_size'] = len(msg['msg'])
                    imported_msgs.append(dict(msg))
                    msg = {}
                    continue
                msg['msg'] += line + eol

    return imported_msgs, not msg
