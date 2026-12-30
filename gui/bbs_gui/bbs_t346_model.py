"""
KOORDINATION>GUI-281 (R80): the GUI share of BBS T3/T4/T6 - Tk-free texts and rows (doc/protokolle/bbs_forward.md
3.8.1 / 3.8.2, bbs_netx.md 3.11). Data only over the facade of DEV-BBS:

- T3 (one automatic reroute after a refusal): bbs.fwd_queue_page notes ({'refused_by': X} on the refused row,
  {'rerouted_from': X} on the new row) and route_why.auto_reroute {from, to, time} | None. A new partner that refuses
  too gets no second reroute: its row is an 'R' row with only rerouted_from - shown as "rerouted after X refused,
  refused here too - no second reroute (undeliverable)".
- T4 (WP ask runs): bbs.wp_ask_state {partner: counters}, the commands bbs.wp_ask_start/cancel/restart.
- T6 ("no route" answers of foreign boxes): bbs.noroute_hints [{bid, answers, box, time, pattern, why}] - no
  subject over the facade; the subject of the answered mail comes from the queue table the window holds, if there.
"""
import re
import time
from typing import Callable, Dict, Iterable, List, Optional
import fnc.date_fmt as date_fmt  # PRIO 184 (rest d): the date format of the GUI

MARK = '↻'                      # the flag column of a row with a reroute note
CALLS_MAX = 100                 # bbs.wp_ask_start takes at most 100 calls / patterns
CALL_RE = re.compile(r'[A-Z0-9]{1,3}\*|[A-Z0-9/-]{3,12}')     # a call or a prefix of 1-3 characters and '*'
WHY_KEYS = ('no_candidate', 'several_candidates', 'from_not_origin', 'day_limit', 'subject')


def _call(value) -> str:
    return str(value or '').strip().upper()


# ---------------------------------------------------------------------------------------------------------- T3
def note_mark(note) -> str:
    """ the mark after the flag of a queue row: MARK when the core named a reroute for it """
    note = note if isinstance(note, dict) else {}
    return MARK if note.get('refused_by') or note.get('rerouted_from') else ''


def note_text(note, flag: str, bid: str, rows: Iterable, tr: Callable[[str], str]) -> str:
    """ the line under the buttons for the chosen row. rows: [(bid, partner, note)] of the table shown, to name the
        new partner of a refused row (none there: no other way) """
    note = note if isinstance(note, dict) else {}
    flag = _call(flag)
    refused, came = _call(note.get('refused_by')), _call(note.get('rerouted_from'))
    if came:
        key = 'bbs_fq_rr_from_refused' if flag == 'R' else 'bbs_fq_rr_from'
        return tr(key).format(came)
    if refused:
        new = [_call(p) for b, p, n in rows if b == bid and isinstance(n, dict) and _call(n.get('rerouted_from'))]
        if new:
            return tr('bbs_fq_rr_refused_over').format(refused, new[0])
        return tr('bbs_fq_rr_refused_none').format(refused)
    return ''


def reroute_part(auto: Optional[dict], tr: Callable[[str], str]) -> str:
    """ the part of the message center's way line from route_why.auto_reroute; '' without a reroute """
    if not isinstance(auto, dict) or not _call(auto.get('from')):
        return ''
    if _call(auto.get('to')):
        return tr('mc_w_rr_over').format(_call(auto['from']), _call(auto['to']))
    return tr('mc_w_rr_none').format(_call(auto['from']))


# ---------------------------------------------------------------------------------------------------------- T6
def _time_text(value) -> str:
    try:
        return date_fmt.strftime('%d.%m. %H:%M', time.localtime(float(value)))
    except (TypeError, ValueError, OverflowError, OSError):
        return ''


def hint_rows(hints, subjects: Dict[str, str], tr: Callable[[str], str]) -> List[tuple]:
    """ [(time, box, text, why)] newest first: "possible answer to <subject or BID> from <box>" """
    out = []
    for hint in reversed(list(hints or [])):
        if not isinstance(hint, dict):
            continue
        answers = str(hint.get('answers') or '').strip()
        box = _call(hint.get('box')) or '?'
        what = subjects.get(answers) or answers or '?'
        why = str(hint.get('why') or '')
        why_text = tr(f'bbs_nr_why_{why}') if why in WHY_KEYS else why
        out.append((_time_text(hint.get('time')), box, tr('bbs_nr_answer').format(what, box), why_text))
    return out


def subjects_of(rows, bid_col: int, subject_col: int) -> Dict[str, str]:
    """ {bid: subject} of the queue table the window holds (our PNs) """
    out = {}
    for row in rows or ():
        try:
            bid, sub = str(row[bid_col]).strip(), str(row[subject_col]).strip()
        except (IndexError, TypeError):
            continue
        if bid and sub:
            out.setdefault(bid, sub)
    return out


# ---------------------------------------------------------------------------------------------------------- T4
def parse_calls(text: str) -> tuple:
    """ (calls, bad) from the entry: calls or prefixes ('EA*'), blank or comma between; [] = all """
    calls, bad = [], []
    for part in re.split(r'[\s,;]+', str(text or '').upper()):
        if not part:
            continue
        if CALL_RE.fullmatch(part) and part not in calls:
            calls.append(part)
        elif part not in calls:
            bad.append(part)
    return calls[:CALLS_MAX], bad + calls[CALLS_MAX:]


def state_line(state, tr: Callable[[str], str]) -> str:
    """ one partner's counters of bbs.wp_ask_state; no run: the 'no run' text """
    if not isinstance(state, dict) or not state:
        return tr('bbs_wpa_none')
    kind = str(state.get('kind') or '')
    kind = tr(f'bbs_wpa_kind_{kind}') if kind in ('all', 'calls') else kind
    line = tr('bbs_wpa_state').format(kind=kind, requests=int(state.get('requests') or 0),
                                      done=int(state.get('done') or 0), no_answer=int(state.get('no_answer') or 0),
                                      cut=int(state.get('cut') or 0), todo=int(state.get('todo') or 0))
    if state.get('open'):
        line += ' · ' + tr('bbs_wpa_open')
    if state.get('ended'):
        line += ' · ' + tr('bbs_wpa_ended').format(_time_text(state['ended']))
    elif state.get('next'):
        line += ' · ' + tr('bbs_wpa_next').format(_time_text(state['next']))
    return line
