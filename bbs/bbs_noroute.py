"""
PRIO 154 T6 (bbs_forward.md 3.8.2, SECURITY>BBS-125): "no route" answers of foreign boxes, pattern 1 (OpenBCM).

A PN that a configured partner's forward session brought to a local user is kept by the session as before; the
session only queues it here (note), the BBS cron reads it (task) - never in the session. Pattern 1:

    subject 'UNKNOWN:' + the subject of our PN, the head line 'X-Info: This message was generated automatically',
    an empty text (or only blank lines) - both marks needed.

A pattern 1 mail is matched to exactly one PN we sent in the last 30 days (sender = the report's recipient, the
subject as above, target box = the reporting box or behind it). Then the one reroute of 3.8.1 (reason
bcm_unknown) - since A7 3.8.3 b the reaction of bbs_noroute_react (block, reroute only with noroute_reroute,
else Hold, one sysop PN a partner and day), and only when the report came over the partner our PN went to
(SECURITY>BBS-127 MUSS 1). Everything else - no or several candidates, the From box is not the box
of the lowest R: line (SOLL 2), the day limit is reached (SOLL 1) - is a row of the hint list only. A received PN
that is no pattern 1 but whose subject holds the subject or the BID of one of our PNs to its recipient is a hint
too. Never: a bulletin, a mail of the own box, the sysop notes of PoPT ('*** ... ***').

    pattern1(subject, header, text) -> our subject or None
    subject_matches(ours, theirs) -> bool
    Hints(data_dir, clock)   .add(...) / .rows()      bbs_noroute_hints.json, 0600, atomic, 500 rows, 30 days
    note(bbs, msg, partner) -> bool                    the session: queue a stored PN (bounded)
    task(bbs, now=None) -> int                         cron: the queued mails
"""
import json
import logging
import os
import re
import threading
import time
from datetime import datetime

from cfg.log_helpers import log_throttled
from cfg.logger_config import BBS_LOG

PREFIX = 'UNKNOWN:'
X_INFO_RE = re.compile(rb'^x-info:\s*this message was generated automatically\s*$', re.I | re.M)
SUBJECT_MIN = 20                # a cut subject: a prefix of at least 20 characters of ours (or all of ours)
CAND_DAYS = 30
OUT_PAGE = 100
OUT_PAGES_MAX = 5               # at most 500 sent mails of the user are looked at
DAY_PER_PARTNER = 10            # SECURITY>BBS-125 SOLL 1: bcm_unknown reroutes per reporting session partner a day
DAY_ALL = 30                    # ... and in all
HINTS_MAX = 500
HINT_DAYS = 30
QUEUE_MAX = 200
RUN_MAX = 20                    # queued mails per cron run
READ_MAX = 512 * 1024
FILE_NAME = 'bbs_noroute_hints.json'
TIME_FORMAT = '%Y-%m-%d %H:%M:%S'       # = cfg.constant.SQL_TIME_FORMAT (pms_out_msg.time)
LOG_TAG = 'BBS no route: '

PATTERN1 = 'bcm_unknown'
WHY_NO_CAND = 'no_candidate'
WHY_MANY = 'several_candidates'
WHY_FROM = 'from_not_origin'
WHY_LIMIT = 'day_limit'
WHY_SUBJECT = 'subject'         # no pattern 1, the subject or BID of one of our PNs
WHY_PARTNER = 'other_partner'   # SECURITY>BBS-127 MUSS 1: not the session of the partner our PN went to


def _base(call) -> str:
    text = call.decode('latin-1', 'replace') if isinstance(call, (bytes, bytearray)) else str(call or '')
    return text.strip().upper().split('.')[0].split('-')[0]


def _text(value) -> str:
    return value.decode('latin-1', 'replace') if isinstance(value, (bytes, bytearray)) else str(value or '')


def _bytes(value) -> bytes:
    return bytes(value) if isinstance(value, (bytes, bytearray)) else str(value or '').encode('latin-1', 'replace')


def _norm(subject) -> str:
    return _text(subject).strip().upper()


# ---------------------------------------------------------------------------------------------------- the pattern
def pattern1(subject, header, text):
    """ our subject (after 'UNKNOWN:') if all marks are there, else None """
    subject = _text(subject).strip()
    if not subject.upper().startswith(PREFIX) or not X_INFO_RE.search(_bytes(header)):
        return None
    if _bytes(text).strip(b' \t\r\n'):
        return None
    ours = subject[len(PREFIX):]
    return ours if ours.strip() else None


def subject_matches(ours, theirs) -> bool:
    """ case and blanks at both ends ignored; theirs may be cut: a prefix of at least SUBJECT_MIN of ours """
    ours, theirs = _norm(ours), _norm(theirs)
    if not ours or not theirs:
        return False
    if ours == theirs:
        return True
    return len(theirs) >= min(SUBJECT_MIN, len(ours)) and ours.startswith(theirs)


# ---------------------------------------------------------------------------------------------------- hint list
class Hints:
    """ bbs_noroute_hints: [{bid, answers, box, time, pattern, why}] newest last; no subject, no text """

    def __init__(self, data_dir, clock=time.time):
        self._path = os.path.join(str(data_dir), FILE_NAME) if data_dir else ''
        self._clock = clock
        self._lock = threading.Lock()
        self._rows = self._load()

    def _load(self) -> list:
        if not self._path or not os.path.isfile(self._path):
            return []
        try:
            if os.path.getsize(self._path) > READ_MAX:
                raise ValueError('too large')
            with open(self._path, encoding='utf-8') as f:
                rows = json.load(f)
        except (OSError, ValueError) as ex:
            BBS_LOG.error(LOG_TAG + f'{FILE_NAME} not read: {ex!r}')
            return []
        return [r for r in rows if isinstance(r, dict)][-HINTS_MAX:] if isinstance(rows, list) else []

    def _save(self):
        if not self._path:
            return
        tmp = self._path + '.tmp'
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                json.dump(self._rows, f)
            os.replace(tmp, self._path)
        except OSError as ex:
            BBS_LOG.error(LOG_TAG + f'{FILE_NAME} not written: {ex!r}')
            if os.path.exists(tmp):
                os.remove(tmp)

    def add(self, bid, answers, box, pattern='', why=''):
        now = self._clock()
        row = dict(bid=str(bid)[:12], answers=str(answers)[:12], box=_base(box)[:10], time=float(now),
                   pattern=str(pattern)[:20], why=str(why)[:20])
        with self._lock:
            self._rows = [r for r in self._rows if now - float(r.get('time', 0)) <= HINT_DAYS * 86400]
            self._rows.append(row)
            self._rows = self._rows[-HINTS_MAX:]
            self._save()
        return row

    def rows(self) -> list:
        now = self._clock()
        with self._lock:
            return [dict(r) for r in self._rows if now - float(r.get('time', 0)) <= HINT_DAYS * 86400]


def get_hints(bbs):
    hints = bbs.__dict__.get('_noroute_hints')
    if hints is None:
        from cfg.constant import CFG_bbs_data_path
        hints = bbs._noroute_hints = Hints(CFG_bbs_data_path if bbs.__dict__.get('_service_persist') else '')
    return hints


# ---------------------------------------------------------------------------------------------------- the session
def note(bbs, msg: dict, partner: str) -> bool:
    """ a PN stored from the forward session of `partner`: queued for the cron when it can count at all """
    partner = _base(partner)
    if partner not in {_base(p) for p in (getattr(bbs, '_fwd_cfg', None) or {})}:
        return False
    if str(msg.get('message_type', '')).upper() != 'P':
        return False
    own = _base((getattr(bbs, '_pms_cfg', None) or {}).get('user'))
    if not own or _base(msg.get('recipient_bbs')) not in ('', own) or _base(msg.get('sender_bbs')) == own:
        return False                    # a mail for a foreign box, a mail of the own box
    subject = _text(msg.get('subject')).strip()
    if subject.startswith('***') and subject.endswith('***'):
        return False                    # a sysop note of PoPT
    queue = bbs.__dict__.setdefault('_noroute_q', [])
    if len(queue) >= QUEUE_MAX:
        log_throttled(BBS_LOG, logging.WARNING, 'noroute_q_full', LOG_TAG + 'queue full, a PN is not looked at')
        return False
    queue.append(dict(bid=_text(msg.get('bid')), partner=partner, subject=subject[:120],
                      header=_bytes(msg.get('header'))[:4096], text=_bytes(msg.get('msg'))[:256],
                      receiver=_base(msg.get('receiver')), box=_text(msg.get('sender_bbs')).strip().upper(),
                      path=[_text(x) for x in list(msg.get('path') or ())[:50]]))
    return True


# ---------------------------------------------------------------------------------------------------- the cron
def _sent_pns(bbs, user: str, now: float) -> list:
    """ [(bid, to_bbs, subject)] of the PNs (flag S+) the user sent in CAND_DAYS, newest first """
    db = bbs.get_db()
    page = getattr(db, 'bbs_web_out_page', None)
    if not callable(page):
        return []
    out, before = [], None
    for _n in range(OUT_PAGES_MAX):
        rows = page(user, before_id=before, limit=OUT_PAGE) or []
        for mid, bid, _frm, _to, to_bbs, subject, sent, flag in rows:
            try:
                age = now - datetime.strptime(_text(sent), TIME_FORMAT).timestamp()
            except ValueError:
                continue
            if age > CAND_DAYS * 86400:
                return out
            if _text(flag) == 'S+':
                out.append((_text(bid), _text(to_bbs).upper(), _text(subject)))
        if len(rows) < OUT_PAGE:
            break
        before = rows[-1][0]
    return out


REGION_PARTS_MIN = 2            # KOORDINATION (T6): a region like DEU.EU; a shorter one only for a known box


def _known_box(bbs, box: str) -> bool:
    """ the box is known here: a way to it in the way table, or the user DB has it as a BBS """
    try:
        if bbs.get_db().bbs_get_fwdPaths_lowHop(box):
            return True
    except Exception:       # noqa: BLE001 - no way table
        pass
    try:
        ent = bbs.get_userDB().get_entry(box, add_new=False)
    except Exception:       # noqa: BLE001 - no user DB: not known
        return False
    return bool(ent) and str(getattr(ent, 'TYP', '') or '').upper() in ('BBS', 'SYS-BBS')


def _region_counts(bbs, box: str, region: str) -> bool:
    return bool(region) and (len([p for p in region.split('.') if p]) >= REGION_PARTS_MIN or _known_box(bbs, box))


def _behind(bbs, box: str, box_addr: str, to_bbs: str) -> bool:
    """ the target box is the reporting box or lies behind it: region suffix (a region of at least 2 parts, or a
        box known by the way table / user DB), or the box on a stored way to the target """
    target = _base(to_bbs)
    if target == box:
        return True
    region = box_addr.split('.', 1)[1] if '.' in box_addr else ''
    if region and to_bbs.endswith('.' + region) and _region_counts(bbs, box, region):
        return True
    try:
        ways = bbs.get_db().bbs_get_fwdPaths_lowHop(target) or []
    except Exception:       # noqa: BLE001 - no way table: not behind
        return False
    return any(box in re.findall(r'[A-Z0-9]+', _text(path).upper()) for _p, _h, path in ways)


def _sent_to(bbs, bid: str) -> set:
    """ the partners our PN `bid` was really handed to (queue rows S+; after a reroute more than one) """
    from bbs.bbs_fwd_reroute import _q_partners
    return {_base(partner) for partner, flag in _q_partners(bbs.get_db(), bid) if _text(flag) == 'S+'}


def _lowest_box(path) -> str:
    from bbs.bbs_fnc import r_hops
    hops = r_hops(path or ())
    return _base(hops[-1][0]) if hops else ''


def _day_state(bbs, now: float) -> dict:
    day = int(now // 86400)
    state = bbs.__dict__.get('_noroute_day')
    if not state or state.get('day') != day:
        state = bbs._noroute_day = dict(day=day, all=0, per={})
    return state


def _day_ok(bbs, partner: str, now: float) -> bool:
    """ SOLL 1: DAY_PER_PARTNER reroutes per reporting session partner, DAY_ALL in all, per UTC day """
    state = _day_state(bbs, now)
    return state['all'] < DAY_ALL and state['per'].get(partner, 0) < DAY_PER_PARTNER


def _day_count(bbs, partner: str, now: float):
    state = _day_state(bbs, now)
    state['all'] += 1
    state['per'][partner] = state['per'].get(partner, 0) + 1


def _audit(partner, box, why):
    try:
        from core.security import get_security
        get_security().audit('bbs', 'bbs_noroute_hint', call=partner, box=box, why=why)
    except Exception as ex:     # noqa: BLE001
        BBS_LOG.error(LOG_TAG + f'audit bbs_noroute_hint: {ex!r}')


def _hint(bbs, item, answers, box, pattern, why):
    get_hints(bbs).add(item['bid'], answers, box, pattern, why)
    BBS_LOG.info(LOG_TAG + f"{item['bid']} from {box} over {item['partner']}: hint only ({why})")
    if pattern:
        _audit(item['partner'], box, why)


def _one(bbs, item: dict, now: float) -> str:
    ours = pattern1(item['subject'], item['header'], item['text'])
    box_addr = item['box']
    box = _base(box_addr) or _lowest_box(item['path'])
    sent = _sent_pns(bbs, item['receiver'], now)
    if ours is None:
        subject = _norm(item['subject'])
        for bid, _to_bbs, theirs in sent:
            if (_norm(theirs) and _norm(theirs) in subject) or (bid and bid.upper() in subject):
                _hint(bbs, item, bid, box, '', WHY_SUBJECT)
                return WHY_SUBJECT
        return ''
    if _lowest_box(item['path']) != box:
        _hint(bbs, item, '', box, PATTERN1, WHY_FROM)          # SOLL 2: From is not the origin
        return WHY_FROM
    cands = [(bid, to_bbs) for bid, to_bbs, theirs in sent
             if subject_matches(theirs, ours) and _behind(bbs, box, box_addr, to_bbs)]
    if len(cands) != 1:
        why = WHY_MANY if cands else WHY_NO_CAND
        _hint(bbs, item, cands[0][0] if cands else '', box, PATTERN1, why)
        return why
    bid = cands[0][0]
    if not _day_ok(bbs, item['partner'], now):
        _hint(bbs, item, bid, box, PATTERN1, WHY_LIMIT)       # SOLL 1
        log_throttled(BBS_LOG, logging.WARNING, 'noroute_day_limit',
                      LOG_TAG + f'day limit of unknown reports reached ({DAY_PER_PARTNER} per partner, '
                                f'{DAY_ALL} in all): hints only until tomorrow (UTC)')
        return WHY_LIMIT
    sent_to = _sent_to(bbs, bid)
    if not sent_to:
        _hint(bbs, item, bid, box, PATTERN1, WHY_NO_CAND)     # no queue row S+: we cannot tell the way
        return WHY_NO_CAND
    if item['partner'] not in sent_to:
        _hint(bbs, item, bid, box, PATTERN1, WHY_PARTNER)     # SECURITY>BBS-127 MUSS 1 (a), (b)
        return WHY_PARTNER
    over = item['partner']
    from bbs import bbs_noroute_react
    action = bbs_noroute_react.react(bbs, bid, over, box, PATTERN1, now)        # 3.8.3 b
    if not action:
        _hint(bbs, item, bid, box, PATTERN1, WHY_LIMIT)
        return WHY_LIMIT
    if action == bbs_noroute_react.ACT_REROUTED:
        _day_count(bbs, item['partner'], now)           # SOLL 1 of BBS-125 counts reroutes (3.8.3 b: 20 on top)
    return action


def task(bbs, now=None) -> int:
    now = time.time() if now is None else now
    from bbs import bbs_noroute_react
    bbs_noroute_react.flush(bbs, now)           # SOLL 2: the reports that waited for a new UTC day
    queue = bbs.__dict__.get('_noroute_q')
    if not queue:
        return 0
    todo, queue[:] = queue[:RUN_MAX], queue[RUN_MAX:]
    for item in todo:
        try:
            _one(bbs, item, now)
        except Exception as ex:     # noqa: BLE001 - one mail, never the cron
            log_throttled(BBS_LOG, logging.ERROR, 'noroute_error', LOG_TAG + f"{item.get('bid')}: {ex!r}")
    return len(todo)
