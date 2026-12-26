"""
The security window's way to the core (R63, Fern-GUI S2): the security.* queries and commands over the main
window's UiClient (core/security/security_ui_window.py, core/security/security_ui_port.py). The answers come as
job_done in the window's thread (poll(), called by the window's tasker); done(ok, error, result) gets the result as
plain data (thawed: the core hands out frozen snapshots, the window changes its copies). A missing client, a refusal,
a failed or a lost answer is ok=False with the reason - never an empty 'all well'. Tk-free.

    link = SecurityLink(client)
    link.query_then('security.window', done, parts=['status'], known=None)     # slow query
    link.do('security.ban', done, target='192.0.2.7', ...)               # command with result
    link.poll()                                                          # in the window's thread
"""
import logging
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

NO_CORE = 'no connection to the core'
NO_ANSWER = 'no answer from the core'
ANSWER_WAIT_S = 120.0       # a job_done that has not come by then is lost (resync, core stopped): done(False ...)
WAITING_MAX = 64


class SecurityLink:
    def __init__(self, client, clock=time.monotonic):
        self._client = client
        self._clock = clock
        self._waits = {}            # job id -> (done, name, since)
        self._ready = []            # (done, ok, error, result) to call in the next poll (never inside ask/do)
        self._sub = None
        if client is not None:
            try:
                self._sub = client.subscribe(self._on_event, kinds={'job_done'})
            except Exception as ex:     # a closed client: every call answers NO_CORE
                log_throttled(logger, logging.WARNING, ('sec_link_sub',), f'Security window: no answers: {ex!r}')
                self._client = None

    @property
    def connected(self) -> bool:
        return self._client is not None and self._sub is not None

    def pending(self, name: str) -> bool:
        return any(rec[1] == name for rec in self._waits.values())

    def query_then(self, name: str, done, once: bool = False, **args) -> bool:
        """ a query, asynchronous (KOORDINATION>TESTWACHE-56: a slow query answers with job_done, never at once);
            done(ok, error, result) later in poll(). False if it was refused at once (done gets it too).
            once: not again while the same query still waits for its answer (False, done is not called) """
        if once and self.pending(name):
            return False
        return self._send(name, done, 'query', args)

    def do(self, name: str, done, **args) -> bool:
        """ a command (with result); done(ok, error, result) later in poll() """
        return self._send(name, done, 'call', args)

    def poll(self):
        """ the window's thread: deliver the answers that came, end the lost ones """
        drain = getattr(self._sub, 'drain', None)
        if callable(drain):
            try:
                drain()
            except Exception as ex:
                log_throttled(logger, logging.ERROR, ('sec_link_drain',), f'Security window: answers: {ex!r}')
        now = self._clock()
        for job, (done, name, since) in list(self._waits.items()):
            if now - since > ANSWER_WAIT_S:
                del self._waits[job]
                self._ready.append((done, False, f'{name}: {NO_ANSWER}', None))
        ready, self._ready = self._ready, []
        for done, ok, error, result in ready:
            try:
                done(ok, error, result)
            except Exception as ex:
                logger.exception(f'Security window: answer handler: {ex!r}')
        return bool(ready)

    def close(self):
        if self._sub is not None and self._client is not None:
            try:
                self._client.unsubscribe(self._sub)
            except Exception:       # noqa: closing only
                pass
        self._sub = None
        self._waits.clear()
        self._ready.clear()

    # -- inside
    def _send(self, name: str, done, how: str, args: dict) -> bool:
        if not self.connected:
            self._ready.append((done, False, NO_CORE, None))
            return False
        from core.ui_port.commands import CommandRefused
        from core.ui_port.jobs import JobFailed
        from core.ui_port.queries import QUERIES, QueryTimeout
        try:
            answer = getattr(self._client, how)(name, **args)
        except (CommandRefused, QueryTimeout, JobFailed, RuntimeError, OSError, EOFError) as ex:    # S3.4b point 6
            log_throttled(logger, logging.WARNING, ('sec_link_refused', name), f'Security window: {name}: {ex}')
            self._ready.append((done, False, f'{name}: {ex}', None))
            return False
        if how == 'query' and not getattr(QUERIES.get(name), 'slow', False):
            self._ready.append((done, True, '', _thaw(answer)))
            return True
        job = int(answer or 0)
        if not job:
            self._ready.append((done, False, f'{name}: {NO_ANSWER}', None))
            return False
        while len(self._waits) >= WAITING_MAX:
            old, (old_done, old_name, _since) = next(iter(self._waits.items()))
            del self._waits[old]
            self._ready.append((old_done, False, f'{old_name}: {NO_ANSWER}', None))
        self._waits[job] = (done, name, self._clock())
        return True

    def _on_event(self, _kind, fields):
        rec = self._waits.pop(fields.get('id'), None)
        if rec is None:
            return
        done, name, _since = rec
        if fields.get('ok'):
            self._ready.append((done, True, '', _thaw(fields.get('result'))))
        else:
            self._ready.append((done, False, str(fields.get('error') or f'{name}: failed'), None))


def _thaw(value):
    from core.ui_port.plain import thaw
    return thaw(value)
