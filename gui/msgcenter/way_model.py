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

from gui.bbs_gui.bbs_t346_model import reroute_part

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


# ---- R50 stage B (KOORDINATION>GUI-158): why this partner, from DEV-BBS' route_why (bbs/bbs_route_why.py)
REROUTE_FLAGS = ('F', '$')          # = bbs_route_why.MOVABLE_FLAGS: only a waiting entry moves


def reason_label(reason: str, arg, tr: Callable[[str], str]) -> str:
    """ a trace reason of route_why -> 'rule: call (MD5XY)'; the texts are DEV-BBS' bbs_rw_* """
    reason = _text(reason)
    if not reason:
        return ''
    text = tr(f'bbs_rw_{reason}')
    arg = _text(arg)
    return f'{text} ({arg})' if arg else text


def why_parts(why: dict, tr: Callable[[str], str]) -> List[str]:
    """ the 'why' parts of the way line: an automatic reroute (refused by X, rerouted over Y / no other way), the
        reason of the partner, via / hops of the auto path, learned at (shown only once DEV-BBS gives it, None today),
        the hold rule the mail would match """
    why = why or {}
    # KOORDINATION>GUI-281 (R80, BBS T3 3.8.1): the one automatic reroute after a refusal (also without a partner now)
    rerouted = reroute_part(why.get('auto_reroute'), tr)
    if not why.get('partner'):
        return [rerouted] if rerouted else []
    parts = [rerouted] if rerouted else []
    reason = reason_label(why.get('rule') or why.get('reason'), why.get('arg'), tr)
    if reason:
        parts.append(reason)
    via = _text(why.get('via')).upper()
    if via:
        hops = why.get('hops')
        parts.append(tr('mc_w_via').format(via) + (f" ({tr('mc_w_hops').format(hops)})"
                                                   if isinstance(hops, int) and hops > 0 else ''))
    learned = why.get('learned_at')
    if learned:
        parts.append(tr('mc_w_learned').format(_text(learned)))
    rule = why.get('hold_rule')
    if isinstance(rule, int) and not isinstance(rule, bool) and rule >= 0:
        parts.append(tr('mc_w_hold_rule').format(rule + 1))
    return parts


def can_reroute(row: dict) -> bool:
    """ a queue row that may move: waiting (F or $) with its queue id """
    row = row or {}
    return row.get('fwd_id') not in (None, '') and _text(row.get('flag')).upper() in REROUTE_FLAGS


def reroute_choices(why: dict, current: str, tr: Callable[[str], str]) -> List[tuple]:
    """ [(partner, 'PARTNER – reason')] for the dialog: the partners the lookup picks now first, then the others
        in the order of the partner list; never the current one. The reason only informs: DEV-BBS checks again """
    why, current = why or {}, _text(current).upper()
    picks = [_text(p).upper() for p in why.get('picks') or []]
    cands = {}
    for cand in why.get('candidates') or []:
        call = _text(cand.get('partner')).upper()
        if call and call != current and call not in cands:
            cands[call] = reason_label(cand.get('reason'), cand.get('arg'), tr)
    order = [p for p in picks if p in cands] + [p for p in cands if p not in picks]
    return [(p, f'{p} – {cands[p]}' if cands[p] else p) for p in order]


def reroute_text(ok: bool, key: str, tr: Callable[[str], str]) -> str:
    """ the answer of BbsCenterWrite.reroute -> its text (keys bbs_reroute_* / bbs_rw_*) """
    key = _text(key)
    if not key.startswith('bbs_'):
        key = 'bbs_reroute_ok' if ok else 'bbs_reroute_failed'
    if not ok and key.startswith('bbs_rw_'):        # the partner does not take it: say that it did not move
        return tr('mc_rr_refused').format(tr(key))
    return tr(key)
