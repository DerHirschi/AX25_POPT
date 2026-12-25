"""
S2 facade of the box mail (core/ui_port/REGISTRIEREN.md, R62b BBS-146): the side tab 'Box-Mails' of the GUI reads
the lists and copies the core's hub keeps (core/boxmail/hub.py); the event boxmail_changed(own, box) says when.

Read (operator, slow: files; everything local only - user text):
    boxmail.boxes                      [[own, box]] of every stored list
    boxmail.list(own, box)             {rows: {nr (text): row}, unstored: bool, cut: bool} - the newest rows within
                                       LIST_BUDGET bytes and LIST_ROWS_MAX rows (cut: some were left out)
    boxmail.read(own, box, nr)         {text, cut}: the local copy of one mail ('' without one), at most
                                       TEXT_MAX_BYTES UTF-8 bytes (SECURITY>BBS-59 K1: below RESULT_MAX_BYTES)
Write (admin: deletes data; slow, result):
    boxmail.delete(own, box, nr)       deletes the local copy of one mail in the own box folder: bool; one audit
                                       line (own, box, nr, never the text), then boxmail_changed
Without an attached hub (no core hub, tests): the reads answer empty, delete False. Calls are checked like the
store's folder names (letters, digits, '-', at most CALL_MAX). Tk-free.
"""
import json
import logging

from cfg.cfg_fnc import is_safe_call_dirname
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.boxmail import hub as box_hub
from core.boxmail.box_const import box_key
from core.ui_port.commands import command
from core.ui_port.queries import query

CALL_MAX = 12
NR_MAX = 10 ** 7
TEXT_MAX_BYTES = 160 * 1024     # boxmail.read: one answer stays below the facade's RESULT_MAX_BYTES (192 KiB)
LIST_BUDGET = 160 * 1024        # boxmail.list: bytes of the rows (as JSON)
LIST_ROWS_MAX = 2000            # ... and rows (= core.boxmail.store MAX_ROWS)


def _call(name: str, value) -> str:
    call = box_key(value)
    if not call or len(call) > CALL_MAX or not is_safe_call_dirname(call):
        raise ValueError(f'{name}: 1-{CALL_MAX} letters, digits or -')
    return call


def _nr(value) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= NR_MAX:
        raise ValueError(f'nr: 0-{NR_MAX}')
    return value


@query('boxmail.boxes', role='operator', local_only=True, slow=True)
def _boxes(core):
    """ [[own, box]] of every stored box mail list """
    hub = box_hub.get_hub()
    return hub.boxes() if hub is not None else []


@query('boxmail.list', role='operator', local_only=True, slow=True, args={'own': str, 'box': str})
def _list(core, own, box):
    """ {rows: {nr: row}, unstored: bool} of one box (rows as the store keeps them) """
    own, box = _call('own', own), _call('box', box)
    hub = box_hub.get_hub()
    if hub is None:
        return {'rows': {}, 'unstored': False, 'cut': False}
    rows, unstored = hub.rows(own, box)
    out, size, cut = {}, 0, False
    for nr in sorted(rows, reverse=True):              # the newest first
        row = dict(rows[nr])
        size += len(json.dumps(row, ensure_ascii=False, default=str).encode('utf-8')) + 16
        if len(out) >= LIST_ROWS_MAX or size > LIST_BUDGET:
            cut = True
            break
        out[str(nr)] = row
    return {'rows': out, 'unstored': unstored, 'cut': cut}


@query('boxmail.read', role='operator', local_only=True, slow=True, args={'own': str, 'box': str, 'nr': int})
def _read(core, own, box, nr):
    """ {text, cut}: the local copy of one mail ('' without one), cut to TEXT_MAX_BYTES """
    own, box, nr = _call('own', own), _call('box', box), _nr(nr)
    hub = box_hub.get_hub()
    text = str(hub.read(own, box, nr) or '') if hub is not None else ''
    raw = text.encode('utf-8')
    if len(raw) <= TEXT_MAX_BYTES:
        return {'text': text, 'cut': False}
    return {'text': raw[:TEXT_MAX_BYTES].decode('utf-8', 'ignore'), 'cut': True}


def _audit_delete(own: str, box: str, nr: int):
    """ the deletion into the audit of the security center: calls and number only, never the text """
    try:
        from core.security import get_security
        sec = get_security()
        if sec is not None:
            sec.audit('ui', 'boxmail_delete', own=own, box=box, nr=nr)
    except Exception as ex:
        log_throttled(logger, logging.WARNING, ('ui_boxmail_delete_audit', type(ex).__name__),
                      f'UI boxmail.delete: no audit entry: {ex!r}')


@command('boxmail.delete', role='admin', local_only=True, slow=True, result=True, key='box',
         args={'own': str, 'box': str, 'nr': int})
def _delete(core, own, box, nr):
    """ deletes the local copy of one mail (the list row stays, as the store does it): bool """
    own, box, nr = _call('own', own), _call('box', box), _nr(nr)
    hub = box_hub.get_hub()
    if hub is None:
        return False
    done = bool(hub.delete(own, box, nr))
    if done:
        _audit_delete(own, box, nr)
    return done
