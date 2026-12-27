"""
PRIO 107 step 3 (sketch §3, Security KANN 2): the discovery config topics PoPT has published, per broker
(mask_host), in <data>/mqtt/discovery_sent.json with mode 0600. Run-time data, not in POPT_CFG. With it the next
connect removes what is no longer valid, also after a crash. Without a path: kept in memory only.
A broken or foreign file counts as empty; writing never raises (a full disk costs only the clean-up).
"""
import json
import logging
import os
import re

from cfg.log_helpers import log_throttled

logger = logging.getLogger(__name__)

FILE_NAME = 'discovery_sent.json'
_NOFOLLOW = getattr(os, 'O_NOFOLLOW', 0)       # not on Windows: there O_EXCL alone
TOPICS_MAX = 2000
TOPIC_MAX = 256
# SECURITY>WEB-59 KANN 4: only own discovery topics <levels>/<component>/popt_<node>/<group>_<key>/config - a spoilt
# file can neither clear foreign retained topics nor make the broker drop us with a wildcard publish
OWN_TOPIC = re.compile(r'^[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*/(?:sensor|binary_sensor|notify|switch|text)/popt_[a-z0-9_]+'
                       r'/[a-z0-9_]+/config\Z')       # \Z, not '$': no trailing '\n'


def own_topic(topic) -> bool:
    return isinstance(topic, str) and len(topic) <= TOPIC_MAX and OWN_TOPIC.match(topic) is not None


class SentStore:
    def __init__(self, folder: str = ''):
        self._path = os.path.join(folder, FILE_NAME) if folder else ''
        self._data = self._load()

    def _load(self) -> dict:
        if not self._path:
            return {}
        try:
            with open(self._path, encoding='utf-8') as f:
                raw = json.load(f)
        except (OSError, ValueError):
            return {}
        if not isinstance(raw, dict):
            return {}
        out, dropped = {}, 0
        for k, v in raw.items():
            if not isinstance(v, list):
                dropped += 1
                continue
            good = sorted({t for t in v if own_topic(t)})[:TOPICS_MAX]
            dropped += len(v) - len(good)
            out[str(k)[:32]] = good
        if dropped:
            logger.warning('MQTT: %s: %d entries that are no own discovery topic dropped', FILE_NAME, dropped)
        return out

    def topics(self, broker: str) -> set:
        return set(self._data.get(broker, ()))

    def set_topics(self, broker: str, topics):
        topics = sorted(t for t in topics if own_topic(t))[:TOPICS_MAX]
        if topics == self._data.get(broker, []):
            return
        if topics:
            self._data[broker] = topics
        else:
            self._data.pop(broker, None)
        self._save()

    def _save(self):
        if not self._path:
            return
        tmp = self._path + '.tmp'
        made = False
        try:
            os.makedirs(os.path.dirname(self._path), mode=0o700, exist_ok=True)
            # SECURITY>KOORDINATION-540 K11: a tmp left by a crash (or a link someone put there) goes first, the new
            # one is made only if nothing is there (O_EXCL) and never through a link (O_NOFOLLOW) - else not written
            try:
                os.unlink(tmp)          # a link itself is removed, never its target
            except FileNotFoundError:
                pass                    # the normal case: no tmp left
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW, 0o600)
            made = True
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                json.dump(self._data, f, sort_keys=True)
            os.chmod(tmp, 0o600)
            os.replace(tmp, self._path)
            made = False
        except OSError as exc:
            log_throttled(logger, logging.WARNING, ('mqtt', 'sent_store'), 'MQTT: %s not written (%s)', FILE_NAME,
                          type(exc).__name__)
        finally:
            if made:                    # ours, half written: not left behind
                try:
                    os.unlink(tmp)
                except OSError:
                    pass                # gone already; the next save removes it anyway
