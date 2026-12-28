"""
PRIO 122 S1 (doc/protokolle/bbs_netx.md 3.7, N9): UDB GET only over Telnet or AXIP; the switch moved from the BBS
settings to the user DB sync window (udbsync.get_enabled_set). Invented calls only (MD<n>xxx).
"""
import types
import unittest
from unittest import mock

from UserDB.sync import get_path as gp


def conn(port_typ=None, uid='', local=False, wire=None):
    c = types.SimpleNamespace(uid=uid)
    if port_typ is not None:
        c.own_port = types.SimpleNamespace(port_typ=port_typ)
    if local:
        c.is_local_link = lambda: True
        c._wire = wire
    return c


def local_chain(user):
    """ box side of a local link -> node side -> the user's connection linked to it """
    node_side = types.SimpleNamespace(LINK_Connection=user)
    return conn(uid='LL-1', local=True, wire=node_side)


class PortRule(unittest.TestCase):
    def test_telnet_and_axip_allowed(self):
        for typ in ('TELNET', 'AXIP', 'telnet', ' axip '):
            with self.subTest(typ):
                self.assertTrue(gp.udb_get_allowed(conn(typ)))

    def test_radio_and_others_refused(self):
        for typ in ('KISSSER', 'KISSTCP', 'AXUDP_X', 'DW', 'AGWPE', 'INTERN', 'MESHTASTIC', 'TNC2-EMU', ''):
            with self.subTest(typ):
                self.assertFalse(gp.udb_get_allowed(conn(typ)))

    def test_unknown_refused(self):
        self.assertFalse(gp.udb_get_allowed(conn()))          # no port
        self.assertFalse(gp.udb_get_allowed(None))

    def test_netrom_refused_even_over_an_axip_neighbour(self):
        """ N9: a NET/ROM circuit counts as AX.25 """
        self.assertFalse(gp.udb_get_allowed(conn('AXIP', uid='NR-12')))
        self.assertEqual(gp.port_kind(conn('AXIP', uid='NR-12')), 'NETROM')

    def test_axip_with_via_refused(self):
        """ KOORDINATION>USERDB-98 (N9 strict): a digi at the AXIP partner may go on over radio """
        c = conn('AXIP')
        c.via_calls = ['MD7DIG']
        self.assertFalse(gp.udb_get_allowed(c))
        self.assertEqual(gp.port_kind(c), 'AXIP-VIA')
        c.via_calls = []
        self.assertTrue(gp.udb_get_allowed(c))
        self.assertFalse(gp.udb_get_allowed(local_chain(c.__class__(**dict(vars(c), via_calls=['MD7DIG'])))))

    def test_netrom_session_without_uid(self):
        class NetRomL4Session:
            own_port = types.SimpleNamespace(port_typ='AXIP')
        self.assertFalse(gp.udb_get_allowed(NetRomL4Session()))

    def test_local_link_by_its_first_connection(self):
        self.assertTrue(gp.udb_get_allowed(local_chain(conn('TELNET'))))
        self.assertTrue(gp.udb_get_allowed(local_chain(conn('AXIP'))))
        self.assertFalse(gp.udb_get_allowed(local_chain(conn('KISSSER'))))
        self.assertFalse(gp.udb_get_allowed(local_chain(conn('AXIP', uid='NR-3'))))

    def test_local_link_that_cannot_be_followed_refused(self):
        self.assertFalse(gp.udb_get_allowed(conn(uid='LL-1', local=True, wire=None)))
        self.assertFalse(gp.udb_get_allowed(local_chain(None)))
        loop = conn(uid='LL-1', local=True)
        loop._wire = types.SimpleNamespace(LINK_Connection=loop)         # never ends: refused after LOCAL_HOPS
        self.assertFalse(gp.udb_get_allowed(loop))

    def test_a_broken_is_local_link_counts_as_not_local(self):
        c = conn('KISSSER')

        def broken():
            raise RuntimeError('gone')
        c.is_local_link = broken
        self.assertFalse(gp.udb_get_allowed(c))


class SwitchFacade(unittest.TestCase):
    def setUp(self):
        from cfg_tmpdir import TmpDataDirMixin  # noqa: F401 - data dir of the test run
        self.cfg = {'user': 'MD1BBS', 'udb_get_enabled': False}
        popt = mock.MagicMock()
        popt.get_BBS_cfg.side_effect = lambda: dict(self.cfg)
        popt.set_BBS_cfg.side_effect = lambda c: self.cfg.update(c)
        p = mock.patch('cfg.popt_config.POPT_CFG', popt)
        p.start()
        self.addCleanup(p.stop)
        self.popt = popt

    def test_sets_config_and_the_bbs_copy_without_reinit(self):
        from UserDB import userdb_sync_ui_port as up
        bbs = types.SimpleNamespace(_pms_cfg={'udb_get_enabled': False},
                                    set_pms_cfg=mock.Mock(side_effect=AssertionError('reinit')))
        core = types.SimpleNamespace(get_bbs=lambda: bbs)
        with mock.patch.object(up, '_audit') as audit:
            up._get_enabled_set(core, True)
        self.assertIs(self.cfg['udb_get_enabled'], True)
        self.assertIs(bbs._pms_cfg['udb_get_enabled'], True)
        self.popt.request_save.assert_called_once_with()
        audit.assert_called_once_with('get_enabled_set', '', on=True)
        up._get_enabled_set(types.SimpleNamespace(get_bbs=lambda: None),
                                                                          False)
        self.assertIs(self.cfg['udb_get_enabled'], False)

    def test_registered_admin_local_only(self):
        from core.ui_port.commands import COMMANDS
        from UserDB import userdb_sync_ui_port  # noqa: F401 - registers udbsync.*
        cmd = COMMANDS['udbsync.get_enabled_set']
        self.assertEqual((cmd.role, cmd.local_only), ('admin', True))


class SyncListModel(unittest.TestCase):
    def test_status_and_set(self):
        from gui.UserDB.userdb_sync_model import PartnerListModel
        sent = []

        class Port:
            status = {'keys_load_failed': False, 'udb_get_enabled': True}

            def query(self, name, **args):
                return [] if name == 'udbsync.partners' else self.status

            def call(self, name, done, **args):
                sent.append((name, args))
                done(True, '')
                return 1
        port = Port()
        m = PartnerListModel(port, lambda k: k)
        m.refresh()
        self.assertIs(m.udb_get, True)
        m.set_udb_get(False)
        self.assertEqual(sent, [('udbsync.get_enabled_set', {'on': False})])
        port.status = None                  # no answer: not known, the box stays off
        m.refresh()
        self.assertIsNone(m.udb_get)


class BbsSettingsHaveNoSwitch(unittest.TestCase):
    def test_not_in_the_bbs_form(self):
        from gui.bbs_gui.bbs_settings import general_model as gm
        self.assertNotIn('udb_get_enabled', gm.FIELDS)

    def test_help_says_telnet_axip(self):
        import os
        root = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'data', 'help')
        for lang in ('de', 'en', 'nl', 'fr', 'cz', 'pl', 'pt', 'it', 'ru', 'ua', 'esp'):
            with open(os.path.join(root, lang, 'udb.txt'), encoding='utf-8') as fh:
                text = fh.read()
            self.assertIn('AXIP', text, lang)
            self.assertTrue(all(len(line) <= 79 for line in text.splitlines()), lang)


if __name__ == '__main__':
    unittest.main()
