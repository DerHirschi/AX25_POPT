import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
B25 (R82/R83, DEV-AX25 AX25>GUI-2-12, B-0587, KOORDINATION>GUI-2-163): the port dialog shows the new device keys -
serial line format parm_serial_bytesize / parity / stopbits / rtscts / write_timeout (KISS serial, 6PACK), the KISS
serial waits parm_kiss_banner_wait / parm_kiss_close_wait and parm_tcp_send_timeout (KISS TCP, Dire Wolf; not
AGWPE). Unchanged values stay as stored (byte-identical save); out of the limits or the choices: an error. A saved
port that changes its type keeps its channel access values; the tab only offers the new type's factory values.
Tk-free model tests and the real tab (xvfb, the rooms of test_gui_port_settings_scroll).
"""
import unittest

from ax25.ax25_ports.port_limits import PORT_LIMITS
from cfg.default_config import getNew_port_cfg
from gui.settings.port_settings import device_model as D
from gui.settings.port_settings import model as M
from test_gui_port_settings_scroll import _Tk, ROOMS

B25_KEYS = ('parm_serial_bytesize', 'parm_serial_parity', 'parm_serial_stopbits', 'parm_serial_rtscts',
            'parm_serial_write_timeout', 'parm_kiss_banner_wait', 'parm_kiss_close_wait', 'parm_tcp_send_timeout')


def _apply(cfg, choice, **changes):
    form = dict(D.form_of(cfg), **changes)
    new, errors = dict(cfg), []
    D.apply_to_cfg(new, cfg, form, errors, choice)
    return new, errors


class TestModel(unittest.TestCase):
    def test_groups_per_type(self):
        want = {'KISSSER': {D.GROUP_FORMAT, D.GROUP_KISS_WAIT}, '6PACK': {D.GROUP_FORMAT},
                'KISSTCP': {D.GROUP_TCP_SEND}, 'DIREWOLF': {D.GROUP_TCP_SEND}, 'AGWPE-TCP': set(),
                'AXIP': set(), 'AX25KERNEL': set(), 'TELNET': set()}
        b25 = {D.GROUP_FORMAT, D.GROUP_KISS_WAIT, D.GROUP_TCP_SEND}
        for choice, groups in want.items():
            self.assertEqual(D.groups(choice) & b25, groups, choice)

    def test_factory_values_as_before(self):
        form = D.form_of({})
        self.assertEqual((form['serial_bytesize'], form['serial_parity'], form['serial_stopbits']), ('8', 'N', '1'))
        self.assertEqual((form['serial_rtscts'], form['serial_write_timeout']), (False, '0'))
        self.assertEqual((form['kiss_banner_wait'], form['kiss_close_wait'], form['tcp_send']), ('1000', '2000', '200'))
        base = getNew_port_cfg()
        for key in B25_KEYS:
            self.assertEqual(D.DEFAULTS[key], base[key], key)       # the dialog's defaults are the config's

    def test_unchanged_saves_identical(self):
        for cfg in ({}, {'parm_serial_bytesize': 8, 'parm_serial_stopbits': '1'},
                    {'parm_serial_parity': 'X', 'parm_kiss_close_wait': 99999}):     # an old hand edit
            for choice in ('KISSSER', '6PACK', 'KISSTCP'):
                new, errors = _apply(cfg, choice)
                self.assertEqual((new, errors), (cfg, []), (cfg, choice))

    def test_changes_written_with_their_types(self):
        new, errors = _apply({}, 'KISSSER', serial_bytesize='7', serial_parity='E', serial_stopbits='1.5',
                             serial_rtscts=True, serial_write_timeout='12', kiss_banner_wait='0',
                             kiss_close_wait='500')
        self.assertEqual(errors, [])
        self.assertEqual({k: new[k] for k in B25_KEYS if k in new},
                         dict(parm_serial_bytesize=7, parm_serial_parity='E', parm_serial_stopbits='1.5',
                              parm_serial_rtscts=True, parm_serial_write_timeout=12, parm_kiss_banner_wait=0,
                              parm_kiss_close_wait=500))
        new, errors = _apply({}, 'KISSTCP', tcp_send='5000', serial_bytesize='7')
        self.assertEqual((new, errors), ({'parm_tcp_send_timeout': 5000}, []))    # the serial part not shown

    def test_errors(self):
        for field, key in (('serial_write_timeout', 'parm_serial_write_timeout'),
                           ('kiss_banner_wait', 'parm_kiss_banner_wait'), ('kiss_close_wait', 'parm_kiss_close_wait'),
                           ('tcp_send', 'parm_tcp_send_timeout')):
            low, high = PORT_LIMITS[key]
            choice = 'KISSTCP' if field == 'tcp_send' else 'KISSSER'
            _new, errors = _apply({}, choice, **{field: str(high + 1)})
            self.assertEqual(errors, [(field, 'tn_err_range', (low, high))], field)
            _new, errors = _apply({}, choice, **{field: 'x'})
            self.assertEqual(errors, [(field, 'tn_err_number', ())], field)
        _new, errors = _apply({}, '6PACK', serial_parity='Q')
        self.assertEqual(errors, [('serial_parity', 'pset_err_choice', ('N, E, O, M, S',))])

    def test_keys_of_groups(self):
        self.assertLessEqual(set(B25_KEYS) - {'parm_tcp_send_timeout', 'parm_kiss_banner_wait',
                                              'parm_kiss_close_wait'},
                             M.keys_of_groups({D.GROUP_FORMAT}))
        self.assertEqual(M.keys_of_groups({D.GROUP_TCP_SEND}), {'parm_tcp_send_timeout'})
        self.assertEqual(M.keys_of_groups({D.GROUP_KISS_WAIT}), {'parm_kiss_banner_wait', 'parm_kiss_close_wait'})

    def test_type_change_hint(self):
        saved = dict(parm_kiss_TXD=30, parm_kiss_Pers=63, parm_kiss_Slot=10, parm_kiss_Tail=10)
        self.assertEqual(D.type_change_hint('KISSTCP', 'KISSSER', saved),
                         {'parm_kiss_TXD': 50, 'parm_kiss_Tail': 15})
        self.assertEqual(D.type_change_hint('KISSTCP', 'KISSTCP', saved), {})
        self.assertEqual(D.type_change_hint('KISSSER', 'AXIP', saved), {})      # no table: nothing to offer
        self.assertEqual(D.type_change_hint(M.defaults_type('KISSSER'), M.defaults_type('DIREWOLF'),
                                            dict(saved, parm_kiss_TXD=50)), {'parm_kiss_TXD': 30})

    def test_texts_in_every_language(self):
        from cfg.string_tab import STR_TABLE
        for key in list(D.FIELD_LABELS.values())[2:] + ['pset_err_choice', 'pset_serial_format_tip',
                                                        'pset_serial_rtscts_tip', 'pset_type_access_hint',
                                                        'pset_type_access_apply']:
            self.assertEqual(len(STR_TABLE[key]), 11, key)
        for key in ('pset_serial_write_timeout', 'pset_kiss_banner_wait', 'pset_kiss_close_wait', 'pset_tcp_send'):
            self.assertIn(key + '_tip', STR_TABLE)


class TestTab(_Tk):
    def test_fields_per_type_and_save(self):
        for typ, fields in (('KISSSER', ('serial_bytesize', 'serial_parity', 'serial_stopbits', 'serial_rtscts',
                                         'serial_write_timeout', 'kiss_banner_wait', 'kiss_close_wait')),
                            ('6PACK', ('serial_bytesize', 'serial_parity', 'serial_stopbits', 'serial_rtscts',
                                       'serial_write_timeout')),
                            ('KISSTCP', ('tcp_send',)), ('AGWPE-TCP', ())):
            with self.subTest(typ=typ):
                top = self.window(*ROOMS[0])
                tab = self.tab_in(top, typ)
                b25 = {'serial_bytesize', 'serial_parity', 'serial_stopbits', 'serial_rtscts', 'serial_write_timeout',
                       'kiss_banner_wait', 'kiss_close_wait', 'tcp_send'}
                self.assertEqual(b25 & set(tab._vars), set(fields), typ)
                stored = dict(tab.port_setting)
                tab._sync_form()
                new, errors = M.collect(tab.port_setting, tab._form)
                self.assertEqual(errors, [])
                self.assertEqual({k: new.get(k) for k in B25_KEYS}, {k: stored.get(k) for k in B25_KEYS})
                if 'tcp_send' in fields:
                    tab._vars['tcp_send'].set('900')
                if 'serial_parity' in fields:
                    tab._vars['serial_parity'].set('E')
                if 'kiss_close_wait' in fields:
                    tab._vars['kiss_close_wait'].set('750')
                tab._sync_form()
                new, errors = M.collect(tab.port_setting, tab._form)
                self.assertEqual(errors, [])
                if typ == 'KISSTCP':
                    self.assertEqual(new['parm_tcp_send_timeout'], 900)
                if typ == 'KISSSER':
                    self.assertEqual((new['parm_serial_parity'], new['parm_kiss_close_wait']), ('E', 750))
                if typ == '6PACK':
                    self.assertEqual(new['parm_serial_parity'], 'E')
                    self.assertNotIn('parm_kiss_close_wait', set(new) - set(stored))
                top.destroy()

    def test_saved_port_type_change_only_offers(self):
        top = self.window(*ROOMS[0])
        tab = self.tab_in(top, 'KISSTCP')
        tab.port_setting.update(parm_kiss_TXD=30, parm_kiss_Pers=63, parm_kiss_Slot=10, parm_kiss_Tail=10)
        tab._is_new = False
        tab._type_var.set('KISSSER')
        tab._on_type_change()
        self.settle(top)
        self.assertEqual(tab.port_setting['parm_kiss_TXD'], 30)        # not overwritten
        self.assertEqual(tab._type_hint['values'], {'parm_kiss_TXD': 50, 'parm_kiss_Tail': 15})
        buttons = [w for w in _all(top) if w.winfo_class() == 'TButton'
                   and w.cget('text') == tab._get('pset_type_access_apply')]
        self.assertEqual(len(buttons), 1)
        buttons[0].invoke()
        self.settle(top)
        self.assertEqual((tab.port_setting['parm_kiss_TXD'], tab.port_setting['parm_kiss_Tail']), (50, 15))
        self.assertIsNone(tab._type_hint)
        self.assertFalse([w for w in _all(top) if w.winfo_class() == 'TButton'
                          and w.cget('text') == tab._get('pset_type_access_apply')])
        top.destroy()


def _all(widget):
    out, stack = [], [widget]
    while stack:
        w = stack.pop()
        out.append(w)
        stack += w.winfo_children()
    return out


if __name__ == '__main__':
    unittest.main()
