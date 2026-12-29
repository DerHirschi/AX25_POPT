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

R68 (DEV-GUI/berichte/WARTESTELLEN_R67.md #14): a slow query goes over the client's query_async and a command over
its call_async (fern_gui.md 5.1a/5.2b) when the client has them - the ticket comes from the client, the window's
thread waits for no job id (over a network a round trip each). Their done still comes in poll() with the thawed
result or the reason; refused at once or a client without them: the old way over job_done.
"""
import logging
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

NO_CORE = 'no connection to the core'
NO_ANSWER = 'no answer from the core'
ANSWER_WAIT_S = 120.0       # a job_done that has not come by then is lost (resync, core stopped): done(False ...)
WAITING_MAX = 64
# TESTWACHE-140 (R80): the slow security queries of the window - for a core whose login sends no list of the slow
# ones (NetClient.slow_names); a remote GUI loads no core/security module, its QUERIES table does not know them
SLOW_QUERIES = frozenset(('security.window', 'security.cfg', 'security.archive', 'security.stats',
                          'security.port_allow'))


class SecurityLink:
    def __init__(self, client, clock=time.monotonic):
        self._client = client
        self._clock = clock
        self._waits = {}            # job id -> (done, name, since)
        self._ready = []            # (done, ok, error, result) to call in the next poll (never inside ask/do)
        self._sub = None
        self._async = {}            # R68: ticket -> (name, done, since) of a query_async / call_async still open
        self._owner = f'SecurityLink:{id(self)}'
        self.window = None          # core_only: the security window, for the step-up dialog (set by the window)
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
        return any(rec[1] == name for rec in self._waits.values()) or any(r[0] == name for r in self._async.values())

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
        if self._async and self._client is not None:
            try:
                self._client.poll()     # R68: the done of query_async / call_async tickets (they queue in _ready)
            except Exception as ex:     # noqa: BLE001 - a closed client: its tickets end with it
                log_throttled(logger, logging.WARNING, ('sec_link_poll',), f'Security window: answers: {ex!r}')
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
        for ticket, (name, done, since) in list(self._async.items()):
            if now - since > ANSWER_WAIT_S:     # R68: the same bound for a ticket - cancelled, no late done
                del self._async[ticket]
                self._cancel(ticket)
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
        if self._async and self._client is not None:
            try:
                self._client.cancel_owner(self._owner)      # R68: no done after close
            except Exception:       # noqa: closing only
                pass
        self._async.clear()
        self._waits.clear()
        self._ready.clear()

    # -- inside
    def _send(self, name: str, done, how: str, args: dict) -> bool:
        if not self.connected:
            self._ready.append((done, False, NO_CORE, None))
            return False
        from core.ui_port.commands import CommandRefused
        from core.ui_port.jobs import JobFailed
        from core.ui_port.queries import QueryTimeout
        slow = how == 'query' and self._slow(name)
        if (how == 'call' or slow) and self._send_async(name, done, how, args):
            return True
        try:
            answer = getattr(self._client, how)(name, **args)
        except (CommandRefused, QueryTimeout, JobFailed, RuntimeError, OSError, EOFError) as ex:    # S3.4b point 6
            text = f'{name}: {ex}'
            if self._step_up(ex, name, done, how, args, text):
                return True         # core_only: the password again, then the same request (or its refusal)
            log_throttled(logger, logging.WARNING, ('sec_link_refused', name), f'Security window: {name}: {ex}')
            self._ready.append((done, False, text, None))
            return False
        if how == 'query' and not slow:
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

    def _slow(self, name: str) -> bool:
        """ TESTWACHE-140: slow by this process's table, the login's list (ui_access.query_slow, GUI-2-124) or
            SLOW_QUERIES - before, only by the own QUERIES table: in a remote GUI security.window / security.cfg
            came back as a job id taken for the answer, the window said 'Data not readable' """
        from gui.guiMain import ui_access
        return name in SLOW_QUERIES or ui_access.query_slow(self._client, name)

    def _step_up(self, error, name: str, done, how: str, args: dict, text: str) -> bool:
        """ core_only (KOORDINATION>GUI-215): refused with StepUpRequired - the step-up dialog; accepted: the same
            request again, closed without: done gets the refusal. False: not StepUpRequired or no dialog """
        from gui.guiMain import ui_access
        if not ui_access.needs_step_up(error):
            return False
        if self.window is None:
            return False
        return ui_access.ask_step_up(self.window, lambda: self._send(name, done, how, args),
                                     lambda: self._ready.append((done, False, text, None)))

    def _send_async(self, name: str, done, how: str, args: dict) -> bool:
        """ R68: over query_async / call_async; False when the client has none or refused at once (old way) """
        fnc = getattr(self._client, 'query_async' if how == 'query' else 'call_async', None)
        if not callable(fnc):
            return False
        holder = []

        def came(ok, error='', value=None):
            if self._async.pop(holder[0] if holder else 0, None) is None:
                return              # given up already (ANSWER_WAIT_S) or the link closed: no second done
            if ok:
                self._ready.append((done, True, '', _thaw(value)))
            elif not self._step_up(error, name, done, how, args, str(error)):      # over the net: the 403 answer
                self._ready.append((done, False, str(error or f'{name}: failed'), None))
        try:
            ticket = int(fnc(name, dict(args), came, owner=self._owner) or 0)
        except NotImplementedError:
            return False            # the UiClient base: this client has none
        except Exception as ex:     # noqa: BLE001 - refused (no connection, owner): the old way says why
            log_throttled(logger, logging.WARNING, ('sec_link_async', name), f'Security window: {name}: {ex}')
            return False
        if not ticket:
            return False
        holder.append(ticket)
        self._async[ticket] = (name, done, self._clock())
        return True

    def _cancel(self, ticket: int):
        cancel = getattr(self._client, 'cancel', None)
        if callable(cancel):
            try:
                cancel(ticket)
            except Exception:       # noqa: a closed client: its tickets ended with it
                pass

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
