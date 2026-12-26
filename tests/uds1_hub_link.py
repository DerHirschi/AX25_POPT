"""Test interface for the UDS1 sync hub (doc/protokolle/userdb_sync_testschnittstelle.md), after the pattern of
prp_uds1_link.py: stations with their own user DB, partner file, cursor file and clock, wired back to back
without PRP. For DEV-Testwache and DEV-PRP; invented calls only (MD<n>xxx), keys made up by the test.

    clock = Clock()
    a = Station(tmp, 'a', 'MD1AAA', clock); b = Station(tmp, 'b', 'MD2BBB', clock)
    a.add_partner('MD2BBB', key=KEY); b.add_partner('MD1AAA', key=KEY)
    wire(a, b)
    a.fetch('MD2BBB', full=True); (rev,) = a.previews(); a.apply(rev['id']); a.cursor('MD2BBB')

The importing test must load the USER_DB singleton first and switch to a temp data dir (cfg_tmpdir).
"""
import os
from typing import Iterable, Optional

from UserDB.sync import keys, session, state


class Clock:
    """ the hub clock; t moves only when the test says so """

    def __init__(self, t: float = 1798000000.0):
        self.t = t

    def __call__(self):
        return self.t


class Station:
    """ one PoPT station: user DB, partners, cursors, hub, audit lines and its outgoing wire (out) """

    def __init__(self, tmp: str, name: str, call: str, clock: Clock, db=None):
        from UserDB.UserDBmain import UserDB
        self.call = call
        self.db = UserDB() if db is None else db
        self.partners = keys.SyncPartners(os.path.join(tmp, f'{name}_keys.json'))
        self.state = state.SyncState(os.path.join(tmp, f'{name}_sync.json'))
        self.audit = []
        self.hub = session.SyncHub(self.db, self.partners, self.state, own_calls=lambda: [call], clock=clock,
                                   audit=lambda *a, **k: self.audit.append((a, k)))
        self.out = []

    # the interface asked for (KOORDINATION 25.12.)
    def add_partner(self, call: str, key: Optional[str] = None, cap: str = keys.DEFAULT_CAP) -> str:
        """ register a partner, with an HMAC key (32-64 hex) or without """
        done = self.partners.set_partner(call, cap)
        if key:
            self.partners.set_key(done, key)
        return done

    def fetch(self, call: str, full: bool = False) -> str:
        """ '' = REQ sent (the answer arrives over the wire), else an error key (session.E_*) """
        return self.hub.fetch(call, full=full)

    def offer(self, call: str) -> str:
        return self.hub.offer(call)

    def previews(self) -> list:
        """ the open previews: [{'id', 'partner', 'kind', 'n', ...}] """
        return self.hub.reviews()

    def preview_items(self, preview_id: int) -> list:
        """ the field items of one preview (merge.Item: call, key, value, ts, src, origin, ..., action), [] if gone """
        rev = self.hub.review(preview_id)
        return list(rev.items) if rev else []

    def apply(self, preview_id: int, selected: Optional[Iterable[int]] = None):
        """ (error key or '', fields changed); selected: item indexes, None = all """
        return self.hub.apply(preview_id, selected)

    def cursor(self, call: str) -> int:
        return self.state.cursor(call)

    def rejects(self) -> list:
        """ the audit lines of refused messages: [{'why', 'n', ...}] """
        return [k for a, k in self.audit if a == ('userdb', 'sync_reject')]


def wire(a: Station, b: Station, drop=None, mangle=None, sysop_ok: bool = True, z3=(False, False)):
    """ a <-> b: what one sends goes to the other at once unless drop(src, i, data); mangle(src, i, data) may
        change it on the way. Every message sent stays in src.out. z3: (a may send z=3, b may send z=3), as the
        PRP handshake would say (R67, spec 2.4). """
    def sender(src, dst):
        def send(data):
            i = len(src.out)
            src.out.append(data)
            if drop and drop(src, i, data):
                return True
            if mangle:
                data = mangle(src, i, data)
            dst.hub.on_payload(src.call, data, sysop_ok)
            return True
        return send
    a.hub.set_link(b.call, sender(a, b), a.call, z3=z3[0])
    b.hub.set_link(a.call, sender(b, a), b.call, z3=z3[1])
