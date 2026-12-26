"""UDS1 F6 (R66, KOORDINATION 26.12.): an entry with values longer than the field limits of today (old files, other
programs) - export sends them as the partner takes them (cut, or left out when an address or link would be cut),
so one record never passes a frame of 2048 B on the line and a fetch over PRP goes through. Invented values.
"""
import random
import unittest

from test_prp_userdb_sync import Base
from UserDB.sync import merge, uds1
from UserDB.userdb_meta import FIELDS

ATTR = {'name': 'Name', 'qth': 'QTH', 'land': 'Land', 'zip': 'ZIP', 'home_bbs': 'PRmail', 'http': 'HTTP',
        'software': 'Software'}


class TestF6(Base):
    def long_entry(self, call):
        r = random.Random(6)
        chars = [c for c in map(chr, range(0x4E00, 0x9FFF))]          # CJK: 3 bytes each, hardly compressible
        db = self.dbs['MD2BBB']
        db.update(call, {'name': 'Erika'}, 'U', ts=int(self.clock()) - 100, create=True)
        ent = db.get_entry(call, add_new=False)
        for key, attr in ATTR.items():
            setattr(ent, attr, ''.join(r.choice(chars) for _ in range(400)))     # as an old file may hold it
        db.update(call, {'qth': ''.join(r.choice(chars) for _ in range(300))}, 'U', ts=int(self.clock()) - 50)
        for key in ATTR:
            db.update(call, {key: getattr(ent, ATTR[key])}, 'U', ts=int(self.clock()) - 40) \
                if key not in ('name', 'qth') else None

    def test_export_cuts_or_leaves_out(self):
        self.long_entry('MD5ABC')
        recs, _more, to = merge.export_delta(self.dbs['MD2BBB'], 0)
        for rec in recs:
            for f in rec.fields:
                self.assertLessEqual(len(f.value), FIELDS[f.key][1], f.key)
        parts = uds1.encode_parts('DATA', 'MD2BBB', int(self.clock()), {'r': str(to)}, recs)
        for p in parts:
            self.assertLessEqual(uds1.prp_wire_len(p), uds1.MAX_PART)

    def test_fetch_over_prp_goes_through(self):
        self.long_entry('MD5ABC')
        self.login_a_at_b()
        self.assertEqual(self.ha.fetch('MD2BBB', full=True), '')
        self.link.pump()
        for call, frame in self.link.wire:
            self.assertLessEqual(len(frame), uds1.MAX_PART + 64, call)       # escapes counted in the frame
        self.assertNotIn('size', self.ha.link_state('MD2BBB')['error'])
        (rev,) = self.ha.reviews()
        self.assertEqual(self.ha.apply(rev['id'])[0], '')
        self.assertGreater(self.states['MD1AAA'].cursor('MD2BBB'), 0)


if __name__ == '__main__':
    unittest.main()
