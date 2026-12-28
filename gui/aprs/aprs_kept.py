"""
R68 (KOORDINATION, DEV-GUI/berichte/WARTESTELLEN_R67.md #2): the APRS windows no longer wait for the core in the
Tk thread. A read gives the last answer at once and asks the core again without waiting (query_async); when the
new answer differs, the window's on_new redraws it - so the first fill does not wait either.

    kept = KeptAnswers(ask, ask_async, cancel)  ask(name, **args) -> value (the old way, waits)
                                                ask_async(name, args, done) -> ticket, 0: not sent
    kept.get('aprs.msg_pool', None, on_new)     last answer (default before the first), a refresh sent
    kept.close()                                its refreshes on the way cancelled, nothing kept

Rules (in the manner of gui/guiMain/ui_query_cache.QueryCache, but no first read that waits):
  * every read sends one refresh unless one is on the way; a read while one is on the way asks for one more
    after it (a change between sending and answer is not missed). The answer replaces the value; on_new of the
    readers since the last answer is called once if it differs from the value before (plain data, ==).
  * without query_async (ask_async None or 0: no client, an old client, the test fakes) the read asks at once
    and waits as before - the answer is current, on_new is not called.
  * a failed answer keeps the last value (logged, throttled); a refresh without answer after REFRESH_MAX_S
    (lost done) is sent again on the next read.
  * R75: a paged table (aprs_pages.PAGED) is asked page by page (offset); the value is replaced only when the
    empty last page came - a failed page keeps the last value whole.
Tk thread only (done runs in the collector's drain); standard library only, Python >= 3.8.
"""
import logging
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from gui.aprs import aprs_pages
from gui.guiMain.ui_query_cache import args_key

REFRESH_MAX_S = 15.0
WAITERS_MAX = 20            # on_new callbacks kept per entry (the same bound method counts once)
_UNSET = object()


class _Entry:
    __slots__ = ('value', 'ticket', 'sent', 'again', 'waiters', 'gen', 'partial', 'pages')

    def __init__(self):
        self.value, self.ticket, self.sent, self.again, self.waiters, self.gen = _UNSET, 0, 0.0, False, [], 0
        self.partial, self.pages = None, 0


class KeptAnswers:
    def __init__(self, ask, ask_async=None, cancel=None, clock=time.monotonic):
        self._ask, self._ask_async, self._cancel, self._clock = ask, ask_async, cancel, clock
        self._entries = {}
        self._gen = 0
        self.asked = 0              # synchronous asks (waiting) - for tests and the measurement
        self.refreshed = 0          # asynchronous refreshes sent

    def get(self, name: str, default=None, on_new=None, **args):
        key = (name, args_key(args))
        entry = self._entries.get(key)
        if entry is None:
            entry = self._entries[key] = _Entry()
        if on_new is not None and on_new not in entry.waiters and len(entry.waiters) < WAITERS_MAX:
            entry.waiters.append(on_new)
        now = self._clock()
        if entry.ticket and now - entry.sent < REFRESH_MAX_S:
            entry.again = True          # one more after the answer on the way
        elif not self._send(key, entry, name, args, now):
            entry.waiters.clear()
            self.asked += 1
            if name in aprs_pages.PAGED:
                entry.value = aprs_pages.collect(self._ask, name, **args)
            else:
                entry.value = self._ask(name, **args)     # the old way: current now, nobody to tell later
            return entry.value
        return default if entry.value is _UNSET else entry.value

    def close(self):
        for entry in self._entries.values():
            self._drop(entry)
        self._entries.clear()

    # ------------------------------------------------------------ inside
    def _drop(self, entry):
        ticket, entry.ticket = entry.ticket, 0
        if ticket and self._cancel is not None:
            try:
                self._cancel(ticket)
            except Exception as ex:     # noqa: BLE001 - a client that is gone took its tickets along
                log_throttled(logger, logging.WARNING, 'aprs_kept_cancel', f"APRS: cancel of a refresh ({ex})")

    def _send(self, key, entry, name, args, now, offset: int = 0) -> bool:
        if self._ask_async is None:
            return False
        self._drop(entry)
        self._gen += 1
        gen = entry.gen = self._gen
        again = entry.again if offset else False
        sent_args = dict(args)
        if name in aprs_pages.PAGED:
            sent_args['offset'] = offset
            if not offset:
                entry.partial, entry.pages = None, 0

        def done(ok, error='', value=None):
            self._done(key, gen, name, args, ok, error, value)
        try:
            ticket = int(self._ask_async(name, sent_args, done) or 0)
        except Exception as ex:     # noqa: BLE001 - any refusal of the client: the old way
            log_throttled(logger, logging.WARNING, ('aprs_kept_async', name), f"APRS: {name} not sent ({ex})")
            ticket = 0
        if not ticket:
            return False
        entry.ticket, entry.sent, entry.again = ticket, now, again
        self.refreshed += 1
        return True

    def _done(self, key, gen, name, args, ok, error, value):
        entry = self._entries.get(key)
        if entry is None or entry.gen != gen:
            return                      # closed, or sent again meanwhile
        entry.ticket = 0
        if ok and name in aprs_pages.PAGED:
            n = aprs_pages.count(value)
            entry.partial = aprs_pages.merge(entry.partial, value) if value is not None else entry.partial
            entry.pages += 1
            if n and entry.pages < aprs_pages.PAGES_MAX:
                if self._send(key, entry, name, args, self._clock(), aprs_pages.count(entry.partial)):
                    return              # the next page; the value waits for the last one
                ok, error = False, 'next page not sent'
            value, entry.partial = entry.partial, None
        changed = False
        if ok:
            changed = entry.value is _UNSET or entry.value != value
            entry.value = value
        else:
            log_throttled(logger, logging.WARNING, ('aprs_kept_failed', name),
                          f"APRS: {name}: {error} - the last answer stays")
        again = entry.again and self._send(key, entry, name, args, self._clock())
        if not changed:
            if not again:
                entry.waiters = []      # nothing new; the next read registers again
            return                      # sent again: the readers wait for that answer
        waiters, entry.waiters = entry.waiters, []
        for fnc in waiters:
            try:
                fnc()
            except Exception as ex:     # noqa: BLE001 - one closed window must not stop the others
                if type(ex).__name__ != 'TclError':
                    logger.error(f'APRS: redraw after {name} failed: {ex}', exc_info=True)
