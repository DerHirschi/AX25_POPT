"""R71, KOORDINATION>BBS-170 (SECURITY KANN 1 of the SMTP files): KB of PN files per sender and day.

Spec: doc/protokolle/bbs_forward.md 3.9 (PN with files per sender and day), bbs_smtp.md 5. Checks: the setting
(default 2048, 0 = no limit, range, a wrong value named, an old config gets the default); the counter in bytes
over a restart; every way counts the same counter (message center, SMTP); the file once per PN recipient; a
refused or failed sending does not count; the own station and the sysop are free; the tab has the field (never
greyed). Calls invented (MD<n>xxx).
"""
import json
import os
import unittest
from unittest import mock

from bbs import bbs_attach as attach
from bbs import bbs_cfg_check as chk
from cfg.cfg_migrate import merge_defaults
from cfg.default_config import getNew_BBS_cfg
from gui.bbs_gui.bbs_settings import attach_model as am
from test_bbs_attach_bulletin_r69 import Base, fake_bbs
from test_bbs_smtp_attach_r71 import mail, noise, world7
from test_bbs_smtp_r70 import CALL, code, logged_in, send
from tests.display_ok import display_ok

KB = 1024
ROW = dict(from_call='MD1ABC', to_call='MD2XYZ', to_bbs='MD2BBS', typ='P', zip=False)


class Setting(unittest.TestCase):
    def test_default_range_and_check(self):
        self.assertEqual(getNew_BBS_cfg()['attach_pn_day_kb'], 2048)
        self.assertEqual(attach.pn_limit_kb({}), 2048)
        self.assertEqual(attach.pn_limit_kb({'attach_pn_day_kb': 0}), 0)
        self.assertEqual(attach.pn_limit_kb({'attach_pn_day_kb': 10 ** 9}), 65536)
        self.assertEqual(attach.pn_limit_kb({'attach_pn_day_kb': True}), 2048)
        self.assertEqual(chk.check_attach({'attach_pn_day_kb': 70000})[0][:2], ('attach_pn_day_kb', 'bbs_err_range'))
        self.assertEqual(chk.check_attach({'attach_pn_day_kb': '5'})[0][:2], ('attach_pn_day_kb', 'bbs_err_number'))
        self.assertEqual(chk.check_attach({'attach_pn_day_kb': 0}), [])

    def test_old_config_gets_the_default(self):
        old = {k: v for k, v in getNew_BBS_cfg().items() if k != 'attach_pn_day_kb'}
        self.assertEqual(merge_defaults(getNew_BBS_cfg(), old)['attach_pn_day_kb'], 2048)

    def test_model_and_tab_of(self):
        from gui.bbs_gui.bbs_settings.bbs_settings_save import tab_of
        self.assertIn('attach_pn_day_kb', am.FIELDS)
        self.assertEqual(am.form_from_cfg({})['attach_pn_day_kb'], '2048')
        new, errors = am.collect({}, {'attach_pn_day_kb': ' 512 '})
        self.assertEqual((new['attach_pn_day_kb'], errors), (512, []))
        self.assertEqual(am.collect({}, {'attach_pn_day_kb': '-1'})[1][0][0], 'attach_pn_day_kb')
        self.assertEqual(tab_of('attach_pn_day_kb'), 'attach_settings')


class Counter(Base):
    def test_bytes_over_a_restart(self):
        bbs = fake_bbs()
        attach.pn_add(bbs, 'MD1ABC-7', 3_000_000)
        attach.pn_add(bbs, 'MD1ABC', 5)
        self.assertEqual(attach.pn_day_count(fake_bbs()).used('MD1ABC'), 3_000_005)     # a new BBS object
        with open(os.path.join(self.tmp, attach.PN_DAY_FILE), encoding='utf-8') as f:
            self.assertEqual(list(json.load(f)), ['MD1ABC'])
        self.assertEqual(attach.bl_day_count(bbs).used('MD1ABC'), 0)                      # an own file

    def test_damaged_file_put_aside_with_a_warning(self):
        """ SECURITY>KOORDINATION-441 KANN 1: never overwritten silently """
        from cfg.logger_config import BBS_LOG
        for name, raw in ((attach.PN_DAY_FILE, '{kaputt'), (attach.BL_DAY_FILE, '[1, 2]')):
            path = os.path.join(self.tmp, name)
            with open(path, 'w', encoding='utf-8') as f:
                f.write(raw)
            count = attach.BlDayCount(self.tmp, name)
            with self.assertLogs(BBS_LOG, level='WARNING') as logs:
                self.assertEqual(count.used('MD1ABC'), 0)
            self.assertIn('.bad', logs.output[0])
            with open(path + '.bad', encoding='utf-8') as f:
                self.assertEqual(f.read(), raw)                         # kept as it was
            self.assertFalse(os.path.exists(path))
            count.add('MD1ABC', n=5)
            self.assertEqual(attach.BlDayCount(self.tmp, name).used('MD1ABC'), 5)

    def test_check(self):
        bbs = fake_bbs({'attach_pn_day_kb': 4})
        attach.pn_check(bbs, bbs.get_pms_cfg(), 'MD1ABC', 4 * KB)
        attach.pn_add(bbs, 'MD1ABC', 3 * KB)
        with self.assertRaises(attach.AttachError) as err:
            attach.pn_check(bbs, bbs.get_pms_cfg(), 'MD1ABC', KB + 1)
        self.assertEqual(err.exception.args[0], attach.PN_DAY)
        attach.pn_check(bbs, bbs.get_pms_cfg(), 'MD3ABC', 4 * KB)                         # another sender
        attach.pn_check(bbs, {'attach_pn_day_kb': 0}, 'MD1ABC', 10 ** 9)                  # 0 = no limit

    def test_own_station_and_sysop_free(self):
        bbs = fake_bbs({'attach_pn_day_kb': 1, 'sysop': 'MD5SYS'})
        bbs._attach_calls = lambda: ['MD6STA']
        for call in ('MD1BBS', 'MD5SYS-2', 'MD6STA'):
            attach.pn_check(bbs, bbs.get_pms_cfg(), call, 100 * KB)
            attach.pn_add(bbs, call, 100 * KB)
            self.assertEqual(attach.pn_day_count(bbs).used(call), 0, call)
        with self.assertRaises(attach.AttachError):
            attach.pn_check(bbs, bbs.get_pms_cfg(), 'MD1ABC', 100 * KB)


class Center(Base):
    def send(self, bbs, **row):
        from bbs.bbs_center_write import BbsCenterWrite
        return BbsCenterWrite(lambda: bbs, own_calls=lambda: ['MD1ABC']).send_7plus(dict(ROW, **row))

    def test_center_counts_and_refuses(self):
        bbs = fake_bbs({'attach_pn_day_kb': 3})
        data = noise(2 * KB)
        self.assertEqual(self.send(bbs, name='a.bin', data=data)[0], attach.OK)
        self.assertEqual(attach.pn_day_count(bbs).used('MD1ABC'), 2 * KB)
        before = bbs.new_msg.call_count
        self.assertEqual(self.send(bbs, name='b.bin', data=data), (attach.PN_DAY, []))
        self.assertEqual(bbs.new_msg.call_count, before)                                  # nothing stored
        self.assertEqual(attach.pn_day_count(bbs).used('MD1ABC'), 2 * KB)                 # refused: not counted

    def test_bulletin_not_counted_as_pn(self):
        bbs = fake_bbs({'attach_pn_day_kb': 1})
        self.assertEqual(self.send(bbs, typ='B', to_call='HAMNET', to_bbs='DEU', name='a.bin', data=b'abc')[0],
                         attach.OK)
        self.assertEqual(attach.pn_day_count(bbs).used('MD1ABC'), 0)

    def test_result_key_has_a_text(self):
        from fnc.str_fnc import get_strTab
        self.assertIn(attach.PN_DAY, attach.RESULT_KEYS)
        for lang in range(11):
            self.assertTrue(get_strTab(attach.PN_DAY, lang, warning=False).strip(), lang)


class Smtp(Base):
    def test_same_counter_once_per_pn_recipient(self):
        ctx, bbs = world7(pms={'attach_pn_day_kb': 5})
        s = logged_in(ctx)
        data = noise(2 * KB)
        self.assertEqual(code(send(s, ['MD2ABC@MD2BBS', 'MD3ABC@MD3BBS'], mail([('a.bin', data)]))), b'250')
        used = attach.pn_day_count(bbs).used(CALL)
        self.assertGreaterEqual(used, 4 * KB)                       # the packed file twice
        self.assertLess(used, 5 * KB)
        reply = send(s, ['MD2ABC@MD2BBS'], mail([('b.bin', data)]))
        self.assertEqual(reply.data, b'452 4.5.3 day limit of PN files reached\r\n')
        self.assertEqual(len(bbs.parts), 2)
        self.assertIn(('cmd_denied', 'day_limit'), [(e[2], e[3].get('reason')) for e in ctx.sec.calls
                                                   if e[0] == 'report'])
        attach.pn_add(bbs, CALL, -5)                                # never below: a negative is no count
        self.assertEqual(attach.pn_day_count(bbs).used(CALL), used)

    def test_failed_parts_not_counted_and_sysop_free(self):
        ctx, bbs = world7(pms={'attach_pn_day_kb': 1})
        bbs.submit_user_7plus = lambda *a, **k: {'ok': False, 'mids': [], 'text_key': 'bbs_err_store'}
        s = logged_in(ctx)
        send(s, ['MD2ABC@MD2BBS'], mail([('a.bin', b'abc')]))
        self.assertEqual(attach.pn_day_count(bbs).used(CALL), 0)
        ctx, bbs = world7(pms={'attach_pn_day_kb': 1, 'sysop': CALL})
        s = logged_in(ctx)
        self.assertEqual(code(send(s, ['MD2ABC@MD2BBS'], mail([('a.bin', noise(4 * KB))]))), b'250')
        self.assertEqual(attach.pn_day_count(bbs).used(CALL), 0)

    def test_bulletin_recipient_not_counted(self):
        ctx, bbs = world7(pms={'attach_pn_day_kb': 1, 'attach_bl_max_kb': 64})
        s = logged_in(ctx)
        with mock.patch.object(attach, 'pn_check') as check:
            self.assertEqual(code(send(s, ['AMSAT@WW'], mail([('a.bin', b'abc')]))), b'250')
        check.assert_not_called()
        self.assertEqual(attach.pn_day_count(bbs).used(CALL), 0)


class Tab(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import tkinter as tk
        if not display_ok():
            raise unittest.SkipTest('no display (use xvfb-run)')
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def test_field_in_the_tab_never_greyed(self):
        from gui.bbs_gui.bbs_settings.guiBBS_Attach_Settings import BBSAttachSettings
        pms = {'user': 'MD1BBS'}
        tab = BBSAttachSettings(self.root, mock.Mock(get_root_pms_cfg=lambda: pms))
        self.addCleanup(tab.destroy)
        self.assertEqual(tab.form_now()['attach_pn_day_kb'], '2048')
        self.assertFalse(tab.has_changes())
        self.assertEqual(len(tab._entries), 3)                     # only the bulletin limits are greyed
        self.assertTrue(all(e.instate(['disabled']) for e in tab._entries))
        tab._vars['attach_pn_day_kb'].set('100')
        self.assertTrue(tab.has_changes())
        self.assertTrue(tab.save_config())
        self.assertEqual(pms['attach_pn_day_kb'], 100)
        tab._vars['attach_pn_day_kb'].set('99999')
        self.assertFalse(tab.save_config())
        self.assertEqual(pms['attach_pn_day_kb'], 100)


if __name__ == '__main__':
    unittest.main()
