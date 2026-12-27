"""
PRIO 107 step 4 (DEV-Web/berichte/SKIZZE_MQTT_HA.md §4): incoming commands, only while mqtt_cfg.commands is on
(switching it on only at the PoPT computer: core/ui_port/net_admin.OPEN_LOCAL_ONLY, DEV-Core 95dac7170).

Subscribed: <prefix>/cmd/# only (QoS 0). Ways:
- <prefix>/cmd/rule/<name>  -> fire('mqtt', topic) of the rule core; the payload is not read (no new way for data
  into rules). A rule with a radio action needs mqtt_radio_ok (automation/rules.py, F13).
- <prefix>/cmd/notify       -> 'MQTT: <text>' into the monitor of the sysop, at most 200 characters, control and
  bidi characters made visible (SOLL 3); never on the air
- <prefix>/cmd/gpio_out/<pin> with ON / OFF (step 5, only with the group gpio_out on): a job for the GPIO worker
  (mqtt_client/gpio_bridge.py, checks in poptGPIO.mqtt_gate); only pins the last pin list shows as switchable;
  a full worker queue refuses at once (flood); refusals go to security per pin and reason
- everything else -> dropped, mqtt_cmd_denied
Limits: retain dropped (an old command would act after every restart), topic <= 128 characters, payload <= 256
bytes, 10 per second and 120 per minute in all, 1 per second per topic. Dropped commands are counted and go to
the security system once a minute (mqtt_flood / mqtt_cmd_denied with dropped=n, never the topic or the payload).
Pure: no paho, no thread; the clock and the outlets are passed in.
"""
import logging
import re

from cfg.log_helpers import log_throttled

logger = logging.getLogger(__name__)

TOPIC_MAX = 128
PAYLOAD_MAX = 256
NOTIFY_MAX = 200
PER_SECOND = 10
PER_MINUTE = 120
PER_TOPIC_S = 1.0
REPORT_EVERY_S = 60.0
MARK = 'MQTT: '

_RULE_NAME = re.compile(r'^[A-Za-z0-9_-]{1,32}\Z')      # \Z: '$' would let a trailing '\n' through
_PIN = re.compile(r'^[0-9]{1,2}\Z')      # \Z: '$' would let a trailing '\n' through
GPIO_PAYLOADS = {b'ON': True, b'OFF': False}
PIN_REPORTS_MAX = 8             # lines (pin, reason) per minute; the rest only in the sum
_BIDI = frozenset(chr(c) for c in (0x200E, 0x200F, *range(0x202A, 0x202F), *range(0x2066, 0x206A)))

DONE = 'done'
DROP_RETAIN = 'retain'
DROP_SIZE = 'size'
DROP_FLOOD = 'flood'
DROP_DENIED = 'denied'
DROP_BUSY = 'busy'          # the rule core took no more events in this tick


def visible_text(raw: bytes, max_len: int = NOTIFY_MAX) -> str:
    """ one line of plain visible text: like the console's clean_output (ESC as ␛, other control characters and
        bidi controls as \\xNN / \\uNNNN), line breaks as spaces, length limited """
    text = raw.decode('utf-8', 'replace') if isinstance(raw, (bytes, bytearray)) else str(raw or '')
    out = []
    for ch in text.replace('\r\n', '\n'):
        code = ord(ch)
        if ch in '\n\r\t':
            out.append(' ')
        elif code == 0x1B:
            out.append('␛')
        elif code < 0x20 or code == 0x7F or 0x80 <= code <= 0x9F:
            out.append('\\x{:02x}'.format(code))
        elif ch in _BIDI:
            out.append('\\u{:04x}'.format(code))
        else:
            out.append(ch)
    text = ' '.join(''.join(out).split())
    return text if len(text) <= max_len else text[:max_len - 1] + '…'


class CommandGate:
    def __init__(self, prefix: str, clock, fire=None, notify=None, report=None, gpio=None):
        """ fire(kind, key) -> bool (rule core); notify(text); report(kind, detail) (security, no IP: the broker
            is not the source); gpio: a GpioBridge (step 5) or None """
        self._gpio = gpio
        self._pin_denied = {}
        self._cmd = prefix + '/cmd/'
        self._clock = clock
        self._fire = fire
        self._notify = notify
        self._report = report or (lambda kind, detail: None)
        self._second = []
        self._minute = []
        self._last_topic = {}
        self._counts = {DROP_FLOOD: 0, DROP_DENIED: 0}
        self._last_report = clock()
        self.done = 0

    def subscription(self) -> str:
        return self._cmd + '#'

    def _flood(self, topic, now) -> bool:
        self._second = [t for t in self._second if now - t < 1.0]
        self._minute = [t for t in self._minute if now - t < 60.0]
        if len(self._second) >= PER_SECOND or len(self._minute) >= PER_MINUTE:
            return True
        last = self._last_topic.get(topic)
        if last is not None and now - last < PER_TOPIC_S:
            return True
        self._second.append(now)
        self._minute.append(now)
        if len(self._last_topic) > 256:
            self._last_topic = {t: v for t, v in self._last_topic.items() if now - v < PER_TOPIC_S}
        self._last_topic[topic] = now
        return False

    def handle(self, topic, payload, retain=False) -> str:
        """ one incoming message; the result for tests and counters. Never raises. """
        try:
            return self._handle(str(topic or ''), payload if isinstance(payload, (bytes, bytearray)) else
                                str(payload or '').encode('utf-8', 'replace'), bool(retain))
        except Exception as exc:       # noqa: BLE001 - a command never stops the link
            log_throttled(logger, logging.ERROR, ('mqtt', 'cmd', type(exc).__name__),
                          'MQTT: command not handled (%s)', type(exc).__name__)
            return DROP_DENIED

    def _drop(self, why: str, kind: str = '') -> str:
        if kind:
            self._counts[kind] += 1
        log_throttled(logger, logging.WARNING, ('mqtt', 'cmd_drop', why), 'MQTT: command dropped (%s)', why)
        return why

    def _handle(self, topic: str, payload: bytes, retain: bool) -> str:
        if retain:
            return self._drop(DROP_RETAIN)
        if len(topic) > TOPIC_MAX or len(payload) > PAYLOAD_MAX:
            return self._drop(DROP_SIZE, DROP_DENIED)
        if not topic.startswith(self._cmd):
            return self._drop(DROP_DENIED, DROP_DENIED)
        if self._flood(topic, self._clock()):
            return self._drop(DROP_FLOOD, DROP_FLOOD)
        rest = topic[len(self._cmd):]
        if rest.startswith('rule/') and _RULE_NAME.match(rest[5:]) and self._fire is not None:
            if not self._fire('mqtt', topic):
                return self._drop(DROP_BUSY, DROP_FLOOD)
            self.done += 1
            return DONE
        if rest.startswith('gpio_out/') and self._gpio is not None:
            return self._gpio_out(rest[9:], payload)
        if rest == 'notify' and self._notify is not None:
            text = visible_text(payload)
            if not text:
                return self._drop(DROP_DENIED, DROP_DENIED)
            self._notify(MARK + text)
            self.done += 1
            return DONE
        return self._drop(DROP_DENIED, DROP_DENIED)

    def _deny_pin(self, pin, reason) -> str:
        key = (pin, reason)
        self._pin_denied[key] = self._pin_denied.get(key, 0) + 1
        return self._drop(DROP_DENIED)                      # counted per pin, not in the sum

    def _gpio_out(self, pin_text: str, payload: bytes) -> str:
        if not _PIN.match(pin_text):
            return self._drop(DROP_DENIED, DROP_DENIED)
        pin = int(pin_text)
        on = GPIO_PAYLOADS.get(bytes(payload))       # exactly ON / OFF as HA sends it: no strip, no case folding
        if on is None:
            return self._deny_pin(pin, 'bad_value')
        item = self._gpio.pin(pin)
        # SECURITY>WEB-62 KANN 2: OFF of an output goes to the gate even when it is not switchable (any more) - the
        # gate decides; ON only for switchable outputs. The gate checks everything again; this only saves the queue.
        if item is None or not item.get('out') or (on and item.get('switchable') is not True):
            return self._deny_pin(pin, 'not_allowed')
        if not self._gpio.submit(pin, on):
            return self._drop(DROP_FLOOD, DROP_FLOOD)        # worker queue full: refused at once, never waits
        self.done += 1
        return DONE

    def _take_gpio_results(self):
        if self._gpio is None:
            return
        for pin, _on, reason in self._gpio.take_results():
            if reason == 'busy':
                self._counts[DROP_FLOOD] += 1
            elif reason != 'ok':
                key = (pin, reason)
                self._pin_denied[key] = self._pin_denied.get(key, 0) + 1

    def count_flood(self, n: int):
        """ messages the adapter dropped before they reached the gate (more than its inbox in one turn) """
        if isinstance(n, int) and n > 0:
            self._counts[DROP_FLOOD] += n
            log_throttled(logger, logging.WARNING, ('mqtt', 'cmd_drop', 'inbox'),
                          'MQTT: %d commands dropped (too many at once)', n)

    def flush(self):
        """ once a minute: the dropped commands to the security system (sums, never topics or payloads) """
        self._take_gpio_results()
        now = self._clock()
        if now - self._last_report < REPORT_EVERY_S:
            return
        self._last_report = now
        if self._counts[DROP_FLOOD]:
            self._report('mqtt_flood', {'dropped': self._counts[DROP_FLOOD], 'limit': PER_MINUTE})
        lines = sorted(self._pin_denied.items())
        rest = self._counts[DROP_DENIED] + sum(n for _key, n in lines[PIN_REPORTS_MAX:])
        if rest:
            self._report('mqtt_cmd_denied', {'dropped': rest})
        for (pin, reason), n in lines[:PIN_REPORTS_MAX]:              # GPIO: one line per pin and reason
            self._report('mqtt_cmd_denied', {'dropped': n, 'pin': pin, 'err': reason})
        self._counts = {DROP_FLOOD: 0, DROP_DENIED: 0}
        self._pin_denied = {}
