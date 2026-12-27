"""
PRIO 107 step 2 (DEV-Web/berichte/ENTWURF_MQTT_S2.md §1): the only place that imports paho.mqtt.client.

paho-mqtt 2.1 with CallbackAPIVersion.VERSION2 only (mqtt_client/paho_check.py decides beforehand). The adapter
answers in PoPT's own words so that mqtt_client/mqtt_link.py never sees paho and the tests replace the adapter
(FakeMqtt) on computers without paho:

    connect(...) -> (RES_CONNECTED, 0) | (RES_AUTH, rc) | (RES_REFUSED, rc) | (RES_TLS, 'ErrClass') | (RES_NET, 'ErrClass')

No exception text leaves this module: paho and ssl messages may name the user or the host.
"""
import logging
import os
import ssl
import time

from cfg.log_helpers import log_throttled
from mqtt_client.commands import PAYLOAD_MAX, TOPIC_MAX

CA_MISSING = 'CaFileMissing'   # K8: the own CA file is not there (the class-name style of the other results)
RES_CONNECTED = 'connected'
RES_AUTH = 'auth'           # CONNACK 4/5 (MQTT 5 reason codes 134/135): user or password refused
RES_REFUSED = 'refused'     # any other refusal by the broker
RES_TLS = 'tls'             # certificate invalid, hostname mismatch, CA file unusable
RES_NET = 'net'             # DNS, TCP, timeout

AUTH_CODES = frozenset((4, 5, 134, 135))
CONNACK_TIMEOUT = 10.0
INBOX_MAX = 64
KEEPALIVE = 60


logger = logging.getLogger(__name__)


def _quiet(where, exc):
    """ SECURITY>KOORDINATION-540 K7: no silent except - the class name only (paho and ssl texts may name the user
    or the host), throttled; a refused subscription is a warning, the others are a lost connection the link logs """
    level = logging.WARNING if where == 'subscribe' else logging.DEBUG
    log_throttled(logger, level, ('mqtt', 'paho', where, type(exc).__name__), 'MQTT: paho %s failed (%s)', where,
                  type(exc).__name__)


def bare_host(host) -> str:
    """ R72 bug hunt: an IPv6 address may be written as in a URL, '[2001:db8::1]' (mqtt_cfg allows the brackets);
    the socket layer takes it only without them - else the connect failed as a network error with no hint """
    host = str(host or '').strip()
    if len(host) > 2 and host[0] == '[' and host[-1] == ']':
        return host[1:-1]
    return host


def _code(reason_code) -> int:
    """ int of a paho ReasonCode (2.x) or a plain int; -1 if unknown """
    try:
        return int(getattr(reason_code, 'value', reason_code))
    except (TypeError, ValueError):
        return -1


def classify_error(exc) -> tuple:
    """ (RES_TLS | RES_NET, class name) of an exception from tls_set/connect/loop """
    if isinstance(exc, (ssl.SSLError, ssl.CertificateError)):
        return RES_TLS, type(exc).__name__
    return RES_NET, type(exc).__name__


class PahoAdapter:
    """ one connection attempt and its session; a new adapter per attempt (the mqtt_link rule) """

    def __init__(self, client_id: str):
        import paho.mqtt.client as mqtt        # only here (sketch §0)
        self._client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id, clean_session=True)
        self._client.on_connect = self._on_connect
        self._client.on_disconnect = self._on_disconnect
        self._client.on_message = self._on_message
        self._inbox = []
        self.inbox_dropped = 0      # messages over INBOX_MAX in one loop turn (the gate reports them as mqtt_flood)
        self._connack = None
        self._up = False
        self._peer = ''

    # paho VERSION2 callbacks. Thread model (SECURITY>WEB-60 KANN C): never loop_start/loop_forever - only the
    # service thread 'popt-mqtt' calls loop(), so the callbacks, _inbox and messages() run in that one thread
    def _on_connect(self, _client, _userdata, _flags, reason_code, _properties=None):
        self._connack = _code(reason_code)
        self._up = self._connack == 0

    def _on_disconnect(self, _client, _userdata, _flags, _reason_code, _properties=None):
        self._up = False

    def _on_message(self, _client, _userdata, message):
        if len(self._inbox) >= INBOX_MAX:           # more in one loop turn: dropped and counted
            self.inbox_dropped += 1
        else:
            # SECURITY>KOORDINATION-540 K9: cut at once - one byte over the limit is enough for the gate to drop and
            # count it (DROP_SIZE), the inbox never holds a big payload 64 times
            topic = str(getattr(message, 'topic', '') or '')[:TOPIC_MAX + 1]
            payload = bytes((getattr(message, 'payload', b'') or b'')[:PAYLOAD_MAX + 1])
            self._inbox.append((topic, payload, bool(getattr(message, 'retain', False))))

    def subscribe(self, topic: str) -> bool:
        """ QoS 0: the broker keeps no flood of stored commands for us """
        try:
            return _code(self._client.subscribe(topic, qos=0)[0]) == 0
        except Exception as exc:       # noqa: BLE001 - no subscription: the link counts it as no connection (K7)
            _quiet('subscribe', exc)
            return False

    def messages(self) -> list:
        """ (topic, payload, retain) received since the last call """
        out, self._inbox = self._inbox, []
        return out

    def take_dropped(self) -> int:
        """ messages dropped over INBOX_MAX since the last call """
        n, self.inbox_dropped = self.inbox_dropped, 0
        return n

    def connect(self, host, port, tls, tls_ca, user, password, will_topic, clock=time.monotonic) -> tuple:
        client = self._client
        try:
            if user:
                client.username_pw_set(user, password or None)
            if tls:
                # SECURITY>KOORDINATION-540 K8: an own CA file that is not there (or not readable) is a TLS failure
                # (mqtt_tls_fail, the TLS wait), not a network one - so is any error of the TLS set-up
                if tls_ca and not os.path.isfile(tls_ca):
                    return RES_TLS, CA_MISSING
                try:
                    client.tls_set(ca_certs=tls_ca or None, cert_reqs=ssl.CERT_REQUIRED)
                    client.tls_insecure_set(False)
                except Exception as exc:       # noqa: BLE001 - a CA file paho or ssl cannot read
                    return RES_TLS, type(exc).__name__
            client.will_set(will_topic, 'offline', qos=1, retain=True)
            client.connect(bare_host(host), int(port), KEEPALIVE)
            self._peer = self._peer_of_socket()
            deadline = clock() + CONNACK_TIMEOUT
            while self._connack is None and clock() < deadline:
                client.loop(timeout=0.2)
        except Exception as exc:       # noqa: BLE001 - every failure is a result, never an exception
            return classify_error(exc)
        if self._connack is None:
            return RES_NET, 'Timeout'
        if self._connack == 0:
            return RES_CONNECTED, 0
        if self._connack in AUTH_CODES:
            return RES_AUTH, self._connack
        return RES_REFUSED, self._connack

    def _peer_of_socket(self) -> str:
        try:
            sock = self._client.socket()
            return str(sock.getpeername()[0]) if sock is not None else ''
        except (OSError, AttributeError, IndexError, TypeError):
            return ''

    def peer_ip(self) -> str:
        return self._peer

    def loop(self, timeout: float) -> bool:
        """ network work; False when the connection is gone """
        try:
            rc = self._client.loop(timeout=timeout)
        except Exception as exc:       # noqa: BLE001 - a broken connection is 'gone', the link reconnects
            _quiet('loop', exc)
            self._up = False
            return False
        return self._up and _code(rc) == 0

    def publish(self, topic: str, payload, qos: int = 0, retain: bool = False) -> bool:
        try:
            return _code(self._client.publish(topic, payload, qos=qos, retain=retain).rc) == 0
        except Exception as exc:       # noqa: BLE001 - not sent; the loop notices a dead connection
            _quiet('publish', exc)
            return False

    def disconnect(self):
        try:
            self._client.loop(timeout=0.2)        # the queued 'offline' goes out first
            self._client.disconnect()
            self._client.loop(timeout=0.2)
        except Exception as exc:       # noqa: BLE001 - ending never raises
            _quiet('disconnect', exc)
