"""
PRIO 107 step 2 (DEV-Web/berichte/ENTWURF_MQTT_S2.md §2): the connection as a state machine, without a thread and
without a clock of its own. mqtt_client/service.py runs step() in its thread; the tests call step() with a fixed
clock and FakeMqtt.

- backoff 2 -> 4 -> ... -> 300 s, +-20 % random; back to 2 s after a connection that held 60 s
- login refused (CONNACK 4/5): 300 s and the event mqtt_auth_fail; after 3 in a row the link stops (auth_failed)
  until reset_halt() (button 'reconnect' or a changed config): some brokers lock the user otherwise
- TLS failed: the event mqtt_tls_fail, at least 60 s, no stop (a renewed certificate works again by itself)
- LWT <prefix>/availability = offline (retain, QoS 1); 'online' after CONNACK; 'offline' before a clean end
- out queue of 256: the oldest goes, 'dropped' counts, the log says so at most once a minute
No user, password, topic payload or exception text in logs, events or the status.
"""
import collections
import logging
import threading

from cfg.log_helpers import log_throttled, mask_host
from mqtt_client.paho_adapter import RES_AUTH, RES_CONNECTED, RES_TLS

logger = logging.getLogger(__name__)

STATE_CONNECTING = 'connecting'
STATE_CONNECTED = 'connected'
STATE_WAITING = 'waiting'
STATE_AUTH_FAILED = 'auth_failed'
STATE_TLS_FAILED = 'tls_failed'     # stays through the next attempt until another result (TESTWACHE, R72)

BACKOFF_MIN = 2.0
BACKOFF_MAX = 300.0
BACKOFF_JITTER = 0.2
HELD_RESET_S = 60.0
AUTH_WAIT_S = 300.0
AUTH_STOP_AFTER = 3
TLS_WAIT_MIN_S = 60.0
QUEUE_MAX = 256
LOOP_TIMEOUT = 0.2
IDLE_S = 1.0
AVAILABILITY = 'availability'


class MqttLink:
    def __init__(self, cfg: dict, prefix: str, client_id: str, adapter_factory, clock, rand,
                 on_event=None, on_state=None, on_sent=None, commands=None):
        """ cfg: normalized mqtt_cfg; on_event(kind, ip, detail); on_state(state, last_error); on_sent(ip, n);
            commands: a mqtt_client.commands.CommandGate (only with mqtt_cfg.commands on), else nothing is
            subscribed """
        self._cfg = dict(cfg)
        self._prefix = prefix
        self._client_id = client_id
        self._factory = adapter_factory
        self._clock = clock
        self._rand = rand
        self._on_event = on_event or (lambda *a: None)
        self._on_state = on_state or (lambda *a: None)
        self._on_sent = on_sent or (lambda *a: None)
        self._commands = commands
        self._adapter = None
        self._queue = collections.deque()
        self._qlock = threading.Lock()
        self._halt_reset = False
        self.state = STATE_WAITING
        self.last_error = ''
        self.since = clock()
        self.next_try = clock()
        self.backoff = BACKOFF_MIN
        self.auth_fails = 0
        self.connected_at = 0.0
        self.peer = ''
        self.sent = 0
        self.dropped = 0
        self.broker = mask_host(cfg.get('host'))

    # ------------------------------------------------------------------ outside threads
    def topic(self, sub: str) -> str:
        return '{}/{}'.format(self._prefix, sub)

    def publish(self, sub: str, payload, retain: bool = False, qos: int = 0):
        """ queue only, never blocks on the network """
        self.publish_topic(self.topic(sub), payload, retain=retain, qos=qos)

    def publish_topic(self, topic: str, payload, retain: bool = False, qos: int = 0):
        """ a full topic (discovery: <discovery_prefix>/...); queue only """
        with self._qlock:
            if len(self._queue) >= QUEUE_MAX:
                self._queue.popleft()
                self.dropped += 1
                log_throttled(logger, logging.WARNING, ('mqtt', 'queue_full'),
                              'MQTT: out queue full, oldest message dropped (%d in all)', self.dropped)
            self._queue.append((topic, payload, qos, bool(retain)))

    def reset_halt(self):
        """ button 'reconnect' / changed config: the next step() tries at once, the auth series starts again """
        self._halt_reset = True

    def queued(self) -> int:
        return len(self._queue)

    # ------------------------------------------------------------------ the link thread
    def _set_state(self, state: str, error: str = ''):
        if state != self.state or error != self.last_error:
            self.state, self.last_error, self.since = state, error, self._clock()
            self._on_state(state, error)

    def _wait(self, seconds: float):
        self.next_try = self._clock() + seconds

    def _next_backoff(self) -> float:
        base = self.backoff
        self.backoff = min(BACKOFF_MAX, base * 2)
        return base * (1.0 + BACKOFF_JITTER * (2.0 * self._rand() - 1.0))

    def step(self) -> float:
        """ one turn of the thread; returns how long the thread may sleep. Never raises. """
        try:
            return self._step()
        except Exception as exc:       # noqa: BLE001 - the link thread must not die
            log_throttled(logger, logging.ERROR, ('mqtt', 'step', type(exc).__name__),
                          'MQTT: internal error %s, reconnecting', type(exc).__name__)
            self._drop_adapter()
            self._set_state(STATE_WAITING, 'internal')
            self._wait(self._next_backoff())
            return IDLE_S

    def _step(self) -> float:
        if self._halt_reset:
            self._halt_reset = False
            self.auth_fails = 0
            self.backoff = BACKOFF_MIN
            if self.state != STATE_CONNECTED:
                if self.state != STATE_TLS_FAILED:     # tls_failed stays until the next result
                    self._set_state(STATE_WAITING, '')
                self.next_try = self._clock()
        if self.state == STATE_AUTH_FAILED:
            return IDLE_S
        if self.state == STATE_CONNECTED:
            return self._connected_step()
        now = self._clock()
        if now < self.next_try:
            return min(IDLE_S, self.next_try - now)
        self._connect()
        return 0.0 if self.state == STATE_CONNECTED else IDLE_S

    def _connect(self):
        cfg = self._cfg
        if self.state != STATE_TLS_FAILED:             # after a TLS error the state stays during the attempt
            self._set_state(STATE_CONNECTING, self.last_error)
        # S6 (SECURITY>WEB-55): no is_banned/allow_tx before connecting. The broker is the target the sysop chose,
        # the engine never bans it (mqtt rules are warn only); a manual ban of its address is the sysop's matter.
        adapter = self._factory(self._client_id)
        result, code = adapter.connect(cfg.get('host'), cfg.get('port'), cfg.get('tls'), cfg.get('tls_ca'),
                                       cfg.get('user'), cfg.get('mqtt_pass'), self.topic(AVAILABILITY),
                                       clock=self._clock)
        self.peer = adapter.peer_ip() or ''
        if result == RES_CONNECTED:
            # SECURITY>KOORDINATION-540 K7: with commands on, a refused subscription is no connection - the link
            # tries again after the backoff instead of showing 'connected' while no command can arrive
            if self._commands is not None and not adapter.subscribe(self._commands.subscription()):
                adapter.disconnect()
                delay = self._next_backoff()
                log_throttled(logger, logging.WARNING, ('mqtt', 'subscribe'),
                              'MQTT: %s took no subscription for the commands, next try in %d s', self.broker, delay)
                self._set_state(STATE_WAITING, 'subscribe')
                self._wait(delay)
                return
            self._adapter = adapter
            self.auth_fails = 0
            self.connected_at = self._clock()
            self._set_state(STATE_CONNECTED, '')
            adapter.publish(self.topic(AVAILABILITY), 'online', qos=1, retain=True)
            logger.info('MQTT: connected to %s', self.broker)
            return
        adapter.disconnect()
        if result == RES_AUTH:
            self.auth_fails += 1
            self._on_event('mqtt_auth_fail', self.peer,
                           {'rc': int(code), 'series': self.auth_fails, 'host': self.broker})
            if self.auth_fails >= AUTH_STOP_AFTER:
                logger.warning('MQTT: login refused by %s %d times, stopped until reconnect', self.broker,
                               self.auth_fails)
                self._set_state(STATE_AUTH_FAILED, 'auth')
                return
            logger.warning('MQTT: login refused by %s (%d/%d), next try in %d s', self.broker, self.auth_fails,
                           AUTH_STOP_AFTER, AUTH_WAIT_S)
            self._set_state(STATE_WAITING, 'auth')
            self._wait(AUTH_WAIT_S)
            return
        if result == RES_TLS:
            self._on_event('mqtt_tls_fail', self.peer, {'err': str(code)[:32], 'host': self.broker})
            delay = max(TLS_WAIT_MIN_S, self._next_backoff())
            log_throttled(logger, logging.WARNING, ('mqtt', 'tls'), 'MQTT: TLS with %s failed (%s), next try in %d s',
                          self.broker, str(code)[:32], delay)
            self._set_state(STATE_TLS_FAILED, 'tls')
            self._wait(delay)
            return
        delay = self._next_backoff()
        log_throttled(logger, logging.INFO, ('mqtt', 'net'), 'MQTT: no connection to %s (%s), next try in %d s',
                      self.broker, result, delay)
        self._set_state(STATE_WAITING, result)
        self._wait(delay)

    def _connected_step(self) -> float:
        adapter = self._adapter
        if not adapter.loop(LOOP_TIMEOUT):
            held = self._clock() - self.connected_at
            if held >= HELD_RESET_S:
                self.backoff = BACKOFF_MIN
            self._drop_adapter()
            delay = self._next_backoff()
            log_throttled(logger, logging.INFO, ('mqtt', 'lost'), 'MQTT: connection to %s lost, next try in %d s',
                          self.broker, delay)
            self._set_state(STATE_WAITING, 'net')
            self._wait(delay)
            return IDLE_S
        if self._commands is not None:
            for topic, payload, retain in adapter.messages():
                self._commands.handle(topic, payload, retain)
            take = getattr(adapter, 'take_dropped', None)
            if callable(take):
                self._commands.count_flood(take())
            self._commands.flush()
        self._flush()
        return 0.0

    def _flush(self):
        while True:
            with self._qlock:
                if not self._queue:
                    return
                topic, payload, qos, retain = self._queue.popleft()
            if self._adapter.publish(topic, payload, qos=qos, retain=retain):
                self.sent += 1
                if self.peer:
                    self._on_sent(self.peer, len(payload) if isinstance(payload, (bytes, str)) else 0)

    def _drop_adapter(self):
        adapter, self._adapter = self._adapter, None
        if adapter is not None:
            adapter.disconnect()

    def close(self, last=()):
        """ clean end: the messages `last` (topic, payload, qos, retain: the discovery clean-up when MQTT is
            switched off), then 'offline' (retain) before disconnecting. Never raises. """
        adapter = self._adapter
        try:
            if adapter is not None and self.state == STATE_CONNECTED:
                for topic, payload, qos, retain in last:
                    adapter.publish(topic, payload, qos=qos, retain=retain)
                adapter.publish(self.topic(AVAILABILITY), 'offline', qos=1, retain=True)
        except Exception as exc:       # noqa: BLE001 - the end goes on; the LWT says offline anyway
            log_throttled(logger, logging.WARNING, ('mqtt', 'close', type(exc).__name__),
                          'MQTT: last messages not sent on closing (%s)', type(exc).__name__)
        self._drop_adapter()
