"""
PRIO 107 step 3 (sketch §3): what goes to the broker for Home Assistant, as messages (topic, payload, qos, retain).

- at every connect: the config of every entity (retain, QoS 1), an empty retain payload for every config topic
  sent before (mqtt/discovery_sent.json) that is no longer valid, then all states (retain, QoS 0)
- then, every POLL_S: new or changed entities get their config, gone ones (a group or discovery switched off,
  a port or a sensor removed, another discovery prefix) an empty payload; states of ports and alarms at once on a change, the
  others at most every publish_interval_s and only when changed
- clear_all(): empty payloads for everything, before MQTT is switched off (a plain restart clears nothing: the
  LWT 'offline' is enough)
"""
from mqtt_client import ha_discovery as H

POLL_S = 2.0
QOS_CONFIG = 1
QOS_STATE = 0


class HaPublisher:
    def __init__(self, cfg: dict, call, version, collect_fn, sent, broker: str, clock):
        self._cfg = dict(cfg)
        self._call = call
        self._version = version
        self._collect = collect_fn
        self._sent = sent
        self._broker = broker
        self._clock = clock
        self._known = {}            # config topic -> payload sent
        self._states = {}
        self._last_poll = -1e18
        self._last_full = -1e18

    def set_cfg(self, cfg: dict):
        """ a reload without a new connection (groups, discovery, interval): the next tick takes it """
        self._cfg = dict(cfg)
        self._last_poll = -1e18

    def _prefix(self) -> str:
        return H.effective_prefix(self._cfg, self._call)

    def _state_msgs(self, current: dict, everything: bool) -> list:
        now = self._clock()
        full = everything or now - self._last_full >= float(self._cfg.get('publish_interval_s') or 60)
        if full:
            self._last_full = now
        prefix = self._prefix()
        out = []
        for sub, text in sorted(current.items()):
            if everything or (self._states.get(sub) != text and (full or H.at_once(sub))):
                out.append(('{}/{}'.format(prefix, sub), text, QOS_STATE, True))
                self._states[sub] = text
        for sub in [s for s in self._states if s not in current]:
            del self._states[sub]
        return out

    def on_connected(self) -> list:
        snap = self._collect()
        current = H.configs(snap, self._cfg, self._call, self._version)
        msgs = [(t, p, QOS_CONFIG, True) for t, p in sorted(current.items())]
        stale = (self._sent.topics(self._broker) | set(self._known)) - set(current)
        msgs += [(t, '', QOS_CONFIG, True) for t in sorted(stale)]
        self._known = dict(current)
        self._sent.set_topics(self._broker, self._known)
        self._states = {}
        self._last_poll = self._clock()
        return msgs + self._state_msgs(H.states(snap, self._cfg), everything=True)

    def tick(self) -> list:
        now = self._clock()
        if now - self._last_poll < POLL_S:
            return []
        self._last_poll = now
        snap = self._collect()
        current = H.configs(snap, self._cfg, self._call, self._version)
        msgs = [(t, p, QOS_CONFIG, True) for t, p in sorted(current.items()) if self._known.get(t) != p]
        msgs += [(t, '', QOS_CONFIG, True) for t in sorted(set(self._known) - set(current))]
        if set(current) != set(self._known):
            self._sent.set_topics(self._broker, current)
        self._known = dict(current)
        return msgs + self._state_msgs(H.states(snap, self._cfg), everything=False)

    def clear_all(self) -> list:
        topics = self._sent.topics(self._broker) | set(self._known)
        self._known = {}
        self._sent.set_topics(self._broker, ())
        return [(t, '', QOS_CONFIG, True) for t in sorted(topics)]
