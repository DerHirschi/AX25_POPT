"""
S3.4a: the versions of the core's snapshots, from the event stream instead of one snapshot_version per read.

The core publishes snapshot_changed(name, version) for every new version of a snapshot (CORE>GUI-33). The Tk
window keeps one subscription of its client for these (and the bus's resync) and answers the version of a snapshot
from what came: ui_access.snapshot then asks the core only when a snapshot really changed. Over a network every
snapshot_version is a round trip; the main window's tasker asked one per site and second (S3.3).

  * The first read of a name asks the client once (the event of its first version may have come before the
    subscription); after a resync every name is asked once again.
  * Safety net: a version older than MAX_AGE_S is asked again, so a lost event costs at most MAX_AGE_S.
  * R68 (WARTESTELLEN_R67 #6): a client with snapshot_versions(names) answers every name in one round trip -
    a stale or new name then asks for all names known here and every snapshot the core registers (at most
    SNAP_NAMES_MAX) at once, and all of them start their age again. Before each name cost its own round trip, ca.
    45 in a smoke run at 200 ms (first reads, and every 30 s the snapshots that did not change). A name missing in
    that answer (role, local only) is asked alone, as before; a client whose snapshot_versions is not there
    (NotImplementedError) or refuses the list is not asked so again.
  * The version is a hint "changed", the reader always reads the snapshot itself: an event late or merged on its
    way (CORE>GUI-33 point 4) only costs one read too many, never a wrong value.

Tk thread only, no tkinter: the collector (ui_events_tk) owns one and drains it in its beat.
"""
import logging
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

MAX_AGE_S = 30.0            # a version without event is asked again after this long (lost event); PRIO 98: was 5 s,
                            # one round trip per name and 5 s over a network - the stream resyncs on loss (CORE>GUI-41)
# R72 hunt (remote GUI): 'resync' and 'client_state' too - a NetClient subscription filters by kinds (_NetSub.wants),
# so its resync never came here; and a new login (login / relogin, NEW_LOGIN) may be on a core that started again,
# whose versions begin at 1 again: kept larger ones hid every new version (channels, ports stayed the old ones)
KINDS = ('snapshot_changed', 'resync', 'client_state')
NEW_LOGIN = ('login', 'relogin')
DRAIN_BUDGET_S = 0.02        # a read drains what is already queued, no more
DRAIN_MAX = 200


def _registered_snapshots() -> tuple:
    """ the snapshot names of the core (asked along in one round trip) and the core's limit of one call """
    try:
        from core.ui_port import queries
    except ImportError:         # pragma: no cover - the GUI always ships the core package
        return (), 64
    return tuple(sorted(getattr(queries, 'SNAPSHOTS', {}))), int(getattr(queries, 'SNAP_NAMES_MAX', 64))


class SnapVersions:

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._client = None
        self._sub = None
        self._versions = {}             # name -> (version, monotonic time it was learnt)
        self.resyncs = 0
        self.logins = 0                 # new logins seen on the client (client_state, NEW_LOGIN)
        self.asked = 0                  # snapshot_version calls (tests, the latency probe's counterpart)
        self._no_many = None            # the client whose snapshot_versions is not there or refused the list

    # ------------------------------------------------------------ subscription
    def attach(self, client) -> bool:
        """ the subscription of this client (made once, again for a new client); False if it offers none: the
        reader then asks the client every time, as before S3.4a """
        if client is None:
            return False
        if self._client is client:
            return self._sub is not None
        self.detach()
        self._client = client
        subscribe = getattr(client, 'subscribe', None)
        if not callable(subscribe):
            return False
        try:
            self._sub = subscribe(self._handle, kinds=KINDS, name='tk-snapshots')
        except (RuntimeError, OSError, EOFError) as ex:     # no event bus / client closed / connection gone
            log_throttled(logger, logging.WARNING, 'ui_snap_versions',
                          f'UI events: no snapshot subscription ({ex}), versions are asked each time')
            self._sub = None
        return self._sub is not None

    def detach(self):
        sub, client = self._sub, self._client
        self._sub, self._client = None, None
        self._versions = {}
        if sub is not None and client is not None:
            try:
                client.unsubscribe(sub)
            except (RuntimeError, AttributeError, OSError, EOFError):
                pass                    # closed meanwhile: nothing left to stop

    def has_work(self) -> bool:
        sub = self._sub
        return sub is not None and sub.has_work()

    def drain(self, budget_s, max_n) -> int:
        sub = self._sub
        if sub is None or not sub.has_work():
            return 0
        return sub.drain(budget_s, max_n)

    def _handle(self, kind: str, fields: dict):
        if kind == 'resync':
            self.resyncs += 1
            self._versions = {}         # events were lost: every name is asked once again
            return
        if kind == 'client_state':
            if fields.get('state') == 'connected' and fields.get('why') in NEW_LOGIN:
                self.logins += 1
                self._versions = {}     # a new login, maybe on a restarted core: every name is asked again
            return
        if kind != 'snapshot_changed':
            return
        name = fields.get('name')
        try:
            version = int(fields.get('version') or 0)
        except (TypeError, ValueError):
            return
        old = self._versions.get(name)
        if old is None:
            return                      # never read here: its first read asks the client anyway
        if version > old[0]:
            self._versions[name] = (version, self._clock())

    # ------------------------------------------------------------ reader
    def version(self, client, name: str, ask, ask_many=None) -> int:
        """ the version of snapshot name for this client; ask(name) is the client's snapshot_version, called only
        for the first read, after a resync, after MAX_AGE_S without event or without subscription. ask_many(names)
        -> {name: version} (None: the client has no snapshot_versions) asks all names known here in one go """
        if not self.attach(client):
            self.asked += 1
            return ask(name)
        if self._sub.has_work():
            self._sub.drain(DRAIN_BUDGET_S, DRAIN_MAX)     # events already here count before the beat drains them
        now = self._clock()
        old = self._versions.get(name)
        if old is not None and now - old[1] < MAX_AGE_S:
            return old[0]
        if ask_many is not None and self._no_many is not client and self._ask_all(client, name, ask_many, now):
            return self._versions[name][0]
        self.asked += 1
        return self._learn(name, int(ask(name) or 0), now)

    def _learn(self, name: str, version: int, now: float) -> int:
        old = self._versions.get(name)
        if old is not None and old[0] > version:
            version = old[0]            # an event newer than the answer: keep the newer one
        self._versions[name] = (version, now)
        return version

    def _ask_all(self, client, name: str, ask_many, now: float) -> bool:
        """ one round trip for name, every name known here and the core's snapshots; True if the answer had name """
        registered, limit = _registered_snapshots()
        others = sorted((set(self._versions) | set(registered)) - {name})
        names = [name] + others[:max(0, limit - 1)]
        self.asked += 1
        try:
            got = ask_many(names)
        except (NotImplementedError, ValueError, TypeError):    # not there (UiClient base) / list refused
            self._no_many = client
            return False
        if not isinstance(got, dict):
            self._no_many = client
            return False
        found = False
        for key in names:
            try:
                version = int(got[key] or 0) if key in got else None
            except (TypeError, ValueError):
                version = None
            if version is not None:
                self._learn(key, version, now)
                found = found or key == name
        return found
