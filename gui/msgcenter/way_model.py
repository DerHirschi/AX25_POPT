"""
PRIO 86 sketch 2.3a stage A (KOORDINATION, question 6, R50): the line 'way of this mail' in the BBS folders, from
what the list row and read() already know - no new facade call. Tk-free.

    forward queue : to partner · for @BBS · waiting since <time> | rerouted · state (waiting, in the send list,
                    the partner said later)
    held          : held: <reason> (rule n, passive PN, without CRC, old)
    all PN / BL   : for @BBS
Why that partner (auto path, rule, balance) needs DEV-BBS' route_why (stage B); the reroute dialog comes with it.
"""
from typing import Callable, List

WAY_FOLDERS = ('fwd_q', 'hold', 'bbs_pn', 'bbs_bl')
# pms_fwd_q flags of an open entry (db_main.FWD_Q_GUI_ACTIVE_FLAGS) -> text key; 'SW': the partner answered
# 'later' in this session (FWD_LATER, BBS-11), '$': loaded into the BBS' forward queue in memory
QUEUE_STATE = {'F': 'mc_w_waiting', 'S=': 'mc_w_waiting', '$': 'mc_w_loaded', 'SW': 'mc_w_later'}
SEP = '   ·   '


def _text(value) -> str:
    if isinstance(value, bytes):
        value = value.decode('utf-8', 'replace')
    return str(value or '').strip()


def _at_bbs(row: dict, mail: dict) -> str:
    """ '@MD5BBS.#BY' of the destination, '' for a mail without one """
    bbs = _text((mail or {}).get('to_bbs') or (mail or {}).get('to_bbs_call'))
    if not bbs:
        to = _text((row or {}).get('to'))
        bbs = to.split('@', 1)[1] if '@' in to else ''
    return f'@{bbs.upper()}' if bbs else ''


def way_parts(folder: str, row: dict, mail: dict, tr: Callable[[str], str],
              reason_text: Callable[[str, str], str] = None, time_text: str = '') -> List[str]:
    """ the parts of the way line (joined with SEP); [] outside the BBS folders.
        tr: the string table; reason_text(key, arg): the hold reason text of the BOX list (hold_view);
        time_text: the shown queue time of the row ('' = rerouted, the queue time is NULL then) """
    row, mail = row or {}, mail or {}
    if folder not in WAY_FOLDERS:
        return []
    parts = []
    if folder == 'fwd_q':
        partner = _text(row.get('partner')).upper()
        if partner:
            parts.append(tr('mc_w_to_partner').format(partner))
    at = _at_bbs(row, mail)
    if at:
        parts.append(tr('mc_w_for').format(at))
    if folder == 'fwd_q':
        parts.append(tr('mc_w_since').format(time_text) if time_text else tr('mc_rerouted'))
        state = QUEUE_STATE.get(_text(row.get('flag')).upper())
        if state:
            parts.append(tr(state))
    if folder == 'hold':
        key = _text(mail.get('reason') or row.get('reason')) or 'old'
        arg = _text(mail.get('reason_arg') or row.get('reason_arg'))
        reason = reason_text(key, arg) if reason_text else key
        parts.append(tr('mc_w_held').format(reason))
    return parts


def way_line(folder: str, row: dict, mail: dict, tr, reason_text=None, time_text: str = '') -> str:
    return SEP.join(way_parts(folder, row, mail, tr, reason_text, time_text))
