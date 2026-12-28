"""
TW-P147-1 (KOORDINATION, R75): the size guard of every answer the GUI listener sends.

A wire message is at most wire.MAX_TEXT_BYTES; the client takes nothing larger (wire.loads). An answer over it was
sent as it was, the client dropped it as "no wire data" and closed the connection (mh.list of 1000 rows, 322 KB).
Now:

  * queries, commands, login, logout ... (GuiListener.wire_response): an answer over ANSWER_BYTES goes out as the
    error JobFailed "<name>: result too large (<n> bytes, at most <max>)" - the connection stays, the caller learns
    why; one throttled WARNING line per way and name with the size (note);
  * the event stream (EventStream.wait): the events of one answer at most EVENTS_BYTES, the rest comes with the next
    request; one event alone over it is replaced (stand_in): a job_done by a failed job_done with the reason (the
    waiting caller learns it), any other event by 'resync' (the subscribers read again); the answer as a whole over
    ANSWER_BYTES: {'resync'} (GuiApi._events).

Tk-free, standard library only (Python >= 3.8).
"""
import logging

from cfg.log_helpers import log_throttled, safe_text
from cfg.logger_config import logger
from core.ui_port import wire

ANSWER_BYTES = wire.MAX_TEXT_BYTES
EVENTS_BYTES = wire.MAX_TEXT_BYTES - 32 * 1024     # the events of one answer; the rest: seq, versions, remote_system
TOO_LARGE = 'result too large'


def wire_size(value) -> int:
    """ bytes of the wire form; -1 when it is no wire data (the caller's own error handling decides) """
    try:
        return len(wire.dumps(value).encode('utf-8'))
    except (TypeError, ValueError):
        return -1


def too_large_text(name: str, size: int, limit: int = ANSWER_BYTES) -> str:
    return f'{safe_text(str(name or "?"), 60)}: {TOO_LARGE} ({size} bytes, at most {limit})'


def note(where: str, name: str, size: int, limit: int = ANSWER_BYTES):
    """ one WARNING line per way and name and minute (the name comes from the request: cut and cleaned) """
    name = safe_text(str(name or '?'), 60)
    log_throttled(logger, logging.WARNING, ('gui_too_large', where, name),
                  f"GUI listener: {where} '{name}' {TOO_LARGE} ({size} bytes, at most {limit}) - "
                  f"refused, the connection stays")


def is_query_job(name) -> bool:
    """ a slow query's job name ('<client>:?<query>:<n>', core/ui_port/queries._run_slow); else a command """
    return isinstance(name, str) and ':?' in name


def result_lost(fields: dict, why: str) -> dict:
    """ the job_done fields in place of a result that does not reach the client (PLAN-PROTOKOLL>CORE-2 M1): a
        query fails (asking again is harmless); a command ran - ok and error stay as they were, result_lost says
        why its result is missing (never ok False: the GUI would offer to send it again, §5.2a) """
    if is_query_job(fields.get('name')):
        return {'ok': False, 'error': why, 'result': None}
    return {'ok': fields.get('ok') is True, 'error': fields.get('error') or '', 'result': None, 'result_lost': why}


def stand_in(event: dict, size: int) -> dict:
    """ the event in place of one that is over EVENTS_BYTES alone (same seq) """
    fields = event.get('f') if isinstance(event.get('f'), dict) else {}
    kind = event.get('kind')
    note('event', kind if fields.get('name') is None else f'{kind}:{fields.get("name")}', size, EVENTS_BYTES)
    if kind == 'job_done':
        out = {k: fields[k] for k in ('name', 'id', 'tag') if k in fields}
        out.update(result_lost(fields, too_large_text(fields.get('name') or kind, size, EVENTS_BYTES)))
        return {'seq': event.get('seq'), 'kind': 'job_done', 'f': out}
    return {'seq': event.get('seq'), 'kind': 'resync', 'f': {'dropped': 1}}


def cut_events(events) -> list:
    """ the first events in order whose wire form together stays within EVENTS_BYTES (at least one, maybe a
        stand_in); the caller delivers up to the last seq of the list """
    out, size = [], 0
    for event in events:
        n = wire_size(event)
        if n > EVENTS_BYTES:
            if out:
                break                       # this one alone comes in the next answer
            event, n = stand_in(event, n), 0
        elif out and size + n + 1 > EVENTS_BYTES:
            break
        out.append(event)
        size += max(n, 0) + 1
    return out
