"""
Notification hub (Headless S2, user decision H11): events from the core -> targets
(log, Telegram, PR mail to the sysop, GUI popup).

    publish(category, text, detail='', key='')   one event (any thread, never blocks)
    alarm(category, on, text, ...)               alarm state: only the change to "on" is sent

The worker thread (or process() in tests) does the rest:
  * grouping: the first event of (category, key) goes out at once; more of the same
    within window_s are counted and sent as one summary ("... 9 more in 60 s");
  * privacy: by default only the short text, no foreign calls or QSO/mail text
    (detail only with 'details' on, per target);
  * throttling per target (min_gap_s), bounded queues, retries with backoff;
  * port watch: a port that stops (or does not start within PORT_GRACE_S) -> port_down,
    running again -> port_up.

Tk-free, standard library only (Python >= 3.8).
"""
import logging
import re
import threading
import time
from collections import deque

from cfg.log_helpers import log_throttled, mask_host
from cfg.logger_config import logger
from cfg.notify_cfg import normalize_notify_cfg, target_wants, target_details
from core.notify.targets import TargetBusy, TargetRejected, make_target, mask_ips  # noqa: F401  (mask_ips: public)
from core.notify.texts import text as _text

OWN_CALL_EVENTS = ('own_call_suspect', 'own_call_check')     # O2 (core/security), CATEGORIES
STATION_ALARM_REASONS = ('new', 'back', 'rare', 'dx', 'unknown', 'list')   # core/station_alarm (R41), + 'more'

INBOX_MAX     = 500         # events waiting for the worker
OUTBOX_MAX    = 50          # messages waiting per target
MAX_TRIES     = 4           # delivery attempts per message
RETRY_BASE_S  = 30.0        # backoff: 30, 60, 120 s
BUSY_WAIT_S   = (1.0, 3600.0)   # bounds of a wait a target asks for (TargetBusy)
PORT_PROBE_S  = 10.0        # port watch interval
PORT_GRACE_S  = 120.0       # a port that never ran: port_down after this time
TICK_S        = 1.0
MAX_TEXT      = 1000        # characters per message

# Texts can come from the air or the network (e.g. the text of a sysop bell: any byte a remote station sends,
# decoded with the user's encoding). Before a target gets them: no control characters (ESC sequences in a PR
# mail read on a terminal, BEL, NUL), no BiDi overrides (a text that reads differently than it is), no lone
# surrogates (Telegram refuses the JSON, Tk may fail). CR/CRLF become LF, a tab a blank (bug hunt N3).
_CTRL_RE = re.compile('[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]')
_SURROGATE_RE = re.compile('[\ud800-\udfff]')


def clean_text(value) -> str:
    text = str(value if value is not None else '')
    text = text.replace('\r\n', '\n').replace('\r', '\n').replace('\t', ' ')
    return _SURROGATE_RE.sub('\ufffd', _CTRL_RE.sub('', text))


# External targets (Telegram, later BBS mail) never get a plain IP address (review R25 SOLL-1):
# callers give an external detail with mask_host(), and as a second line of defence every IPv4/IPv6
# address left in an external detail is masked as well (mask_ips, core/notify/targets.py). Local
# targets get the detail as it is; the log target masks IPs in its own line (audit N4).


class _Group:
    __slots__ = ('text', 'until', 'extra')

    def __init__(self, text, until):
        self.text  = text
        self.until = until
        self.extra = 0


class _Out:
    __slots__ = ('text', 'tries')

    def __init__(self, text):
        self.text  = text
        self.tries = 0


class PortWatch:
    """ States of the configured ports -> port_down / port_up events """
    def __init__(self, grace_s=PORT_GRACE_S):
        self._grace = grace_s
        self._ports = {}        # port_id: {'running', 'down_since', 'reported'}

    def update(self, now: float, states: dict) -> list:
        """ states: {port_id: running}. Returns [(category, port_id)] """
        events = []
        for port_id in list(self._ports):
            if port_id not in states:
                del self._ports[port_id]            # port removed from the config
        for port_id, running in states.items():
            running = bool(running)
            ent = self._ports.get(port_id)
            if ent is None:
                self._ports[port_id] = {'running': running, 'down_since': None if running else now,
                                        'reported': False}
                continue
            if running:
                if ent['reported']:
                    events.append(('port_up', port_id))
                ent.update(running=True, down_since=None, reported=False)
                continue
            if ent['running']:
                ent.update(running=False, down_since=now)
                events.append(('port_down', port_id))
                ent['reported'] = True
            elif not ent['reported'] and now - ent['down_since'] >= self._grace:
                events.append(('port_down', port_id))
                ent['reported'] = True
        return events


def down_text(seconds: float) -> str:
    """ Outage for the restart message, rounded up: '7 min', '5 h', '3 d' (no time of day) """
    minutes = max(1, int(-(-float(seconds) // 60)))
    if minutes < 120:
        return f'{minutes} min'
    hours = -(-minutes // 60)
    return f'{hours} h' if hours < 48 else f'{-(-hours // 24)} d'


class NotifyHub:
    def __init__(self, get_cfg, lang=lambda: 'EN', station_call=lambda: '', port_probe=None,
                 clock=time.monotonic, target_factory=make_target, status_fnc=None):
        self._get_cfg       = get_cfg
        self._status_fnc    = status_fnc
        self._lang          = lang
        self._station_call  = station_call
        self._port_probe    = port_probe
        self._clock         = clock
        self._make_target   = target_factory
        self._lock          = threading.Lock()
        self._inbox         = deque()
        self._wake          = threading.Event()
        self._stop          = threading.Event()
        self._thread        = None
        self._groups        = {}
        self._alarms        = {}
        self._targets       = {}    # name: (cfg, target)
        self._outbox        = {}    # name: deque(_Out)
        self._next_send     = {}    # name: time
        self._problems      = {}    # name: last problem text (logged once)
        self._ports         = PortWatch()
        self._next_probe    = 0.0
        self._jobs          = []    # periodic jobs, ticked from the worker (status report, PRIO 54)
        self._cfg           = normalize_notify_cfg(None)
        self.dropped        = 0
        self.sent           = 0
        self.failed         = 0

    # ---------------------------------------------------------------- input (any thread)
    def cfg(self) -> dict:
        try:
            return normalize_notify_cfg(self._get_cfg())
        except Exception as ex:
            logger.debug(f"Notify: config: {ex}")
            return normalize_notify_cfg(None)

    def wanted(self, category: str, cfg=None) -> bool:
        cfg = cfg or self._cfg
        if not cfg.get('enabled'):
            return False
        return any(target_wants(cfg, name, category) for name in cfg.get('targets', {}))

    def publish(self, category: str, text: str, detail: str = '', key: str = '', detail_ext=None) -> bool:
        """ True = queued. Cheap: callers are port, CLI and GUI threads.
            detail_ext: the detail for external targets (e.g. with mask_host); None = detail.
            IP addresses still in it are masked anyway (mask_ips) """
        if not self.wanted(category):
            return False
        with self._lock:
            if len(self._inbox) >= INBOX_MAX:
                self._inbox.popleft()
                self.dropped += 1
            ext = detail if detail_ext is None else detail_ext
            self._inbox.append((category, clean_text(text)[:MAX_TEXT], clean_text(detail or '')[:MAX_TEXT],
                                str(key), clean_text(ext or '')[:MAX_TEXT]))
        self._wake.set()
        return True

    def alarm(self, category: str, on: bool, text: str, detail: str = '', key: str = '', detail_ext=None) -> bool:
        """ Alarm states are set again and again (e.g. every new mail): send only off -> on """
        akey = (category, key)
        with self._lock:
            was = self._alarms.get(akey, False)
            self._alarms[akey] = bool(on)
        if on and not was:
            return self.publish(category, text, detail, key, detail_ext)
        return False

    def on_security_alert(self, alert: dict):
        """ core/security engine.add_alert_callback() """
        lang = self._lang()
        rule = str(alert.get('rule', ''))
        service = str(alert.get('service', ''))
        ip = str(alert.get('ip', ''))
        reason = alert.get('reason', '')
        self.publish('security', _text('security', lang, rule=rule, service=service), f"{ip}: {reason}",
                     key=f'{rule}/{service}', detail_ext=f"{mask_host(ip)}: {reason}")

    def on_own_call(self, event: dict):
        """ core/security engine.add_own_call_callback() (O2): own call heard from a foreign way. Already
            throttled by the engine (one notice per call and way, then at most once a day). The own call
            and the port go into the text; hop (may be a foreign call) and path (AXIP masked by the
            engine) only into the detail, sent only with 'details' on. """
        if not isinstance(event, dict):
            return
        category = str(event.get('event', ''))
        if category not in OWN_CALL_EVENTS:
            return
        call = str(event.get('call', ''))[:12]
        port = str(event.get('port', ''))[:6]
        n = event.get('n', '')
        n = n if isinstance(n, int) and not isinstance(n, bool) and n > 0 else 1
        hop = str(event.get('hop', ''))[:12]
        path = str(event.get('path', ''))[:60]
        detail = f"hop {hop}, path {path}"
        self.publish(category, _text(category, self._lang(), call=call, port=port, n=n), detail,
                     key=f'{category}/{call}/{path}')

    restart_down_s = None           # R42 H1: seconds since the last heartbeat of a crashed run (create_notify)
    station_alarm_on = False        # True once create_notify subscribed on_station_alarm at the MH (R41 D7)

    def on_station_alarm(self, event: dict):
        """ MH add_station_alarm_listener (R41 D7, doc/specs/station_alarm.txt section 5): one alarm or the
            hourly 'more' of its flood brake. Runs in the tasker thread, maybe under the MH lock: publish() only
            queues. Per-call limit and flood brake are applied by the alarm already. Reason and port go into the
            text; call, distance and days only into the detail (sent only with 'details' on). """
        if not isinstance(event, dict) or event.get('event') != 'station_alarm':
            return
        lang = self._lang()
        reason = str(event.get('reason', ''))
        if reason == 'more':
            n = event.get('more')
            n = n if isinstance(n, int) and not isinstance(n, bool) and n > 0 else 0
            if n:
                self.publish('station_alarm', _text('station_alarm_more', lang, n=n), '', key='station_alarm/more')
            return
        if reason not in STATION_ALARM_REASONS:
            return
        call = str(event.get('call', ''))[:12]
        base = str(event.get('base', '') or call)[:12]
        parts = [call]
        port = event.get('port')
        port = str(port)[:6] if isinstance(port, int) and not isinstance(port, bool) and port >= 0 else ''
        km = event.get('km')
        if isinstance(km, (int, float)) and not isinstance(km, bool) and km > 0:
            parts.append(f'{km:.0f} km')
        days = event.get('days')
        if isinstance(days, int) and not isinstance(days, bool) and days > 0 and reason in ('back', 'rare'):
            parts.append(f'{days} d')
        pattern = str(event.get('pattern', '') or '')[:20]
        if pattern:
            parts.append(pattern)
        why = _text('sa_' + reason, lang)
        text = (_text('station_alarm_port', lang, reason=why, port=port) if port
                else _text('station_alarm', lang, reason=why))
        self.publish('station_alarm', text, ', '.join(parts), key=f'station_alarm/{base}')

    def status_text(self) -> str:
        """ Answer to /status (Telegram): the headless status line, own call first """
        call = self._station_call()
        try:
            line = self._status_fnc() if self._status_fnc is not None else ''
        except Exception as ex:
            logger.debug(f"Notify: status: {ex}")
            line = ''
        return ' '.join(x for x in (f'PoPT {call}'.strip(), line or 'running') if x)

    def on_security_action(self, rec: dict):
        """ engine.add_action_callback() (DEV-Security, asked for): automatic bans only """
        if rec.get('action') != 'ban' or rec.get('source', 'auto') != 'auto':
            return
        lang = self._lang()
        rule = str(rec.get('rule', ''))
        service = str(rec.get('service', ''))
        host = str(rec.get('key', ''))
        reason = rec.get('reason', '')
        self.publish('security', _text('security_ban', lang, rule=rule, service=service), f"{host}: {reason}",
                     key=f'ban/{rule}/{service}', detail_ext=f"{mask_host(host)}: {reason}")

    def send_test(self) -> bool:
        """ Test message to every enabled target, ignores categories. Only through the facade notify.test
            (core/notify/notify_ui_port.py), which holds the gap between two tests: a second way here (CLI, web)
            moves that gap into this method (SECURITY>CONFIG-44 KANN 1) """
        cfg = self.cfg()
        msg = _text('test', self._lang(), call=self._station_call())
        with self._lock:
            for name, tcfg in cfg.get('targets', {}).items():
                if tcfg.get('enabled'):
                    self._queue_out(name, msg)
        self._wake.set()
        return True

    # ---------------------------------------------------------------- worker
    def start(self):
        self._cfg = self.cfg()
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name='Notify', daemon=True)
        self._thread.start()
        if self.restart_down_s is None:
            text = _text('station_up', self._lang(), call=self._station_call())
        else:                       # R42 H1: the previous run did not end cleanly (uptime journal)
            text = _text('station_restart', self._lang(), call=self._station_call(),
                         down=down_text(self.restart_down_s))
        self.publish('station', text, key='up')

    def stop(self, timeout: float = 3.0):
        """ Sends the stop message and what is queued, for at most timeout seconds """
        if self._thread is None:
            return
        self.publish('station', _text('station_dn', self._lang(), call=self._station_call()), key='down')
        self._stop.set()
        self._wake.set()
        self._thread.join(timeout + 2.0)
        self._thread = None
        for job in list(self._jobs):
            close = getattr(job, 'close', None)
            if callable(close):
                try:
                    close()
                except Exception as ex:     # a broken job must not block the stop
                    logger.debug(f"Notify: close job {job!r}: {ex!r}")
        deadline = self._clock() + max(0.0, timeout)
        self.process(final=True)
        while self._pending() and self._clock() < deadline:
            time.sleep(0.1)
            self.process(final=True)
        self.stop_targets()

    def stop_targets(self):
        """ Closes the targets (e.g. the Telegram poller); also for the console test """
        for _cfg, target in self._targets.values():
            try:
                target.close()
            except Exception as ex:
                logger.debug(f"Notify: close {target.name}: {ex}")
        self._targets = {}

    def _run(self):
        while not self._stop.is_set():
            try:
                self.process()
            except Exception as ex:     # a lasting fault must not write one ERROR a second (audit N5)
                log_throttled(logger, logging.ERROR, ('notify', 'worker'), f"Notify: worker: {ex!r}", exc_info=True)
            self._wake.wait(TICK_S)
            self._wake.clear()

    def _pending(self) -> bool:
        return any(self._outbox.values()) or bool(self._inbox)

    def process(self, now=None, final=False):
        """ One worker step (also for tests with a fake clock) """
        now = self._clock() if now is None else now
        self._cfg = cfg = self.cfg()
        self._sync_targets(cfg)
        if self._port_probe is not None and now >= self._next_probe and not final:
            self._next_probe = now + PORT_PROBE_S
            self._probe_ports(now)
        if not final:
            self._tick_jobs()
        with self._lock:
            events = list(self._inbox)
            self._inbox.clear()
        window = cfg.get('window_s', 60)
        for category, txt, detail, key, detail_ext in events:
            gkey = (category, key)
            grp = self._groups.get(gkey)
            if grp is not None and now < grp.until:
                grp.extra += 1
                continue
            if grp is not None:
                self._flush_group(grp, window, category)
            self._groups[gkey] = _Group(txt, now + window)
            self._emit(category, txt, detail, cfg, detail_ext)
        for gkey, grp in list(self._groups.items()):
            if now >= grp.until or final:
                self._flush_group(grp, window, gkey[0])
                del self._groups[gkey]
        self._deliver(now, final)

    def add_job(self, job):
        """ job.tick() is called on every worker step; it must be cheap and decide itself when to work """
        self._jobs.append(job)

    def _tick_jobs(self):
        for job in list(self._jobs):
            try:
                job.tick()
            except Exception as ex:     # a broken job must not stop the notifications
                log_throttled(logger, logging.ERROR, ('notify', 'job'), f"Notify: job {job!r}: {ex!r}")

    def _flush_group(self, grp, window, category=None):
        if grp.extra and category is not None:
            self._emit(category, _text('more', self._lang(), text=grp.text, n=grp.extra, s=int(window)), '',
                       self._cfg)
        grp.extra = 0

    def _is_local(self, name) -> bool:
        """ Only targets that say so (log) are local; unknown = external """
        entry = self._targets.get(name)
        return bool(entry is not None and getattr(entry[1], 'local', False))

    def _emit(self, category, txt, detail, cfg, detail_ext=None):
        with self._lock:
            for name in cfg.get('targets', {}):
                if not target_wants(cfg, name, category):
                    continue
                entry = self._targets.get(name)
                if entry is not None and category in getattr(entry[1], 'skip_categories', ()):
                    continue            # e.g. no PR mail about new mail (no loop)
                body = txt
                if detail and target_details(cfg, name):
                    if self._is_local(name):
                        body = f"{txt}\n{detail}"
                    else:
                        ext = mask_ips(detail if detail_ext is None else detail_ext)
                        body = f"{txt}\n{ext}" if ext else txt
                self._queue_out(name, body)

    def _queue_out(self, name, body):
        box = self._outbox.setdefault(name, deque())
        if len(box) >= OUTBOX_MAX:
            self._given_up(name, box.popleft())
            self.dropped += 1
            log_throttled(logger, logging.WARNING, ('notify', 'outbox_full', name),
                          f"Notify: target {name}: {OUTBOX_MAX} messages waiting, the oldest dropped "
                          f"({self.dropped} in all)")
        box.append(_Out(body[:MAX_TEXT]))

    def _sync_targets(self, cfg):
        """ (Re)create targets whose config changed; drop removed ones """
        tcfgs = cfg.get('targets', {})
        for name in list(self._targets):
            if name not in tcfgs or not tcfgs[name].get('enabled'):
                self._targets.pop(name)[1].close()
                self._outbox.pop(name, None)
        for name, tcfg in tcfgs.items():
            if not tcfg.get('enabled'):
                continue
            old = self._targets.get(name)
            if old is not None and old[0] == tcfg:
                continue
            if old is not None:
                old[1].close()
            target = self._make_target(name, tcfg)
            if target is None:
                self._log_problem(name, 'unknown target type')
                self._targets.pop(name, None)
                continue
            self._targets[name] = (dict(tcfg), target)
            attach = getattr(target, 'attach', None)
            if attach is not None and self._thread is not None:
                try:
                    attach(self)        # e.g. Telegram /status poller: only in the running hub
                except Exception as ex:
                    logger.warning(f"Notify: target {name}: {ex}")

    def _log_problem(self, name, problem):
        if self._problems.get(name) != problem:
            self._problems[name] = problem
            if problem:
                entry = self._targets.get(name)
                waits = problem in getattr(entry[1] if entry else None, 'waiting_problems', ())
                # a problem the target only waits out (the BBS not up yet): its messages stay in the outbox
                logger.log(logging.INFO if waits else logging.WARNING, f"Notify: target {name}: {problem}"
                           + (' - messages wait' if waits else ''))

    def _deliver(self, now, final=False):
        for name, box in list(self._outbox.items()):
            entry = self._targets.get(name)
            if entry is None:
                continue
            target = entry[1]
            while box:
                if now < self._next_send.get(name, 0.0) and not final:
                    break
                problem = target.problem()
                self._log_problem(name, problem)
                if problem or not self._send_one(name, target, box, now):
                    break
                if target.min_gap_s > 0 and not final:
                    break               # throttled: the next one in a later tick

    def _send_one(self, name, target, box, now) -> bool:
        """ True = delivered """
        out = box[0]
        try:
            ok = bool(target.send(out.text))
        except TargetBusy as ex:
            # the service can't take it now (rate limit, outage): keep it, no attempt used up
            wait = min(max(ex.wait, BUSY_WAIT_S[0]), BUSY_WAIT_S[1])
            self._next_send[name] = now + wait
            log_throttled(logger, logging.INFO, ('notify', 'busy', name),
                          f"Notify: target {name}: {ex.reason}, {len(box)} waiting, next try in {int(wait)} s")
            return False
        except TargetRejected as ex:
            # refused for good: retrying the same text gives the same answer
            self._given_up(name, box.popleft(), target)
            self.failed += 1
            self._next_send[name] = now + target.min_gap_s
            log_throttled(logger, logging.WARNING, ('notify', 'rejected', name),
                          f"Notify: target {name}: message refused ({ex.reason}), dropped ({self.failed} in all)")
            return False
        except Exception as ex:
            logger.debug(f"Notify: {name}: {ex!r}")
            ok = False
        if ok:
            box.popleft()
            self.sent += 1
            self._next_send[name] = now + target.min_gap_s
            return True
        out.tries += 1
        if out.tries >= MAX_TRIES:
            self._given_up(name, box.popleft(), target)
            self.failed += 1
            log_throttled(logger, logging.WARNING, ('notify', 'dropped', name),      # audit N2
                          f"Notify: target {name}: message dropped after {MAX_TRIES} attempts ({self.failed} in all)")
        self._next_send[name] = now + RETRY_BASE_S * (2 ** max(0, out.tries - 1))
        return False

    def _given_up(self, name, out, target=None):
        """ tell the target a message is dropped, so retry state (Telegram: chats that have it) does not
        suppress a later message with the same text (spec finding S15) """
        if target is None:
            entry = self._targets.get(name)          # (cfg, target)
            target = entry[1] if entry else None
        if target is None:
            return
        try:
            target.dropped(out.text)
        except Exception as ex:     # a target hook never stops the hub; the drop itself is logged by the caller
            logger.debug(f"Notify: {name}: dropped(): {ex!r}")

    def _probe_ports(self, now):
        try:
            states = self._port_probe()
        except Exception as ex:
            logger.debug(f"Notify: port probe: {ex}")
            return
        lang = self._lang()
        for category, port_id in self._ports.update(now, states or {}):
            self.publish(category, _text(category, lang, port=port_id), key=str(port_id))

    def status(self) -> dict:
        with self._lock:
            queued = sum(len(b) for b in self._outbox.values())
        return {'enabled': bool(self._cfg.get('enabled')), 'targets': sorted(self._targets),
                'queued': queued, 'sent': self.sent, 'failed': self.failed, 'dropped': self.dropped,
                'problems': {n: p for n, p in self._problems.items() if p}}
