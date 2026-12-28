"""
S2 facade of the notifications for the settings page (gui/settings/guiNotifySettings.py, CONFIG-95 F4).

    notify.report_preview   query, admin, slow (note, dist, interval ''|monthly|weekly, PRIO 129 e): (subject, text) of the monthly report of the previous
                            month from the running PoPT (core/notify/status_report.py) - the page builds nothing
                            itself. {ok, subject, text, cut, error}; error: 'no_job' (no report job running) or
                            'failed' (the reason is in the core's log), never an exception to the GUI.

    notify.status           query, admin: the state of the running hub for the state line of the page.
                            {hub, enabled, targets, sent, failed, queued, dropped, problems, test_wait_s}; only
                            target names and problem keys (PROBLEMS, else 'other'): no token, no chat id, no
                            address or URL of a target (R61, KOORDINATION>CONFIG-101). Without hub {hub: False}.
    notify.test             command, admin, result: ONE test message to every enabled target (hub.send_test, as
                            before). The core lets one through every TEST_GAP_S for every front together; an audit
                            line without content. Result {ok, error, wait_s}; error 'no_hub', 'wait' or 'failed'
                            (the reason is in the core's log), never an exception to the GUI.
    notify.popup_take       command, admin, result: the messages waiting for the popup window
                            (core/notify/popup.py take(): it empties the queue, so a command, not a query).
                            {items: [[time, text]], dropped, cut}; at most POPUP_MAX items of POPUP_TEXT_MAX
                            characters; secrets of the notify config (token, chat ids, api_url) are replaced.
                            IP addresses stay as they are, as today for the local target popup (the sysop
                            decides on bans with them) - that holds only because it is local_only: a release for
                            remote fronts (S4) must mask them (targets.mask_ips), KOORDINATION>CONFIG-103.
                            admin, not operator: the texts carry full IP addresses (leak rule: addresses for
                            admin only, SECURITY>CONFIG-45 SOLL 1); the local GUI is an admin LocalClient.
                            take() empties the queue for every front: with two local fronts only one sees a
                            message (KANN 1: a read pointer per client when a second front comes).
                            No audit: the GUI tasker reads its own display every second.

admin and local_only: the report names ports, stations and numbers of this PoPT (DEV-Security, S3).
Tk-free, Python >= 3.8.
"""
import logging
import re
import threading
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.ui_port.commands import command
from core.ui_port.queries import RESULT_MAX_BYTES, query

TEXT_MAX_BYTES = RESULT_MAX_BYTES - 8192        # room for the subject and the frame of the answer
SUBJECT_MAX = 200
TARGETS_MAX = 32            # target names in notify.status
NAME_MAX = 40               # characters of one target name
# target names are config keys (free text): only plain names go out, never e.g. a chat id used as a name
# (SECURITY>CONFIG-44 KANN)
NAME_RE = re.compile(r'^[a-z][a-z0-9_]{0,%d}$' % (NAME_MAX - 1))
TEST_GAP_S = 30.0           # notify.test: at most one test message in this time, for every front together
# the problems the targets name (core/notify/telegram.py, bbs_mail.py, hub.py): fixed texts, never a value of the
# config; anything else goes out as 'other' (the page shows a general text, the core's log the reason)
PROBLEMS = frozenset((
    'no valid bot token', 'no chat id', 'api_url not allowed', 'unknown target type', 'no receiver call',
    'receiver call not valid', 'BBS not running', 'BBS cannot take system mail',
    'bot token refused by Telegram (check it in the settings)',
    'every chat refused the bot (blocked, removed or unknown chat id)'))

POPUP_MAX = 100             # = popup.QUEUE_MAX
POPUP_TEXT_MAX = 2000       # characters of one popup text
SECRET_MIN = 5              # shorter config values are not searched for (would cut ordinary words and numbers);
                            # a secret this short stays in the text (SECURITY>CONFIG-45 KANN 2; tokens are long)
SECRET_MARK = '***'

_test_lock = threading.Lock()
_test_last = {'at': None}       # monotonic time of the last test message let through
_clock = time.monotonic


def _cut(text: str, max_bytes: int) -> tuple:
    data = str(text).encode('utf-8')
    if len(data) <= max_bytes:
        return str(text), False
    return data[:max_bytes].decode('utf-8', errors='ignore'), True


@query('notify.report_preview', role='admin', slow=True, local_only=True,
       args={'note': (str, ''), 'dist': (str, ''), 'interval': (str, '')})
def _report_preview(core, note, dist, interval=''):
    """ the monthly report as it would be sent now, with the page's note and distributor """
    from cfg.notify_cfg import REPORT_DIST_MAX, REPORT_NOTE_MAX, clean_dist
    if len(note) > REPORT_NOTE_MAX:
        raise ValueError(f'note: at most {REPORT_NOTE_MAX} characters')
    if len(dist) > REPORT_DIST_MAX:
        raise ValueError(f'dist: at most {REPORT_DIST_MAX} characters')
    from cfg.notify_cfg import REPORT_INTERVALS
    if interval and interval not in REPORT_INTERVALS:
        raise ValueError(f'interval: one of {", ".join(REPORT_INTERVALS)}')
    from core.notify import status_report
    job = status_report.current_job()
    if job is None:
        return {'ok': False, 'subject': '', 'text': '', 'cut': False, 'error': 'no_job'}
    try:
        period = job.preview_period(interval) if interval else job.preview_period()   # '' = the stored one
        subject, text = job.build(period, note=note, dist=clean_dist(dist))
    except Exception as ex:      # noqa: the page shows 'failed', the reason stays here
        log_throttled(logger, logging.WARNING, ('notify_report_preview', type(ex).__name__),
                      f"Notify: report preview failed: {type(ex).__name__}")   # the type only (SECURITY-296 KANN)
        return {'ok': False, 'subject': '', 'text': '', 'cut': False, 'error': 'failed'}
    text, cut = _cut(text, TEXT_MAX_BYTES)
    return {'ok': True, 'subject': str(subject)[:SUBJECT_MAX], 'text': text, 'cut': cut, 'error': ''}


def _hub():
    from core.notify import get_notify
    return get_notify()


def _int(value) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def _plain(name) -> bool:
    return isinstance(name, str) and bool(NAME_RE.match(name))


def _test_wait(now: float) -> int:
    """ seconds until the next test message is let through (0 = now) """
    last = _test_last['at']
    if last is None:
        return 0
    left = TEST_GAP_S - (now - last)
    return int(left + 0.999) if left > 0 else 0


@query('notify.status', role='admin', local_only=True)
def _status(core):
    """ the state of the notification hub: target names, counters and problem keys, never a secret """
    hub = _hub()
    if hub is None:
        return {'hub': False}
    try:
        state = hub.status()
    except Exception as ex:      # noqa: hub stopped meanwhile; the page shows 'unknown'
        log_throttled(logger, logging.WARNING, ('notify_status', type(ex).__name__),
                      f"Notify: status failed: {type(ex).__name__}")
        return {'hub': False}
    state = state if isinstance(state, dict) else {}
    names = [n for n in list(state.get('targets') or ()) if _plain(n)][:TARGETS_MAX]
    problems = {}
    for name, problem in list((state.get('problems') or {}).items()):
        if problem and _plain(name) and len(problems) < TARGETS_MAX:
            problems[name] = problem if problem in PROBLEMS else 'other'
    with _test_lock:
        wait = _test_wait(_clock())
    return {'hub': True, 'enabled': bool(state.get('enabled')), 'targets': names,
            'sent': _int(state.get('sent')), 'failed': _int(state.get('failed')),
            'queued': _int(state.get('queued')), 'dropped': _int(state.get('dropped')),
            'problems': problems, 'test_wait_s': wait}


def _audit_test():
    """ the test message into the audit of the security center: no content, no target data """
    try:
        from core.security import get_security
        sec = get_security()
        if sec is not None:
            sec.audit('ui', 'notify_test')
    except Exception as ex:
        log_throttled(logger, logging.WARNING, ('notify_test_audit', type(ex).__name__),
                      f"Notify: test message: no audit entry: {type(ex).__name__}")


@command('notify.test', role='admin', local_only=True, result=True, key='')
def _test(core):
    """ one test message to every enabled target; at most one every TEST_GAP_S (every front) """
    hub = _hub()
    if hub is None:
        return {'ok': False, 'error': 'no_hub', 'wait_s': 0}
    with _test_lock:
        now = _clock()
        wait = _test_wait(now)
        if wait:
            return {'ok': False, 'error': 'wait', 'wait_s': wait}
        _test_last['at'] = now          # also when the send fails: no burst of retries
    _audit_test()
    try:
        hub.send_test()
    except Exception as ex:      # noqa: hub stopped meanwhile; the reason stays in the core's log
        log_throttled(logger, logging.WARNING, ('notify_test', type(ex).__name__),
                      f"Notify: test message failed: {type(ex).__name__}")
        return {'ok': False, 'error': 'failed', 'wait_s': 0}
    return {'ok': True, 'error': '', 'wait_s': 0}


def _secrets(hub) -> list:
    """ the secret values of the notify config: tokens, chat ids, api urls (longest first) """
    out = set()
    try:
        cfg = hub.cfg() if hub is not None else {}
    except Exception:            # noqa: no config, nothing to look for
        cfg = {}
    for tcfg in ((cfg or {}).get('targets') or {}).values():
        if not isinstance(tcfg, dict):
            continue
        chats = tcfg.get('chat_ids')
        chats = chats if isinstance(chats, (list, tuple)) else str(chats or '').replace(';', ',').split(',')
        for value in [tcfg.get('token'), tcfg.get('api_url')] + list(chats):
            value = str(value or '').strip()
            if len(value) >= SECRET_MIN:
                out.add(value)
    return sorted(out, key=len, reverse=True)


def _popup_text(text, secrets) -> tuple:
    """ (clean text, cut) """
    from core.notify.hub import clean_text
    text = clean_text(text)
    for secret in secrets:
        text = text.replace(secret, SECRET_MARK)
    if len(text) > POPUP_TEXT_MAX:
        return text[:POPUP_TEXT_MAX], True
    return text, False


@command('notify.popup_take', role='admin', local_only=True, result=True, key='')
def _popup_take(core):
    """ the messages for the popup window, oldest first; the queue is empty afterwards """
    from core.notify import popup
    items = popup.take()
    secrets = _secrets(_hub()) if items else []
    out, cut = [], False
    for when, text in items[-POPUP_MAX:]:
        text, was_cut = _popup_text(text, secrets)
        cut = cut or was_cut
        try:
            when = float(when)
        except (TypeError, ValueError):
            when = 0.0
        out.append([when, text])
    return {'items': out, 'dropped': popup.dropped(), 'cut': cut or len(items) > POPUP_MAX}
