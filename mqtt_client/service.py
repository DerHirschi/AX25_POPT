"""
PRIO 107 step 2 (DEV-Web/berichte/ENTWURF_MQTT_S2.md): the MQTT client of PoPT as a service of the core.

    svc = MqttService(POPT_CFG.get_mqtt_cfg, security, call_getter=lambda: own_call)
    svc.start()                 # nothing when off; no thread without paho (state no_paho / paho_old)
    svc.publish('status', '{...}', retain=True)      # queue only, never blocks
    detach = svc.attach(POPT_CFG)   # change listener: reload() on every change of mqtt_cfg
    svc.reload()                # only a flag: the thread rebuilds on a change, lifts the stop after refused logins
    svc.reconnect()             # button 'reconnect'
    svc.status()                # no user, no password
    svc.stop()                  # 'offline', disconnect, join 3 s

Security (SECURITY>WEB-55): register_service('mqtt', proto='tcp_client', port_id=-1, local=(), state='waiting'),
set_service_state('mqtt', state) on every change, report('mqtt', ip, 'mqtt_auth_fail'|'mqtt_tls_fail', ...) with
rc/series/err and host only, count('mqtt', ip, tx=n) per publish; unregister_service('mqtt', -1) at the end.
Thread 'popt-mqtt'. Tk-free, Python 3.8.
"""
import logging
import random
import re
import threading
import time

from cfg.log_helpers import log_throttled, mask_host
from cfg.mqtt_cfg import base_call, effective_prefix, normalize_mqtt_cfg
from mqtt_client import mqtt_link
from mqtt_client.commands import CommandGate
from mqtt_client.gpio_bridge import GpioBridge
from mqtt_client.paho_check import PAHO_OK, paho_state
from mqtt_client.publisher import HaPublisher
from mqtt_client.sent_store import SentStore

logger = logging.getLogger(__name__)

SERVICE = 'mqtt'
STATE_OFF = 'off'
JOIN_S = 3.0
# rule action mqtt_publish (sketch Q4): only <prefix>/rule/<name>, never a free topic; name like a rule variable
RULE_SUB = 'rule/'
RULE_NAME_RE = re.compile(r'^[A-Za-z][A-Za-z0-9_]{0,15}\Z')      # \Z, not '$': no trailing '\n' (WEB-67)
RULE_TEXT_MAX = 64
_CTRL_RE = re.compile(r'[\x00-\x1f\x7f]')
# link state -> client line state of the security schema (connected, waiting, auth_failed, tls_failed)
# connecting is not passed on: the line keeps the state of the last attempt (tls_failed stays an alert while the
# next attempt runs, SECURITY>WEB-57 KANN 1)
_SEC_STATE = {mqtt_link.STATE_CONNECTED: 'connected', mqtt_link.STATE_WAITING: 'waiting',
              mqtt_link.STATE_AUTH_FAILED: 'auth_failed', mqtt_link.STATE_TLS_FAILED: 'tls_failed'}
_RUN_KEYS = ('enabled', 'host', 'port', 'tls', 'tls_ca', 'user', 'mqtt_pass', 'client_id', 'prefix', 'commands')


def _default_adapter(client_id):
    from mqtt_client.paho_adapter import PahoAdapter
    return PahoAdapter(client_id)


def client_id_of(cfg: dict, call='') -> str:
    """ the configured client id, else popt-<base call> (stable: a broker keeps one session per id) """
    own = str((cfg or {}).get('client_id') or '')
    if own:
        return own
    base = ''.join(ch for ch in base_call(call).lower() if ch.isalnum())
    return ('popt-' + base)[:23] if base else 'popt'


def gpio_need(cfg) -> str:
    """ '' no GPIO worker; 'read' gpio_in only; 'switch' gpio_out with commands on (a change rebuilds the link) """
    groups = (cfg or {}).get('entities') or {}
    if groups.get('gpio_out') is True and (cfg or {}).get('commands') is True:
        return 'switch'
    return 'read' if groups.get('gpio_in') is True else ''


def notify_need(cfg) -> bool:
    """ cmd/notify is taken only with commands on and the group notify (Message to the sysop) exactly True
    (SECURITY>KOORDINATION-540 SOLL 7); a change rebuilds the link like gpio_need """
    cfg = cfg or {}
    return cfg.get('commands') is True and (cfg.get('entities') or {}).get('notify') is True


def _rebuild_why(old, new) -> str:
    """ the reason a reload closes the link, for the audit of GPIO times ended (SECURITY>WEB-65) """
    if new.get('enabled') is not True:
        return 'mqtt off'
    if old.get('commands') is True and new.get('commands') is not True:
        return 'commands off'
    if gpio_need(old) == 'switch' and gpio_need(new) != 'switch':
        return 'gpio_out off'
    return 'rebuild'


class MqttService:
    def __init__(self, cfg_getter, security=None, call_getter=None, adapter_factory=None, paho_state_fn=paho_state,
                 clock=time.monotonic, rand=random.random, threaded=True, collect_fn=None, version='',
                 data_dir='', fire_fn=None, notify_fn=None, gpio_fns=None):
        """ collect_fn() -> the values for Home Assistant (mqtt_client/collect.py); data_dir: where
            discovery_sent.json lives ('' = memory only); fire_fn(kind, key) -> bool: the rule core's fire;
            notify_fn(text): the sysop's monitor (both only with mqtt_cfg.commands on); gpio_fns: (pins_fn, set_fn
            [, release_fn]) of poptGPIO.mqtt_gate (gpio_bridge.core_gate), used by the worker 'popt-mqtt-gpio' only
            while MQTT runs with a GPIO group on; release_fn ends the running MQTT times when a switching bridge
            stops (SOLL 4) """
        self._gpio_fns = gpio_fns
        self._gpio = None
        self._fire = fire_fn
        self._notify = notify_fn
        self._cfg_getter = cfg_getter
        self._sec = security
        self._call_getter = call_getter or (lambda: '')
        self._factory = adapter_factory or _default_adapter
        self._paho_state = paho_state_fn
        self._clock = clock
        self._rand = rand
        self._threaded = threaded
        self._lock = threading.Lock()
        # SECURITY>KOORDINATION-540 K6: building and closing the link (link, publisher, GPIO worker) under one lock -
        # a thread still ending after stop() (join budget over) must not close the link a quick start() built
        self._link_lock = threading.RLock()
        self._collect_fn = collect_fn or (lambda: {})
        self._version = version
        self._sent = None
        self._data_dir = data_dir
        self._publisher = None
        self._pub_at = None
        self._cfg = {}
        self._link = None
        self._thread = None
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._reload_flag = False
        self._started = False
        self._state = STATE_OFF
        self._registered = False

    # ------------------------------------------------------------------ security (never raises into MQTT)
    def _sec_call(self, name, *args, **kwargs):
        fnc = getattr(self._sec, name, None) if self._sec is not None else None
        if fnc is None:
            return None
        try:
            return fnc(*args, **kwargs)
        except Exception as exc:       # noqa: BLE001
            log_throttled(logger, logging.WARNING, ('mqtt', 'sec', name, type(exc).__name__),
                          'MQTT: security %s failed (%s)', name, type(exc).__name__)
            return None

    def _register(self):
        try:
            self._sec.register_service(SERVICE, proto='tcp_client', port_id=-1, local=(), state='waiting')
        except TypeError:          # a security without client states (before SECURITY>WEB-55)
            self._sec_call('register_service', SERVICE, proto='tcp_client', port_id=-1, local=())
        except AttributeError:
            return
        except Exception as exc:       # noqa: BLE001
            log_throttled(logger, logging.WARNING, ('mqtt', 'sec', 'register'),
                          'MQTT: security register failed (%s)', type(exc).__name__)
        self._registered = True

    def _unregister(self):
        if self._registered:
            self._registered = False
            self._sec_call('unregister_service', SERVICE, -1)

    def _on_state(self, state, error):
        sec_state = _SEC_STATE.get(state)
        if sec_state:
            self._sec_call('set_service_state', SERVICE, sec_state)

    def _safe_fire(self, kind, key) -> bool:
        if self._fire is None:
            return False
        try:
            return bool(self._fire(kind, key))
        except Exception as exc:       # noqa: BLE001 - no rule core yet / gone: the command is dropped
            log_throttled(logger, logging.WARNING, ('mqtt', 'fire', type(exc).__name__),
                          'MQTT: rule trigger not delivered (%s)', type(exc).__name__)
            return False

    def _safe_notify(self, text):
        if self._notify is None:
            return
        try:
            self._notify(text)
        except Exception as exc:       # noqa: BLE001
            log_throttled(logger, logging.WARNING, ('mqtt', 'notify', type(exc).__name__),
                          'MQTT: message not shown (%s)', type(exc).__name__)

    def _collect(self) -> dict:
        snap = self._collect_fn()
        gpio = self._gpio
        if gpio is not None and isinstance(snap, dict):
            snap = dict(snap, gpio=gpio.snapshot())
        return snap

    def _gpio_audit(self, **detail):
        self._sec_call('audit', SERVICE, 'gpio_set', **detail)

    def _gpio_released(self, outcomes, why):
        """ SOLL 4: one audit line per pin, the fields as DEV-PRP's gpio_release (way, pin, why, outcome) """
        for pin, outcome in outcomes:
            self._sec_call('audit', SERVICE, 'gpio_release', way=SERVICE, pin=pin, why=why, outcome=outcome)

    def _on_event(self, kind, ip, detail):
        self._sec_call('report', SERVICE, ip or '', kind, **detail)

    def _on_sent(self, ip, n):
        self._sec_call('count', SERVICE, ip, tx=int(n))

    # ------------------------------------------------------------------ life cycle
    # A thread 'popt-mqtt' only while there is a link (on, host set, paho 2.1): off, nothing runs (TK-GC1). reload()
    # (the change listener, any writer's thread) only sets a flag and wakes the thread, or starts one when none
    # runs (Thread.start does not block); closing and building the link happen in that thread (DEV-Core CORE-14).
    def _read_cfg(self) -> dict:
        try:
            return normalize_mqtt_cfg(self._cfg_getter())
        except Exception as exc:       # noqa: BLE001 - a broken config is 'off'
            log_throttled(logger, logging.ERROR, ('mqtt', 'cfg'), 'MQTT: config unreadable (%s), off',
                          type(exc).__name__)
            return normalize_mqtt_cfg({})

    def start(self):
        """ never raises; nothing on the network here (the thread connects) """
        with self._lock:
            if self._started:
                return
            self._started = True
            self._stop = threading.Event()
            self._wake = threading.Event()
            self._reload_flag = False
            with self._link_lock:
                if self._link is not None:      # left by a thread that did not end within the join budget
                    self._close_link(why='rebuild')
                self._apply(self._read_cfg())
            if self._link is not None:
                self._spawn()

    def _spawn(self):
        """ under self._lock: the link thread, if threaded and none runs """
        if self._threaded and self._thread is None:
            self._thread = threading.Thread(target=self._run, args=(self._stop, self._wake), name='popt-mqtt',
                                            daemon=True)
            self._thread.start()

    def _apply(self, cfg: dict):
        with self._link_lock:
            self._apply_locked(cfg)

    def _apply_locked(self, cfg: dict):
        """ build the link for cfg (no network); the old one must be closed already """
        self._cfg = cfg
        self._link = None
        if not cfg.get('enabled') or not cfg.get('host'):
            self._state = STATE_OFF
            return
        state = self._paho_state()
        if state != PAHO_OK:
            self._state = state
            logger.warning('MQTT: on, but %s - not started', state)
            return
        call = self._call_getter()
        prefix = effective_prefix(cfg, call)
        gate = None
        if gpio_need(cfg) and self._gpio_fns is not None:
            # SOLL 4: only a switching bridge ends the running MQTT times when it stops
            release = self._gpio_fns[2] if gpio_need(cfg) == 'switch' and len(self._gpio_fns) > 2 else None
            self._gpio = GpioBridge(self._gpio_fns[0], self._gpio_fns[1], audit=self._gpio_audit, release_fn=release,
                                    on_release=self._gpio_released,
                                    clock=self._clock, threaded=self._threaded)
            self._gpio.start()
        switch = self._gpio if gpio_need(cfg) == 'switch' else None
        if cfg.get('commands') is True:
            gate = CommandGate(prefix, self._clock, fire=self._safe_fire,
                               notify=self._safe_notify if notify_need(cfg) else None,
                               report=lambda kind, detail: self._on_event(kind, '', detail), gpio=switch)
        self._link = mqtt_link.MqttLink(cfg, prefix, client_id_of(cfg, call), self._factory,
                                        self._clock, self._rand, on_event=self._on_event, on_state=self._on_state,
                                        on_sent=self._on_sent, commands=gate)
        if self._sent is None:
            self._sent = SentStore(self._data_dir)
        self._publisher = HaPublisher(cfg, call, self._version, self._collect, self._sent, self._link.broker,
                                      self._clock)
        self._pub_at = None
        self._state = ''
        self._register()

    def _close_link(self, clear=False, why='stop'):
        with self._link_lock:
            self._close_link_locked(clear, why)

    def _close_link_locked(self, clear=False, why='stop'):
        """ clear: MQTT is switched off - the discovery entities go from Home Assistant first; why: for the
            audit of the GPIO times ended ('stop', 'mqtt off', 'commands off', 'gpio_out off', 'rebuild') """
        link, self._link = self._link, None
        publisher, self._publisher = self._publisher, None
        gpio, self._gpio = self._gpio, None
        if gpio is not None:
            gpio.stop(why=why)          # SECURITY>KOORDINATION-540 SOLL 4: running MQTT times end (audited)
        if link is not None:
            last = ()
            if clear and publisher is not None and link.state == mqtt_link.STATE_CONNECTED:
                last = publisher.clear_all()
            link.close(last)
        self._unregister()
        self._state = STATE_OFF

    def _do_reload(self):
        """ in the link thread (or run_once): a change of a connection key rebuilds, any reload lifts a stop """
        with self._link_lock:
            self._do_reload_locked()

    def _do_reload_locked(self):
        self._reload_flag = False
        cfg = self._read_cfg()
        same = all(cfg.get(k) == self._cfg.get(k) for k in _RUN_KEYS) and gpio_need(cfg) == gpio_need(self._cfg) \
            and notify_need(cfg) == notify_need(self._cfg)
        if same:
            self._cfg = cfg
            if self._link is not None:
                self._link.reset_halt()
            if self._publisher is not None:
                self._publisher.set_cfg(cfg)        # groups, discovery, interval: the next tick takes them
            return
        self._close_link(clear=not cfg.get('enabled'), why=_rebuild_why(self._cfg, cfg))
        self._apply(cfg)

    def _turn(self) -> float:
        if self._reload_flag:
            self._do_reload()
        link = self._link
        if link is None:
            return None
        delay = link.step()
        if link.state == mqtt_link.STATE_CONNECTED and self._publisher is not None:
            self._publish_ha(link)
        return delay

    def _publish_ha(self, link):
        try:
            if link.connected_at != self._pub_at:
                self._pub_at = link.connected_at
                msgs = self._publisher.on_connected()
            else:
                msgs = self._publisher.tick()
        except Exception as exc:       # noqa: BLE001 - Home Assistant data never stops the link
            log_throttled(logger, logging.ERROR, ('mqtt', 'ha', type(exc).__name__),
                          'MQTT: Home Assistant values not built (%s)', type(exc).__name__)
            return
        for topic, payload, qos, retain in msgs:
            link.publish_topic(topic, payload, retain=retain, qos=qos)

    def _run(self, stop, wake):
        try:
            while not stop.is_set():
                try:
                    delay = self._turn()
                except Exception as exc:       # noqa: BLE001 - the thread must not die
                    log_throttled(logger, logging.ERROR, ('mqtt', 'run', type(exc).__name__),
                                  'MQTT: internal error %s', type(exc).__name__)
                    delay = mqtt_link.IDLE_S
                if delay is None:           # no link (switched off, no paho): the thread ends
                    with self._lock:
                        if self._reload_flag or stop.is_set():
                            continue
                        if self._thread is threading.current_thread():
                            self._thread = None
                    return
                if delay > 0:
                    wake.wait(delay)
                    wake.clear()
        finally:
            try:
                with self._link_lock:
                    if stop is self._stop:      # K6: not restarted meanwhile - else the link is the new one
                        self._close_link()
            except Exception as exc:       # noqa: BLE001 - the thread ends anyway; the LWT says offline
                log_throttled(logger, logging.WARNING, ('mqtt', 'end', type(exc).__name__),
                              'MQTT: link not closed cleanly at the end (%s)', type(exc).__name__)

    def run_once(self):
        """ without a thread (threaded=False, tests): one turn; the sleep the thread would take (None = until woken) """
        return self._turn()

    def stop(self, timeout: float = JOIN_S):
        """ 'offline', disconnect, unregister; join with a time budget. Never raises. """
        with self._lock:
            if not self._started:
                return
            self._started = False
            thread, self._thread = self._thread, None
            self._stop.set()
            self._wake.set()
        if thread is not None:
            thread.join(timeout)
            if thread.is_alive():
                log_throttled(logger, logging.WARNING, ('mqtt', 'join'), 'MQTT: thread did not end within %d s',
                              timeout)
        else:
            self._close_link()

    def reload(self):
        """ after a change of mqtt_cfg: only a flag (and a thread start when none runs); the thread does the work """
        with self._lock:
            self._reload_flag = True
            self._wake.set()
            if self._started:
                self._spawn()

    def reconnect(self):
        """ button 'reconnect': lifts the stop after refused logins, tries at once """
        link = self._link
        if link is not None:
            link.reset_halt()
        self._wake.set()

    def attach(self, cfg) -> object:
        """ listen to changes of mqtt_cfg on cfg (POPT_CFG.add_change_listener); returns detach() """
        add = getattr(cfg, 'add_change_listener', None)
        if not callable(add):
            return lambda: None

        def listener(area, _version):
            if area == 'mqtt_cfg':
                self.reload()
        add(listener)

        def detach():
            remove = getattr(cfg, 'remove_change_listener', None)
            if callable(remove):
                remove(listener)
        return detach

    # ------------------------------------------------------------------ for the core
    def publish(self, sub: str, payload, retain: bool = False, qos: int = 0) -> bool:
        link = self._link
        if link is None:
            return False
        link.publish(sub, payload, retain=retain, qos=qos)
        return True

    def publish_rule(self, name, text) -> bool:
        """ rule action mqtt_publish: text (retained) to <prefix>/rule/<name>; False while MQTT does not run or
        for a name or text it does not take (a free topic never: the name is one level of [A-Za-z0-9_]) """
        if not isinstance(name, str) or not RULE_NAME_RE.match(name):
            return False
        if not isinstance(text, str) or len(text) > RULE_TEXT_MAX or _CTRL_RE.search(text):
            return False
        return self.publish(RULE_SUB + name, text, retain=True)

    def status(self) -> dict:
        link = self._link
        if link is None:
            return {'state': self._state or STATE_OFF, 'broker': mask_host(self._cfg.get('host')) if self._cfg else '',
                    'since': 0.0, 'next_try': 0.0, 'sent': 0, 'dropped': 0, 'queued': 0, 'last_error': ''}
        return {'state': link.state, 'broker': link.broker, 'since': link.since, 'next_try': link.next_try,
                'sent': link.sent, 'dropped': link.dropped, 'queued': link.queued(), 'last_error': link.last_error}
