"""
PRIO 122 S2 (doc/protokolle/bbs_netx.md 2.5, N7): UDS1 field A - the AXIP address a station publishes itself
(opt-in), only in its own record, taken only from the sender's own record at hop 0, never passed on, never in
UDB GET or a user output. Invented calls (MD<n>xxx), host names under example.net, RFC 5737 addresses only.
"""
import unittest
from unittest import mock

from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain, userdb_boot  # noqa: F401  the USER_DB singleton loads here, not in a test's temp dir
from UserDB.sync import axip_pub, merge, uds1

HOST = 'md2bbs.example.net:10093'


def new_db():
    from UserDB.UserDBmain import UserDB
    return UserDB()


class Check(unittest.TestCase):
    def test_host_names(self):
        self.assertEqual(axip_pub.check(' MD2BBS.Example.NET:10093 '), HOST)
        self.assertEqual(axip_pub.check('a-b.example.net:1'), 'a-b.example.net:1')

    def test_refused(self):
        for value in ('192.0.2.7:10093', '198.51.100.1:10093', '203.0.113.9:10093',       # documentation
                      '10.0.0.5:10093', '172.16.1.1:10093', '127.0.0.1:10093', '169.254.1.1:10093',
                      '100.64.0.1:10093', '224.0.0.1:10093', '0.0.0.0:10093',
                      '[2001:db8::1]:10093', '2001:db8::1', 'md2bbs.example.net', 'md2bbs.example.net:0',
                      'md2bbs.example.net:65536', 'md2bbs.example.net:x', 'localhost:10093', '-a.example.net:1',
                      '1.2.3:10093', 'x' * 90 + '.net:1', '', None, 7):
            with self.subTest(value):
                self.assertIsNone(axip_pub.check(value))

    def test_public_ipv4_would_pass(self):
        """ the rule takes a global unicast address (none may be written in a test: is_global patched) """
        import ipaddress
        with mock.patch.object(ipaddress.IPv4Address, 'is_global', new=property(lambda self: True)):
            self.assertEqual(axip_pub.check('203.0.113.9:10093'), '203.0.113.9:10093')
            self.assertIsNone(axip_pub.check('100.64.0.1:10093'))                    # CGNAT stays refused

    def test_takes(self):
        self.assertTrue(axip_pub.takes('MD2BBS', 'MD2BBS-1', '', 0))
        self.assertTrue(axip_pub.takes('MD2BBS-3', 'MD2BBS', 'MD2BBS', 0))
        self.assertFalse(axip_pub.takes('MD3BBS', 'MD2BBS', '', 0))                  # another station's record
        self.assertFalse(axip_pub.takes('MD2BBS', 'MD2BBS', 'MD3BBS', 0))            # recorded elsewhere
        self.assertFalse(axip_pub.takes('MD2BBS', 'MD2BBS', '', 1))                  # relayed


class Sync(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.a = new_db()           # the publishing station MD2BBS
        self.b = new_db()           # a partner MD4BBS

    def publish(self, db, call='MD2BBS', addr=HOST):
        db.update(call, {axip_pub.KEY: addr}, 'M', create=True)

    def message(self, records, sender='MD2BBS'):
        return uds1.Message('DATA', sender, 0, {}, tuple(records))

    def test_own_record_goes_out_only_with_own_calls(self):
        self.publish(self.a)
        recs, _m, _to = merge.export_delta(self.a, 0, own_calls=['MD2BBS-1'])
        fields = [f for r in recs if r.call == 'MD2BBS' for f in r.fields if f.key == axip_pub.KEY]
        self.assertEqual([f.value for f in fields], [HOST])
        recs, _m, _to = merge.export_delta(self.a, 0)                          # own calls unknown: no A
        self.assertFalse([f for r in recs for f in r.fields if f.key == axip_pub.KEY])

    def test_received_a_is_stored_but_never_relayed(self):
        field = uds1.Field(axip_pub.KEY, HOST, 1767225600, 'M', 0, '')
        items = merge.preview(self.b, self.message([uds1.Record('MD2BBS', (field,))]), own_calls=['MD4BBS'])
        self.assertEqual([i.action for i in items], [merge.NEW])
        merge.apply(self.b, items, own_calls=['MD4BBS'])
        self.assertEqual(self.b.get_entry('MD2BBS', add_new=False).AXIP_reported, HOST)
        recs, _m, _to = merge.export_delta(self.b, 0, own_calls=['MD4BBS'])
        self.assertFalse([f for r in recs for f in r.fields if f.key == axip_pub.KEY], 'relayed')
        from UserDB.sync import udb_file
        self.assertNotIn(HOST.split(':')[0], repr(udb_file._records(self.b, 0)))       # never in UDB GET

    def test_the_connect_address_is_not_touched(self):
        field = uds1.Field(axip_pub.KEY, HOST, 1767225600, 'M', 0, '')
        before = getattr(self.b.get_entry('MD2BBS'), 'AXIP', None)
        merge.apply(self.b, merge.preview(self.b, self.message([uds1.Record('MD2BBS', (field,))]),
                                          own_calls=['MD4BBS']), own_calls=['MD4BBS'])
        self.assertEqual(getattr(self.b.get_entry('MD2BBS', add_new=False), 'AXIP', None), before)

    def test_receiver_refuses_a_of_others_and_relayed(self):
        cases = ((uds1.Record('MD3BBS', (uds1.Field(axip_pub.KEY, HOST, 1767225600, 'M', 0, ''),)), 'MD2BBS'),
                 (uds1.Record('MD2BBS', (uds1.Field(axip_pub.KEY, HOST, 1767225600, 'M', 1, 'MD2BBS'),)),
                  'MD2BBS'),
                 (uds1.Record('MD2BBS', (uds1.Field(axip_pub.KEY, HOST, 1767225600, 'M', 0, 'MD3BBS'),)),
                  'MD2BBS'),
                 (uds1.Record('MD2BBS', (uds1.Field(axip_pub.KEY, '10.0.0.5:10093', 1767225600, 'M', 0, ''),)),
                  'MD2BBS'))
        for record, sender in cases:
            with self.subTest(record):
                items = merge.preview(self.b, self.message([record], sender), own_calls=['MD4BBS'])
                self.assertEqual([i.action for i in items], [merge.INVALID])

    def test_never_in_public_info(self):
        self.publish(self.b, 'MD2BBS')
        info = self.b.public_info('MD2BBS')
        self.assertNotIn('example.net', repr(info))

    def test_wire_roundtrip_code_a(self):
        self.assertEqual(uds1.CODES['A'], axip_pub.KEY)
        rec = uds1.Record('MD2BBS', (uds1.Field(axip_pub.KEY, HOST, 1767225600, 'M', 0, ''),))
        msg = uds1.decode(uds1.encode('DATA', 'MD2BBS', 1767225600, {}, [rec]))
        self.assertEqual(msg.records[0].fields[0].value, HOST)


class Facade(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.db = new_db()
        from UserDB import userdb_sync_ui_port as up
        self.up = up
        hub = mock.Mock(db=self.db)
        for p in (mock.patch.object(up, '_hub', lambda core: hub),
                  mock.patch.object(up, '_own_bases', lambda: ['MD2BBS']),
                  mock.patch.object(up, '_audit')):
            p.start()
            self.addCleanup(p.stop)

    def test_set_query_and_take_back(self):
        self.up._axip_publish_set(None, 'MD2BBS-1', ' MD2BBS.example.net:10093 ')
        self.assertEqual(self.up._axip_publish(None), {'own': ['MD2BBS'], 'published': {'MD2BBS': HOST}})
        self.up._axip_publish_set(None, 'MD2BBS', '')
        self.assertEqual(self.up._axip_publish(None)['published'], {})

    def test_refusals(self):
        from core.ui_port.jobs import JobFailed
        for call, addr, why in (('MD3BBS', HOST, 'uds_axip_not_own'), ('MD2BBS', '10.0.0.5:10093',
                                                                        'uds_axip_invalid')):
            with self.subTest(why), self.assertRaises(JobFailed) as ctx:
                self.up._axip_publish_set(None, call, addr)
            self.assertIn(why, str(ctx.exception))
        self.assertEqual(self.up._axip_publish(None)['published'], {})

    def test_admin_local_only_and_blackened_name(self):
        from core.ui_port.commands import COMMANDS
        from core.ui_port.leaks import ADDR_KEY
        cmd = COMMANDS['udbsync.axip_publish_set']
        self.assertEqual((cmd.role, cmd.local_only), ('admin', True))
        self.assertTrue(ADDR_KEY.search(axip_pub.KEY) and ADDR_KEY.search(axip_pub.ATT))


if __name__ == '__main__':
    unittest.main()
