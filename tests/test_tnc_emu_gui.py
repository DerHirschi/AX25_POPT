"""DEV-TNC T8: port settings of the TNC2 emulator (Tk-free model, view smoke test, texts)."""
import os
import unittest

from cfg.string_tab_tnc2emu import STR_TABLE_TNC2EMU
from gui.settings.port_settings import tnc2emu_model as m
from tests.display_ok import display_ok

PORTS = {
    1: {'parm_PortTyp': 'KISSTCP', 'parm_PortName': 'VHF', 'parm_StationCalls': ['MD1POP']},
    2: {'parm_PortTyp': 'TELNET', 'parm_PortName': 'TN'},
    9: {'parm_PortTyp': 'TNC2-EMU', 'parm_PortName': 'TF'},
}


def good_form(**kw):
    form = m.tnc2emu_form({'radio_port': 1, 'mycalls': ['MD1ABC']}, PORTS)
    form.update(kw)
    return form


class Store:
    """ the part of POPT_CFG that apply_mycalls uses """

    def __init__(self, stations=None):
        self.ports = {k: dict(v) for k, v in PORTS.items()}
        self.stations = dict(stations or {})

    def get_port_CFG_fm_id(self, port_id):
        return dict(self.ports.get(port_id, {}))

    def set_port_CFG_fm_id(self, port_id, cfg):
        self.ports[port_id] = dict(cfg)

    def get_stat_CFGs(self):
        return dict(self.stations)

    def set_stat_CFG_fm_conf(self, conf):
        self.stations[conf['stat_parm_Call']] = dict(conf)


class TestModel(unittest.TestCase):
    def test_choices_skip_virtual_and_self(self):
        self.assertEqual(m.radio_port_choices(PORTS, 9), ['1: VHF'])

    def test_choices_skip_mesh_ports(self):
        """ review R20a SOLL-2: mesh ports carry no AX.25 links """
        ports = dict(PORTS)
        ports[5] = dict(parm_PortTyp='MESHTASTIC', parm_PortName='LORA')
        ports[6] = dict(parm_PortTyp='MESHCORE', parm_PortName='MC')
        self.assertEqual(m.radio_port_choices(ports, 9), ['1: VHF'])
        self.assertEqual(m.match_choice('1', ['1: VHF']), '1: VHF')
        self.assertEqual(good_form()['radio_port'], '1: VHF')

    def test_round_trip(self):
        cfg, errors = m.collect(good_form(channels='4', mycalls='md1abc md1abc-2', start_mode='host'),
                                port_ids=[1], own_id=9, whitelist_active=False)
        self.assertEqual(errors, [])
        self.assertEqual((cfg['radio_port'], cfg['channels'], cfg['mycalls'], cfg['start_mode']),
                         (1, 4, ['MD1ABC', 'MD1ABC-2'], 'host'))
        self.assertEqual(m.tnc2emu_form(cfg, PORTS)['mycalls'], 'MD1ABC MD1ABC-2')

    def test_errors(self):
        form = good_form(tcp_port='x', tcp_bind='0.0.0.0', radio_port='', channels='30',
                         mycalls='MD1ABC NOCALL', resync_timeout='-1')
        _cfg, errors = m.collect(form, port_ids=[1], own_id=9, whitelist_active=False)
        self.assertEqual([e[:2] for e in errors], [
            ('tcp_port', 't2e_err_number'), ('tcp_bind', 't2e_err_bind'), ('radio_port', 't2e_err_radio'),
            ('channels', 't2e_err_range'), ('mycalls', 't2e_err_call'), ('resync_timeout', 't2e_err_range')])
        self.assertEqual(m.collect(good_form(tcp_bind='0.0.0.0'), [1], 9, whitelist_active=True)[1], [])

    def test_bind_without_core_answer(self):
        # R61: no answer of the core (no CORE_KEY, no argument): the bind is refused and the text says why;
        # the GUI does not ask the security system itself
        from unittest import mock
        with mock.patch('ax25.ax25_ports.tnc_emu.transport.whitelist_active', return_value=True):
            errors = m.collect(good_form(tcp_bind='0.0.0.0'), [1], 9)[1]
        self.assertEqual(errors, [('tcp_bind', 't2e_err_bind_nocore', ())])
        self.assertIn('t2e_err_bind_nocore', STR_TABLE_TNC2EMU)
        self.assertEqual(m.collect(dict(good_form(tcp_bind='0.0.0.0'), **{m.CORE_KEY: {'whitelist_active': True}}),
                                   [1], 9)[1], [])
        self.assertEqual(m.collect(good_form(), [1], 9)[1], [])           # 127.0.0.1 needs no answer

    def test_serial_and_pty(self):
        _cfg, errors = m.collect(good_form(transport='serial', ser_dev='', ser_baud='300', ser_format='9X'),
                                 [1], 9, False)
        self.assertEqual([e[0] for e in errors], ['ser_dev', 'ser_baud', 'ser_format'])
        _cfg, errors = m.collect(good_form(transport='pty', pty_link='tnc0'), [1], 9, False)
        self.assertEqual([e[0] for e in errors], ['pty_link'])

    def test_valid_call(self):
        for call in ('MD1ABC', 'MD1ABC-15', 'DB0XYZ-1'):
            self.assertTrue(m.valid_call(call), call)
        for call in ('NOCALL', 'MD1ABC-16', 'MD1ABC-01', 'MD', 'MD1ABCDE', 'MD-1ABC'):
            self.assertFalse(m.valid_call(call), call)

    def test_hints(self):
        self.assertEqual(m.transport_hint({'transport': 'tcp', 'tcp_bind': '127.0.0.1'}),
                         ('wait', 't2e_hint_tcp_local'))
        self.assertEqual(m.transport_hint({'transport': 'pty'})[1], 't2e_hint_pty')
        self.assertEqual(m.kiss_hint({'kiss_mode': 'bridge'})[1], 't2e_hint_bridge')

    def test_apply_mycalls(self):
        store = Store({'MD1OLD': {'stat_parm_Call': 'MD1OLD', 'stat_parm_cli': 'TNC'}})
        parm = {'radio_port': 1, 'mycalls': ['MD1ABC', 'MD1OLD']}
        self.assertEqual(m.apply_mycalls(store, parm, dict, dry_run=True), [])
        self.assertNotIn('MD1ABC', store.stations)                      # dry run changes nothing
        self.assertEqual(m.apply_mycalls(store, parm, dict), [])
        self.assertEqual(store.stations['MD1ABC']['stat_parm_cli'], 'TNC')
        self.assertEqual(store.ports[1]['parm_StationCalls'], ['MD1POP', 'MD1ABC', 'MD1OLD'])

    def test_call_of_other_station_refused(self):
        store = Store({'MD1POP': {'stat_parm_Call': 'MD1POP', 'stat_parm_cli': 'NODE'}})
        errors = m.apply_mycalls(store, {'radio_port': 1, 'mycalls': ['MD1POP']}, dict)
        self.assertEqual(errors, [('mycalls', 't2e_err_call_used', ('MD1POP', 'NODE'))])
        self.assertEqual(m.apply_mycalls(store, {'radio_port': 5, 'mycalls': ['MD1ABC']}, dict)[0][1],
                         't2e_err_radio')


class TestTexts(unittest.TestCase):
    def test_every_key_used_exists_in_eleven_languages(self):
        import re
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        used = set()
        for name in ('tnc2emu_model.py', 'tnc2emu_views.py'):
            with open(os.path.join(here, 'gui', 'settings', 'port_settings', name), encoding='utf-8') as f:
                used |= set(re.findall(r"'(t2e_[a-z0-9_]+)'", f.read()))
        self.assertFalse(used - set(STR_TABLE_TNC2EMU), used - set(STR_TABLE_TNC2EMU))
        for key, row in STR_TABLE_TNC2EMU.items():
            self.assertEqual(len(row), 11, key)
            self.assertEqual(row[0].count('{}'), row[1].count('{}'), key)


@unittest.skipUnless(display_ok(), 'no display')
class TestView(unittest.TestCase):
    def test_build_sync_errors(self):
        import tkinter as tk
        from gui.settings.port_settings.tnc2emu_views import Tnc2EmuView
        root = tk.Tk()
        try:
            texts = {k: v[1] for k, v in STR_TABLE_TNC2EMU.items()}
            form = good_form()
            changes = []
            view = Tnc2EmuView(root, form, texts.get, ['1: VHF'], on_change=lambda: changes.append(1))
            view.frame.pack()
            root.update_idletasks()
            view._vars['channels'].set('5')
            view._vars['transport'].set(texts['t2e_tr_serial'])
            view._show_transport()
            self.assertTrue(changes)
            out = view.sync()
            self.assertIs(out, form)
            self.assertEqual((form['channels'], form['transport'], form['radio_port']), ('5', 'serial', '1: VHF'))
            lines = view.set_errors([('channels', 't2e_err_range', (1, 27))])
            self.assertEqual(lines, ['Channels: allowed 1 to 27'])
        finally:
            root.destroy()

    def test_terminal_button_only_with_callback(self):
        """ PRIO 35: 'Open terminal' on the port page; no button for a new, unsaved port (no callback) """
        import tkinter as tk
        from tkinter import ttk
        from gui.settings.port_settings.tnc2emu_views import Tnc2EmuView
        root = tk.Tk()
        try:
            texts = {k: v[1] for k, v in STR_TABLE_TNC2EMU.items()}

            def buttons(view):
                return [w for w in view.frame.winfo_children() if isinstance(w, ttk.Button)]
            opened = []
            view = Tnc2EmuView(root, good_form(), texts.get, ['1: VHF'], on_terminal=lambda: opened.append(1))
            (button,) = buttons(view)
            self.assertEqual(button.cget('text'), 'Open terminal')
            button.invoke()
            self.assertEqual(opened, [1])
            self.assertEqual(buttons(Tnc2EmuView(root, good_form(), texts.get, ['1: VHF'])), [])
        finally:
            root.destroy()


if __name__ == '__main__':
    unittest.main()


class TestRadioHint(unittest.TestCase):
    """ user report 21.12.: virtual KISS mode without radio port - the hint says why and what to do """
    def test_hint_and_error_key(self):
        from gui.settings.port_settings import tnc2emu_model as tm
        self.assertEqual(tm.radio_hint([]), ('down', 't2e_hint_no_radio'))
        self.assertEqual(tm.radio_hint(['1: KISS']), ('up', 't2e_hint_radio'))
        self.assertEqual(tm.radio_error_key([]), 't2e_err_no_radio')
        self.assertEqual(tm.radio_error_key(['1: KISS']), 't2e_err_radio')

