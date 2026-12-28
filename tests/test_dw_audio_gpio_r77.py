import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R77 (KOORDINATION>DIREWOLF-31): generated direwolf.conf with an RX and a TX audio device of its own and an
inverted DCD GPIO output. Each device passes [A-Za-z0-9_:,.=-]{1,64} on its own; an old 'A B' in adevice is split,
an old value the new check refuses stays unchanged (with a hint). Nothing here starts a program or touches a pin."""
import unittest

import core.ext_process.direwolf_gen as dwg
from core.ext_process import core_setup
from gui.settings.port_settings import direwolf_model as dm

PORT = {'parm_StationCalls': ['MD1ABC'], 'parm_PortParm': ('127.0.0.1', 10093), 'parm_PortNr': 1}


def _gen(**kw):
    return dwg.new_gen(mycall='MD1ABC', **kw)


def _lines(gen):
    return dwg.build_conf(gen, 10093).splitlines()


class ConfLines(unittest.TestCase):
    def test_factory_unchanged(self):
        g = dwg.new_gen()
        self.assertEqual((g['adevice_out'], g['dcd_invert']), ('', False))
        lines = _lines(_gen())
        self.assertIn('ADEVICE plughw:1,0', lines)
        self.assertFalse([x for x in lines if x.startswith('DCD')])
        self.assertIn('# PTT: none (VOX)', lines)

    def test_rx_and_tx(self):
        self.assertIn('ADEVICE plughw:1,0 plughw:2,0', _lines(_gen(adevice_out='plughw:2,0')))
        self.assertIn('ADEVICE stdin plughw:1,0', _lines(_gen(adevice='stdin', adevice_out='plughw:1,0')))
        # the same device twice: one value
        self.assertIn('ADEVICE plughw:1,0', _lines(_gen(adevice_out='plughw:1,0')))

    def test_gpio_inverted(self):
        lines = _lines(_gen(ptt_type='gpio', ptt_gpio=25, ptt_invert=True, dcd_gpio=24, dcd_invert=True))
        self.assertIn('PTT GPIO -25', lines)
        self.assertIn('DCD GPIO -24', lines)
        lines = _lines(_gen(ptt_type='gpio', ptt_gpio=25, dcd_gpio=24))
        self.assertIn('PTT GPIO 25', lines)
        self.assertIn('DCD GPIO 24', lines)
        # DCD off: no line, inverted or not
        self.assertFalse([x for x in _lines(_gen(dcd_invert=True)) if x.startswith('DCD')])

    def test_parse_reads_the_minus(self):
        info = dwg.parse_conf(dwg.build_conf(_gen(ptt_type='gpio', ptt_gpio=25, ptt_invert=True, dcd_gpio=24,
                                                  dcd_invert=True), 10093))
        self.assertEqual([p for _c, p, _l in info.gpio_pins], [25])
        self.assertEqual([p for _c, p, _l in info.dcd_gpio_pins], [24])

    def test_driven_pins_never_an_input(self):
        inst = dwg.new_instance_cfg(name='dw-port1', conf_mode=dwg.CONF_MODE_POPT, kiss_port=10093,
                                    gen=_gen(ptt_type='gpio', ptt_gpio=25, ptt_invert=True, dcd_gpio=24,
                                             dcd_invert=True))
        self.assertEqual(core_setup.dw_gpio_pins([inst]), {24, 25})


class Check(unittest.TestCase):
    def errors(self, **kw):
        return dwg.check_gen(_gen(**kw), 10093, platform='linux')

    def test_ok(self):
        self.assertEqual(self.errors(adevice='plughw:1,0', adevice_out='plughw:2,0'), [])
        self.assertEqual(self.errors(adevice='UDP:7355'), [])
        self.assertEqual(self.errors(ptt_type='gpio', ptt_gpio=25, dcd_gpio=24, dcd_invert=True), [])

    def test_tx_device_refused(self):
        for bad in ('plughw:2,0 x', 'a#b', 'a\nPTT GPIO 4', 'a@b', 'x' * 65, 'a\tb'):
            with self.subTest(bad=bad):
                self.assertTrue([e for e in self.errors(adevice_out=bad) if e.startswith('gen.adevice_out')])

    def test_rx_device_with_tx_refused(self):
        for bad in ('a b', 'a@b', 'a\nb'):
            with self.subTest(bad=bad):
                self.assertTrue([e for e in self.errors(adevice=bad, adevice_out='plughw:2,0')
                                 if e.startswith('gen.adevice:')])

    def test_old_value_still_starts(self):
        """ stored before R77 in one field: the old rule (nothing new possible) """
        self.assertEqual(self.errors(adevice='1 3'), [])
        self.assertEqual(self.errors(adevice='plughw:1,0@x'), [])
        self.assertTrue(self.errors(adevice='a\nPTT GPIO 4'))
        self.assertTrue(self.errors(adevice='a b c'))

    def test_same_pin(self):
        self.assertTrue([e for e in self.errors(ptt_type='gpio', ptt_gpio=24, dcd_gpio=24, dcd_invert=True)
                         if 'same GPIO' in e])

    def test_dcd_gpio_only_linux(self):
        self.assertTrue(dwg.check_gen(_gen(dcd_gpio=24, dcd_invert=True), 10093, platform='win32'))

    def test_normalize_types(self):
        g = dwg.normalize_gen({'adevice_out': 5, 'dcd_invert': 'yes'})
        self.assertEqual((g['adevice_out'], g['dcd_invert']), ('', False))


class Split(unittest.TestCase):
    def test_split(self):
        self.assertEqual(dwg.split_adevice('plughw:1,0'), ('plughw:1,0', '', True))
        self.assertEqual(dwg.split_adevice('1 3'), ('1', '3', True))
        self.assertEqual(dwg.split_adevice('stdin plughw:1,0'), ('stdin', 'plughw:1,0', True))
        self.assertEqual(dwg.split_adevice('plughw:1,0', 'plughw:2,0'), ('plughw:1,0', 'plughw:2,0', True))

    def test_not_taken_over(self):
        self.assertEqual(dwg.split_adevice('a@b c'), ('a@b c', '', False))
        self.assertEqual(dwg.split_adevice('a@b'), ('a@b', '', False))
        self.assertEqual(dwg.split_adevice('a b c'), ('a b c', '', False))


class Form(unittest.TestCase):
    def inst(self, gen):
        return dwg.new_instance_cfg(name='dw-port1', conf_mode=dwg.CONF_MODE_POPT, kiss_port=10093, gen=gen)

    def test_round_trip(self):
        form = dm.dw_form(self.inst(_gen(adevice_out='plughw:2,0', ptt_type='gpio', ptt_gpio=25, dcd_gpio=24,
                                         dcd_invert=True)))
        self.assertEqual((form['g_adevice'], form['g_adevice_out'], form['g_dcd_invert']),
                         ('plughw:1,0', 'plughw:2,0', True))
        inst, errors = dm.instance_from_form(form, PORT)
        self.assertEqual(errors, [])
        self.assertEqual((inst['gen']['adevice_out'], inst['gen']['dcd_invert']), ('plughw:2,0', True))

    def test_old_pair_split_same_conf(self):
        old = self.inst(_gen(adevice='1 3'))
        form = dm.dw_form(old)
        self.assertEqual((form['g_adevice'], form['g_adevice_out'], form[dm.ADEVICE_OLD_KEY]), ('1', '3', ''))
        inst, errors = dm.instance_from_form(form, PORT)
        self.assertEqual(errors, [])
        self.assertEqual((inst['gen']['adevice'], inst['gen']['adevice_out']), ('1', '3'))
        self.assertEqual(dwg.build_conf(inst['gen'], 10093), dwg.build_conf(old['gen'], 10093))

    def test_old_value_kept_with_hint(self):
        form = dm.dw_form(self.inst(_gen(adevice='plughw:1,0@x')))
        self.assertEqual((form['g_adevice'], form[dm.ADEVICE_OLD_KEY]), ('plughw:1,0@x', 'plughw:1,0@x'))
        inst, errors = dm.instance_from_form(form, PORT)
        self.assertEqual(errors, [])
        self.assertEqual(inst['gen']['adevice'], 'plughw:1,0@x')
        hints = [k for _t, k, _a in dm.conf_hints(form, PORT)]
        self.assertIn('dw_hint_adevice_old', hints)
        # changed by hand: the new rule
        form['g_adevice'] = 'plughw:2,0@y'
        _inst, errors = dm.instance_from_form(form, PORT)
        self.assertEqual([f for f, _k, _a in errors], ['dw_g_adevice'])
        self.assertNotIn('dw_hint_adevice_old', [k for _t, k, _a in dm.conf_hints(form, PORT)])
        # a TX device next to the old value: the new rule too
        form['g_adevice'], form['g_adevice_out'] = 'plughw:1,0@x', 'plughw:2,0'
        _inst, errors = dm.instance_from_form(form, PORT)
        self.assertEqual([f for f, _k, _a in errors], ['dw_g_adevice'])

    def test_new_value_with_at_refused(self):
        form = dm.dw_form(self.inst(_gen()))
        form['g_adevice'] = 'plughw:1,0@x'
        _inst, errors = dm.instance_from_form(form, PORT)
        self.assertEqual([f for f, _k, _a in errors], ['dw_g_adevice'])
        form['g_adevice'], form['g_adevice_out'] = 'plughw:1,0', 'bad value'
        _inst, errors = dm.instance_from_form(form, PORT)
        self.assertEqual([f for f, _k, _a in errors], ['dw_g_adevice_out'])

    def test_preview_says_why(self):
        form = dm.dw_form(self.inst(_gen()))
        form['g_adevice_out'] = 'bad value'
        text, errors = dm.gen_preview(form, PORT)
        self.assertEqual(text, '')
        self.assertTrue(errors[0].startswith('gen.adevice_out'))


def _inst(name='dw-port1', **gen):
    return dwg.new_instance_cfg(name=name, conf_mode=dwg.CONF_MODE_POPT, kiss_port=10093, gen=_gen(**gen))


class RemoteNeedsSystem(unittest.TestCase):
    """ SECURITY>DIREWOLF-30 MUSS 1: the new device fields are part of ext_process 'gen' (cfg/schema LOCAL_FIELDS),
        so from the net any change of them is a FILE_AREAS hit: gui.remote_system (net_admin.cfg_hits) """
    def hits(self, old, new):
        """ (gen is a file-area hit, endpoint hits); the combination rule (CORE-73) may name the other fields of
            the changed entry too """
        from core.ui_port import net_admin
        files, ends = net_admin.cfg_hits('ext_process', [old], [new])
        return ['gen'] if 'gen' in files else files, ends

    def test_new_values_hit(self):
        old = _inst()
        for kw in (dict(adevice_out='plughw:2,0'), dict(dcd_gpio=24), dict(dcd_gpio=24, dcd_invert=True)):
            with self.subTest(kw=kw):
                self.assertEqual(self.hits(old, _inst(**kw)), (['gen'], []))
        self.assertEqual(self.hits(_inst(dcd_gpio=24), _inst(dcd_gpio=24, dcd_invert=True)), (['gen'], []))

    def test_unchanged_no_hit(self):
        old = _inst(adevice_out='plughw:2,0', dcd_gpio=24)
        self.assertEqual(self.hits(old, _inst(adevice_out='plughw:2,0', dcd_gpio=24)), ([], []))

    def test_emptied_hits_too(self):
        """ stricter than asked: 'gen' is one field, emptying a device also needs the switch (fail closed) """
        self.assertEqual(self.hits(_inst(adevice_out='plughw:2,0'), _inst()), (['gen'], []))
        self.assertEqual(self.hits(_inst(dcd_gpio=24), _inst()), (['gen'], []))

    def test_import_never_takes_gen(self):
        from cfg.schema import LOCAL_FIELDS
        self.assertIn('gen', LOCAL_FIELDS['ext_process'])


class OldValueAgainstStored(unittest.TestCase):
    """ SOLL 1 (SECURITY>DIREWOLF-30/-31): 'unchanged' is checked against the stored config
        (cfg/ext_process_cfg.refused_adevice), never by what a client or the form says; a refused value is never
        replaced silently (not the factory device): the whole write is refused, the stored values stay """
    def refused(self, new, old):
        from cfg.ext_process_cfg import refused_adevice, normalize_ext_process_cfg
        return refused_adevice(normalize_ext_process_cfg(new), normalize_ext_process_cfg(old))

    def test_stored_unchanged_kept(self):
        self.assertEqual(self.refused([_inst(adevice='plughw:1,0@x', dcd_gpio=24)], [_inst(adevice='plughw:1,0@x')]),
                         [])

    def test_set_new_refused(self):
        self.assertEqual(self.refused([_inst(adevice='plughw:1,0@x')], [_inst(adevice='plughw:2,0')]), ['dw-port1'])
        self.assertEqual(self.refused([_inst(adevice='plughw:1,0@x')], []), ['dw-port1'])      # new / import
        # another instance's old value does not count
        self.assertEqual(self.refused([_inst('b', adevice='plughw:1,0@x')], [_inst('a', adevice='plughw:1,0@x')]),
                         ['b'])
        # next to a TX device
        self.assertEqual(self.refused([_inst(adevice='plughw:1,0@x', adevice_out='plughw:2,0')],
                                      [_inst(adevice='plughw:1,0@x')]), ['dw-port1'])

    def test_valid_values_pass(self):
        for kw in (dict(adevice='1 3'), dict(adevice='plughw:1,0', adevice_out='plughw:2,0'), dict()):
            with self.subTest(kw=kw):
                self.assertEqual(self.refused([_inst(**kw)], [_inst(adevice='a@b')]), [])

    def test_setter_refuses_never_resets(self):
        from cfg.popt_config import POPT_CFG
        from cfg import cfg_mirror
        saved = POPT_CFG._config.get('ext_process')
        try:
            POPT_CFG._config['ext_process'] = [_inst(adevice='plughw:1,0@x')]
            self.assertIsNot(POPT_CFG.set_ext_process_cfg([_inst(adevice='plughw:1,0@x', dcd_gpio=24)]), False)
            self.assertEqual(POPT_CFG.get_ext_process_cfg()[0]['gen']['dcd_gpio'], 24)
            # another invalid old-form value: refused, the stored old one stays - never plughw:1,0
            self.assertIs(POPT_CFG.set_ext_process_cfg([_inst(adevice='plughw:9,9@y', dcd_gpio=5)]), False)
            gen = POPT_CFG.get_ext_process_cfg()[0]['gen']
            self.assertEqual((gen['adevice'], gen['dcd_gpio']), ('plughw:1,0@x', 24))
            # cfg.set reports it (the area setter refused)
            self.assertIs(cfg_mirror._apply(POPT_CFG, 'ext_process', [_inst(adevice='plughw:9,9@y')]), False)
            self.assertEqual(POPT_CFG.get_ext_process_cfg()[0]['gen']['adevice'], 'plughw:1,0@x')
        finally:
            POPT_CFG._config['ext_process'] = saved if saved is not None else []

    def test_new_instance_paths_refuse(self):
        from core.ext_process import direwolf_setup as ds
        port = dict(PORT, parm_PortParm=('127.0.0.1', 10093))
        _inst_cfg, errors = ds.new_port_instance(port, '/usr/bin/direwolf', check_files=False, adevice='a@b')
        self.assertTrue([e for e in errors if e.startswith('gen.adevice')])
        _inst_cfg, errors = ds.new_port_instance(port, '/usr/bin/direwolf', check_files=False, adevice='1 3')
        self.assertEqual(errors, [])


class PinsAcrossPorts(unittest.TestCase):
    """ SOLL 2: the DCD output pin counts like the PTT pin: never a GPIO input of a port, never switched by the
        remote GPIO, and a second instance on the same pin gets a hint in the window """
    def test_dcd_input_of_another_port_refused(self):
        from poptGPIO import edge_service as es
        pins = core_setup.dw_gpio_pins([_inst(dcd_gpio=24, dcd_invert=True)])
        self.assertEqual(es.dcd_pin_problems(2, 24, {}, dw_pins=pins), ['dire_wolf'])
        self.assertEqual(es.dcd_pin_problems(2, 23, {}, dw_pins=pins), [])

    def test_clash_between_instances(self):
        other = _inst('dw-port2', ptt_type='gpio', ptt_gpio=24)
        form = dm.dw_form(_inst(dcd_gpio=24, dcd_invert=True))
        self.assertEqual(dm.gpio_clash_hints(form, [other]), [('down', 'dw_hint_gpio_clash', (24, 'dw-port2'))])
        form['g_dcd_gpio'] = '23'
        self.assertEqual(dm.gpio_clash_hints(form, [other]), [])
        # the own stored instance and an own-conf instance are not compared here
        self.assertEqual(dm.gpio_clash_hints(dm.dw_form(_inst(ptt_type='gpio', ptt_gpio=24)),
                                             [_inst(ptt_type='gpio', ptt_gpio=24)]), [])
        form = dm.dw_form(_inst(ptt_type='gpio', ptt_gpio=24))
        form['conf_mode'] = dwg.CONF_MODE_OWN
        self.assertEqual(dm.gpio_clash_hints(form, [other]), [])


class _RefusingCfg:
    """ a config whose set_ext_process_cfg refuses (as Main_CFG does for a refused audio value) """
    def __init__(self, stored=None):
        self.stored = list(stored or [])
        self.calls = 0

    def get_ext_process_cfg(self):
        return [dict(i) for i in self.stored]

    def set_ext_process_cfg(self, value):
        self.calls += 1
        return False


class RefusalReported(unittest.TestCase):
    """ KOORDINATION after SECURITY>DIREWOLF-32 KANN: a False of set_ext_process_cfg is never taken as stored """
    def test_store_port_instance_raises(self):
        from core.ext_process import direwolf_setup as ds
        cfg = _RefusingCfg()
        with self.assertRaises(ds.InstanceRefused):
            ds.store_port_instance(cfg, _inst(adevice='a@b'))
        self.assertEqual(cfg.calls, 1)

    def test_dialog_save_raises(self):
        form = dict(direwolf=dm.dw_form(_inst()))
        with self.assertRaises(dm.InstanceRefused):
            dm.save_instance(form, _RefusingCfg(), PORT)

    def test_import_reports(self):
        from cfg import cfg_transfer as ct
        cfg = _RefusingCfg()
        cfg.get_CFG_by_key = lambda key: []
        self.assertEqual(ct._write_section(cfg, 'extproc', {'ext_process': [_inst(adevice='a@b')]}),
                         [ct.EXT_PROCESS_REFUSED])
        cfg.set_ext_process_cfg = lambda value: None        # stored: nothing to report
        self.assertEqual(ct._write_section(cfg, 'extproc', {'ext_process': [_inst()]}), [])

    def test_tab_stops_and_shows(self):
        """ the port tab catches it before the port values change (source check: the window needs a display) """
        import inspect
        from gui.settings.port_settings import tab
        src = inspect.getsource(tab)
        i = src.index('except direwolf_model.InstanceRefused')
        j = src.index('self.port_setting.update(new_cfg)', i)
        self.assertIn('self._show_errors()', src[i:j])
        self.assertIn('return False', src[i:j])


class Texts(unittest.TestCase):
    def test_all_languages(self):
        from cfg.string_tab_direwolf import _DE_EN, _TR_DIREWOLF
        for key in ('dw_g_adevice_out', 'dw_g_adevice_out_tip', 'dw_g_dcd_invert', 'dw_hint_adevice_old',
                    'dw_audio_found_out', 'dw_hint_gpio_clash'):
            with self.subTest(key=key):
                self.assertEqual(len(_DE_EN[key]), 2)
                self.assertEqual(len(_TR_DIREWOLF[key]), 9)
                self.assertTrue(all(t.strip() for t in _DE_EN[key] + _TR_DIREWOLF[key]))
        for text in _DE_EN['dw_hint_adevice_old'] + _TR_DIREWOLF['dw_hint_adevice_old']:
            self.assertEqual(text.count('{}'), 1)


if __name__ == '__main__':
    unittest.main()
