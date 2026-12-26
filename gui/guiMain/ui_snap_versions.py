"""
S3.4a: the versions of the core's snapshots, from the event stream instead of one snapshot_version per read.

The core publishes snapshot_changed(name, version) for every new version of a snapshot (CORE>GUI-33). The Tk
window keeps one subscription of its client for these (and the bus's resync) and answers the version of a snapshot
from what came: ui_access.snapshot then asks the core only when a snapshot really changed. Over a network every
snapshot_version is a round trip; the main window's tasker asked one per site and second (S3.3).

  * The first read of a name asks the client once (the event of its first version may have come before the
    subscription); after a resync every name is asked once again.
  * Safety net: a version older than MAX_AGE_S is asked again, so a lost event costs at most MAX_AGE_S.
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
KINDS = ('snapshot_changed',)
DRAIN_BUDGET_S = 0.02        # a read drains what is already queued, no more
DRAIN_MAX = 200


class SnapVersions:

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._client = None
        self._sub = None
        self._versions = {}             # name -> (version, monotonic time it was learnt)
        self.resyncs = 0
        self.asked = 0                  # snapshot_version calls (tests, the latency probe's counterpart)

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
    def version(self, client, name: str, ask) -> int:
        """ the version of snapshot name for this client; ask(name) is the client's snapshot_version, called only
        for the first read, after a resync, after MAX_AGE_S without event or without subscription """
        if not self.attach(client):
            self.asked += 1
            return ask(name)
        if self._sub.has_work():
            self._sub.drain(DRAIN_BUDGET_S, DRAIN_MAX)     # events already here count before the beat drains them
        now = self._clock()
        old = self._versions.get(name)
        if old is not None and now - old[1] < MAX_AGE_S:
            return old[0]
        self.asked += 1
        version = int(ask(name) or 0)
        if old is not None and old[0] > version:
            version = old[0]            # an event newer than the answer: keep the newer one
        self._versions[name] = (version, now)
        return version
