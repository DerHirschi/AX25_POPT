import cli  # noqa: F401  (import order)
"""
KOORDINATION>CORE-135 (S4, before cfg.* opens to the net, N172): a remote cfg.get gives '***' (leaks.REDACTED,
DEV-Web) for secrets and addresses; a client that writes the area back must not set '***' as the password.
cfg.set / cfg.set_many with origin net take the mark as "unchanged" - the core's value at the same place (dict by
key; in a list a dict by identity (ID_KEYS, SECURITY>CORE-68), else by position at the same length). A mark
without a place: refused (RedactedLeft), nothing written. Local clients unchanged. commands.dispatch gives the job its origin (commands.current_origin). Inventions only.
"""
import unittest
from unittest import mock

from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin
from core.ui_port import cfg_port, commands
from core.ui_port.jobs import JobFailed
from test_ui_port_s2_facade import cid, fake_core

R = cfg_port.REDACTED


def net(fnc):
    return commands._as_origin(fnc, 'net')()


class TestKeepRedacted(unittest.TestCase):
    def test_dict_list_and_left(self):
        cur = {'pw': 'geheim', 'host': '192.0.2.7', 'ips': ['10.0.0.1'], 'n': 1,
               'list': [{'call': 'MD2AAA', 'pw': 'a'}, {'call': 'MD3BBB', 'pw': 'b'}]}
        new = {'pw': R, 'host': R, 'list': [{'call': 'MD2AAA', 'pw': R}, {'call': 'MD3BBB', 'pw': 'neu'}],
               'ips': [R], 'n': 2}
        self.assertEqual(cfg_port._keep_redacted(new, cur),
                         {'pw': 'geheim', 'host': '192.0.2.7', 'list': [{'call': 'MD2AAA', 'pw': 'a'},
                                                                        {'call': 'MD3BBB', 'pw': 'neu'}],
                          'ips': ['10.0.0.1'], 'n': 2})
        self.assertEqual(cfg_port._keep_redacted({'sub': R}, {'sub': {'x': 1}}), {'sub': {'x': 1}})   # a subtree
        for new, cur in (({'pw': R}, {}), ({'list': [{'pw': R}]}, {'list': [{'pw': 'a'}, {'pw': 'b'}]}),
                         ({'ips': [R]}, {'ips': ['10.0.0.1', '10.0.0.2']}), (R, cfg_port._NONE)):
            with self.subTest(new=new):
                with self.assertRaises(cfg_port.RedactedLeft):
                    cfg_port._keep_redacted(new, cur)

    def test_list_of_dicts_by_identity(self):
        """ SECURITY>CORE-68 SOLL 1: a reorder, or a delete plus an append at the same length, never moves a stored
        secret to another entry """
        cur = {'links': [{'call': 'MD2AAA', 'pw': 'pa'}, {'call': 'MD3BBB', 'pw': 'pb'}]}
        swapped = {'links': [{'call': 'MD3BBB', 'pw': R}, {'call': 'MD2AAA', 'pw': R}]}
        self.assertEqual(cfg_port._keep_redacted(swapped, cur),
                         {'links': [{'call': 'MD3BBB', 'pw': 'pb'}, {'call': 'MD2AAA', 'pw': 'pa'}]})
        replaced = {'links': [{'call': 'MD2AAA', 'pw': R}, {'call': 'MD4NEW', 'pw': R}]}     # B deleted, new appended
        with self.assertRaises(cfg_port.RedactedLeft):
            cfg_port._keep_redacted(replaced, cur)
        appended = {'links': [{'call': 'MD3BBB', 'pw': R}, {'call': 'MD2AAA', 'pw': R}, {'call': 'MD4NEW', 'pw': 'p4'}]}
        self.assertEqual(cfg_port._keep_redacted(appended, cur)['links'][:2],
                         [{'call': 'MD3BBB', 'pw': 'pb'}, {'call': 'MD2AAA', 'pw': 'pa'}])   # another length too

    def test_identity_rules(self):
        twice = {'l': [{'name': 'x', 'pw': 'a'}, {'name': 'x', 'pw': 'b'}]}
        with self.assertRaises(cfg_port.RedactedLeft):                  # ambiguous: refused
            cfg_port._keep_redacted({'l': [{'name': 'x', 'pw': R}]}, twice)
        stored = {'l': [{'port_id': 3, 'name': 'AXIP', 'pw': 'p3'}]}    # the first ID_KEYS field counts: name
        self.assertEqual(cfg_port._keep_redacted({'l': [{'port_id': 9, 'name': 'AXIP', 'pw': R}]}, stored),
                         {'l': [{'port_id': 9, 'name': 'AXIP', 'pw': 'p3'}]})
        with self.assertRaises(cfg_port.RedactedLeft):                  # the same identity twice in the new list
            cfg_port._keep_redacted({'l': [{'call': 'MD2AAA', 'pw': R}, {'call': 'MD2AAA', 'pw': R}]},
                                    {'l': [{'call': 'MD2AAA', 'pw': 'p'}]})
        with self.assertRaises(cfg_port.RedactedLeft):                  # a mark as the identity is none
            cfg_port._keep_redacted({'l': [{'call': R, 'pw': R}]}, {'l': [{'call': 'MD2AAA', 'pw': 'p'}]})
        self.assertEqual(cfg_port._keep_redacted({'l': [{'pw': 'plain'}]}, {'l': [{'pw': 'old'}]}),
                         {'l': [{'pw': 'plain'}]})                       # no mark: no identity needed

    def test_the_mark_is_the_one_of_leaks(self):
        from core.ui_port import leaks
        self.assertEqual(R, getattr(leaks, 'REDACTED', '***'))
        self.assertEqual(leaks.redact({'password': 'x'})['password'], R)


class TestCfgSet(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.cfg = Main_CFG()
        self.cfg.request_save = lambda *a, **k: None
        p = mock.patch.object(cfg_port, '_cfg', lambda: self.cfg)
        p.start()
        self.addCleanup(p.stop)
        audit = mock.patch.object(cfg_port, '_audit_area')
        audit.start()
        self.addCleanup(audit.stop)
        version, value = self.cfg.get_area('db_cfg')
        self.cfg.set_area('db_cfg', dict(value, password='Geheim1'), version)
        self.epoch = self.cfg.versions.epoch    # PRIO 172: from the net cfg.set needs the core's epoch (cfg.get)
        # SECURITY-769: from the net only areas the client read; these tests call the handlers (client '')
        p = mock.patch.dict(cfg_port._read_by, {'': {'db_cfg', 'aprs_srv'}}, clear=True)
        p.start()
        self.addCleanup(p.stop)

    def area(self, name='db_cfg'):
        return self.cfg.get_area(name)

    def test_net_mark_keeps_the_password(self):
        version, value = self.area()
        net(lambda: cfg_port._cfg_set(None, 'db_cfg', dict(value, password=R), version, self.epoch))
        self.assertEqual(self.area()[1]['password'], 'Geheim1')

    def test_net_real_value_is_taken(self):
        version, value = self.area()
        net(lambda: cfg_port._cfg_set(None, 'db_cfg', dict(value, password='Neu2'), version, self.epoch))
        self.assertEqual(self.area()[1]['password'], 'Neu2')

    def test_local_unchanged(self):
        """ the local GUI gets the real values from cfg.get: what it sends is written as it is """
        version, value = self.area()
        cfg_port._cfg_set(None, 'db_cfg', dict(value, password=R), version)
        self.assertEqual(self.area()[1]['password'], R)

    def test_net_mark_without_value_refused(self):
        version, value = self.area()
        with self.assertRaises(JobFailed) as ctx:
            net(lambda: cfg_port._cfg_set(None, 'db_cfg', dict(value, neu_pw=R), version, self.epoch))
        self.assertIn('RedactedLeft', str(ctx.exception))
        self.assertEqual(self.area()[0], version)                  # nothing written

    def test_set_many_net(self):
        dv, db = self.area()
        av, aprs = self.area('aprs_srv')
        self.cfg.set_area('aprs_srv', dict(aprs, secret='S3cret'), av)
        av, aprs = self.area('aprs_srv')
        net(lambda: cfg_port._cfg_set_many(None, [
            {'area': 'db_cfg', 'value': dict(db, password=R), 'base_version': dv},
            {'area': 'aprs_srv', 'value': dict(aprs, secret=R), 'base_version': av}], self.epoch))
        self.assertEqual((self.area()[1]['password'], self.area('aprs_srv')[1]['secret']), ('Geheim1', 'S3cret'))

    def test_set_many_net_refused_writes_nothing(self):
        for with_set_areas in (True, False):
            with self.subTest(set_areas=with_set_areas):
                dv, db = self.area()
                av, aprs = self.area('aprs_srv')
                items = [{'area': 'aprs_srv', 'value': dict(aprs, port_x=1), 'base_version': av},
                         {'area': 'db_cfg', 'value': dict(db, other_pw=R), 'base_version': dv}]
                with mock.patch.object(self.cfg, 'set_areas', None) if not with_set_areas else mock.MagicMock():
                    with self.assertRaises(JobFailed):
                        net(lambda: cfg_port._cfg_set_many(None, items, self.epoch))
                self.assertEqual((self.area()[0], self.area('aprs_srv')[0]), (dv, av))


class TestDispatchOrigin(unittest.TestCase):
    def test_job_knows_its_origin(self):
        seen = []

        @commands.command('test.origin_probe', role='viewer', local_only=False, args={})
        def _probe(core):
            seen.append(commands.current_origin())
        self.addCleanup(commands.COMMANDS.pop, 'test.origin_probe', None)
        core = fake_core()
        self.addCleanup(core.ui_jobs.stop, 2.0)
        for origin in ('local', 'net'):
            commands.dispatch(core, origin, 'viewer', 'test.origin_probe', {}, client=cid(core, origin, 'viewer'))
            core.ui_jobs.run_fast()
        self.assertEqual(seen, ['local', 'net'])
        self.assertEqual(commands.current_origin(), '')            # outside a command


if __name__ == '__main__':
    unittest.main()
