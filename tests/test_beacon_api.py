"""PRIO 9 E3: Tk-free beacon API schedule/beacon_api.py (for CLI BEACON, DEV-CLI) and B3 (saving the beacon
settings never drops a beacon). A fake config keeps the beacon list in memory. Calls are free inventions."""
import cli  # noqa: F401  (import order: avoids circular imports)
import threading
import unittest
from types import SimpleNamespace

from cfg.default_config import getNew_BEACON_cfg
from schedule import beacon_api as ba


class FakeCfg:
    def __init__(self, beacons=None):
        self.beacons = list(beacons or [])
        self.saves = 0

    def get_Beacon_tasks(self):
        return list(self.beacons)

    def set_Beacon_tasks(self, data):
        self.beacons = list(data)

    def request_save(self):
        self.saves += 1
        return True


def _new(**kw):
    args = dict(port_id=1, repeat_min=30, dest_call='beacon', via_calls=['md1dig', ''], text='Hallo',
                own_call='MD1XXX', port_ids=[0, 1])
    args.update(kw)
    return args


class CreateTest(unittest.TestCase):
    def setUp(self):
        self.cfg = FakeCfg()

    def test_ba01_create_normalizes(self):
        ok, nr = ba.create(cfg=self.cfg, **_new())
        self.assertEqual((ok, nr), (True, 1))
        b = ba.get(1, self.cfg)
        self.assertEqual((b['dest_call'], b['via_calls'], b['typ'], b['is_enabled']),
                         ('BEACON', ['MD1DIG'], 'Text', True))                    # B1: no empty digi
        self.assertEqual(tuple(b['cmd_poll']), (True, True))                        # E1
        self.assertEqual(ba.repeat_min(b), 30)
        self.assertNotIn('nr', self.cfg.beacons[0])

    def test_ba02_rules(self):
        cases = [(dict(dest_call='X'), 'dest_call'), (dict(via_calls=['MD1-1-2']), 'via'),
                 (dict(via_calls=['MD1DIG'] * 9), 'via_count'), (dict(port_id=7), 'port'),
                 (dict(repeat_min=0), 'interval'), (dict(repeat_min='x'), 'interval'),
                 (dict(text='  '), 'text_empty'), (dict(text='ä' * 129), 'text_long'),
                 (dict(own_call='md1xxx-16'), 'own_call'), (dict(typ='Foo'), 'typ')]
        for kw, code in cases:
            ok, errs = ba.create(cfg=self.cfg, **_new(**kw))
            self.assertFalse(ok, kw)
            self.assertIn(code, errs, kw)
            self.assertIn(code, ba.ERRORS)
        self.assertEqual(self.cfg.beacons, [])
        draft = dict(getNew_BEACON_cfg(), text='x', scheduler_cfg={'repeat_min': 5})      # NOCALL draft
        self.assertEqual(ba.check(draft), [])

    def test_ba03_port_unchecked_without_list(self):
        self.assertTrue(ba.create(cfg=self.cfg, **_new(port_id=9, port_ids=None))[0])

    def test_ba04_own_call_of_port(self):
        self.assertEqual(ba.own_call_of_port({'parm_StationCalls': ['md2abc', 'MD2ABC-1']}), 'MD2ABC')
        self.assertEqual(ba.own_call_of_port({}), 'NOCALL')


class ChangeTest(unittest.TestCase):
    def setUp(self):
        old = dict(getNew_BEACON_cfg(), own_call='MD3OLD', dest_call='ID', via_calls=['MD1DIG', '', ''],
                   text='alt', cmd_poll=(False, False), scheduler_cfg={'repeat_min': 10, 'move': 5})
        draft = dict(getNew_BEACON_cfg())                                          # NOCALL, no text
        self.cfg = FakeCfg([old, draft])

    def test_ba05_update(self):
        ok, errs = ba.update(1, cfg=self.cfg, text='neu', repeat_min=20)
        self.assertEqual((ok, errs), (True, []))
        b = ba.get(1, self.cfg)
        self.assertEqual((b['text'], ba.repeat_min(b), b['scheduler_cfg']['move'], b['via_calls']),
                         ('neu', 20, 5, ['MD1DIG']))
        self.assertEqual(tuple(b['cmd_poll']), (False, False))                      # E1: saved ones stay
        self.assertEqual(len(self.cfg.beacons), 2)                                  # B3: the draft stays
        self.assertEqual(ba.update(1, cfg=self.cfg, dest_call='?')[1], ['dest_call'])
        self.assertEqual(ba.get(1, self.cfg)['dest_call'], 'ID')                    # refused: unchanged
        self.assertEqual(ba.update(5, cfg=self.cfg, text='x'), (False, ['nr']))
        with self.assertRaises(TypeError):
            ba.update(1, cfg=self.cfg, colour='red')

    def test_ba06_enable_delete_apply(self):
        self.assertEqual(ba.set_enabled(2, False, cfg=self.cfg), (True, []))         # a draft can be switched
        self.assertFalse(self.cfg.beacons[1]['is_enabled'])
        self.assertEqual(ba.delete(1, cfg=self.cfg), (True, []))
        self.assertEqual([b['nr'] for b in ba.list_beacons(self.cfg)], [1])
        self.assertEqual(ba.delete(3, cfg=self.cfg), (False, ['nr']))
        core = SimpleNamespace(reinits=[], reinit_beacon_task=lambda: core.reinits.append(1))
        self.assertTrue(ba.apply(core, cfg=self.cfg))
        self.assertEqual((core.reinits, self.cfg.saves), ([1], 1))

    def test_ba07_parallel_writers_lose_nothing(self):
        cfg = FakeCfg()
        threads = [threading.Thread(target=ba.create, kwargs=dict(cfg=cfg, **_new(text=f't{i}'))) for i in range(20)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(b['text'] for b in cfg.beacons), sorted(f't{i}' for i in range(20)))

    def test_ba09_core_import_without_gui(self):
        """ CLI and headless import the API: no gui/tkinter/matplotlib, no import cycle over cli """
        import subprocess
        import sys
        code = ("import sys, schedule.beacon_api as ba; ba.normalize({'via_calls': ['md1dig', '']}); "
                "bad = [m for m in sys.modules if m == 'gui' or m.startswith(('gui.', 'tkinter', 'matplotlib'))]; "
                "print(bad); sys.exit(1 if bad else 0)")
        res = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, timeout=60)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)


class OriginTest(unittest.TestCase):
    def test_ba10_origin_and_limit(self):
        """ CLI>SCHEDULER-7: origin kept, at most origin_max per origin and port, update cannot change it """
        cfg = FakeCfg()
        for _i in range(3):
            self.assertTrue(ba.create(cfg=cfg, origin='cli:MD1XXX', origin_max=3, **_new())[0])
        self.assertEqual(ba.create(cfg=cfg, origin='cli:MD1XXX', origin_max=3, **_new()), (False, ['origin_max']))
        self.assertTrue(ba.create(cfg=cfg, origin='cli:MD1XXX', origin_max=3, **_new(port_id=0))[0])
        self.assertTrue(ba.create(cfg=cfg, origin='cli:MD2XXX', origin_max=3, **_new())[0])
        self.assertEqual((ba.count_origin('cli:MD1XXX', cfg=cfg), ba.count_origin('cli:MD1XXX', 1, cfg)), (4, 3))
        self.assertEqual(ba.get(1, cfg)['origin'], 'cli:MD1XXX')
        with self.assertRaises(TypeError):
            ba.update(1, cfg=cfg, origin='gui')
        ba.update(1, cfg=cfg, text='neu')
        self.assertEqual(ba.get(1, cfg)['origin'], 'cli:MD1XXX')
        self.assertIs(ba.LOCK, ba._LOCK)

    def test_ba11_origin_prefix(self):
        """ CLI-8: 3 CLI beacons per port over all CLI callers """
        cfg = FakeCfg([dict(getNew_BEACON_cfg(), port_id=1, origin=None)])
        lim = dict(origin_max=3, origin_prefix='cli:')
        for call in ('MD1XXX', 'MD2XXX', 'MD3XXX'):
            self.assertTrue(ba.create(cfg=cfg, origin=f'cli:{call}', **lim, **_new())[0])
        self.assertEqual(ba.create(cfg=cfg, origin='cli:MD4XXX', **lim, **_new()), (False, ['origin_max']))
        self.assertTrue(ba.create(cfg=cfg, origin='cli:MD4XXX', **lim, **_new(port_id=0))[0])
        self.assertEqual((ba.count_origin(prefix='cli:', cfg=cfg), ba.count_origin(port_id=1, prefix='cli:', cfg=cfg)),
                         (4, 3))


class _Var:
    def __init__(self, value):
        self.value = value

    def get(self, *_a):
        return self.value

    def set(self, value):
        self.value = value


class GuiB3Test(unittest.TestCase):
    def test_ba08_nocall_tab_is_saved(self):
        """ B3: a tab on NOCALL used to vanish at the next OK """
        from unittest import mock
        from gui.settings import guiBeaconSettings as gbs
        tabs = []
        for own in ('MD1XXX', 'NOCALL'):
            tab = SimpleNamespace(
                beacon=getNew_BEACON_cfg(), from_select_var=_Var(own), call=_Var('BEACON'), via=_Var(''),
                aprs_check_var=_Var(1), pool_check_var=_Var(1), port_select_var=_Var('1'),
                intervall_var=_Var('30'), move_var=_Var('0'), b_text_ent=SimpleNamespace(get=lambda *_a: 'x\n'),
                be_txt_filename_var=_Var(''), beacon_type_var=_Var('Text'), need_reinit=lambda: False)
            tabs.append(tab)
        win = SimpleNamespace(tab_list=tabs, _need_reinit=False,
                              tabControl=SimpleNamespace(tab=lambda *_a, **_k: None))
        saved = []
        tx = SimpleNamespace(set_Beacon_tasks=saved.append)        # the settings window's config transaction
        block = mock.MagicMock()
        block.__enter__.return_value = tx
        with mock.patch.object(gbs, 'cfg_tx', return_value=block):
            gbs.BeaconSettings._set_vars(win)
        self.assertEqual([b['own_call'] for b in saved[0]], ['MD1XXX', 'NOCALL'])


if __name__ == '__main__':
    unittest.main()
