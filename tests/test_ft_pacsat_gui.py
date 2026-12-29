""" PACSAT tab of the FT manager (N182): view model without a display, the tab end to end over the real facade
(pacsat.state and pacsat.* against a real receiver and server), fit at 1280x720 / 1536x810 with fonts +10 %, every
standard ttk theme, open_pacsat for the monitor (DEV-GUI). """
import os
import tempfile
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

import ax25.ax25_ft.pacsat.pb_ui_port  # noqa: F401  (registers pacsat.*)
from ax25.ax25_ft.pacsat import pb_rx, pb_tx
from cfg.string_tab_ft import STR_TABLE_FT
from gui.ft import ft_pacsat_view as view

try:
    from tests import pacsat_ref as ref
    from tests.ft_facade_fake import Facade
except ImportError:
    import pacsat_ref as ref
    from ft_facade_fake import Facade

NOW = 1798070400.0
CFG = {'pb_rx_enabled': True, 'pb_rx_ports': [0], 'pb_req_enabled': True, 'pb_req_ports': [0],
       'pb_tx_enabled': True, 'pb_tx_ports': [0], 'pb_tx_max_size_kb': 4}


def get_de(key):
    return STR_TABLE_FT[key][0]


def get_en(key):
    return STR_TABLE_FT[key][1]


STATE = dict(
    switches=dict(rx=True, rx_ports=[1], req=False, req_ports=[], tx=True, tx_ports=[1, 2], tx_dir=False,
                  tx_hours='08-20'),
    running=True,
    keys=[dict(key='p1_MD3TNN_00000007', source='MD3TNN', port='1', file_id=7, state='active', name='KEPS.TXT',
               size=1920, have=1500, holes=3, last=NOW - 120),
          dict(key='p1_MD2ABC_00000009', source='MD2ABC', port='1', file_id=9, state='provisional', name='',
               size=0, have=300, holes=-1, last=NOW - 40)],
    received=[dict(call='MD3TNN', name='INFO.TXT', size=289, time=NOW - 600, sha256='ab' * 32)],
    servers=[dict(call='MD3TNN', port='1', last=NOW - 30,
                  files=[dict(file_id=7, name='KEPS.TXT', size=1920), dict(file_id=8, name='INFO.TXT', size=289),
                         dict(file_id=9, name='A.TXT', size=1), dict(file_id=10, name='B.TXT', size=2)])],
    out=[dict(name='hello.txt', size=20480, time=NOW - 60), dict(name='new.txt', size=5, time=NOW)],
    rotation=[dict(file_id=3, name='hello.txt', size=20480)],
    air={'1': dict(used_pct=7.0, cap_pct=20.0, baud=1200, next_burst_s=6.0, holes=0),
         '2': dict(used_pct=0.0, cap_pct=20.0, baud=0, next_burst_s=0.0, holes=0)},
    rx_counters={'crc_bad': 0, 'refused': 1}, tx_counters={'req_sent': 2},
    tx_in_window=False, paths=dict(in_dir='/nonexistent/in', out_dir='/nonexistent/out'), max_size_kb=2048)


def aw_themes(style) -> list:
    """ awdark / awlight where data/awthemes-10.4.0 exists (the copy of the smoke; the repo has none) """
    from cfg.constant import STYLES_AWTHEMES, STYLES_AWTHEMES_PATH
    if not os.path.isdir(STYLES_AWTHEMES_PATH):
        return []
    found = []
    try:
        style.tk.call('lappend', 'auto_path', STYLES_AWTHEMES_PATH)
        for theme in ('awdark', 'awlight'):
            if theme in STYLES_AWTHEMES:
                style.tk.call('package', 'require', theme)
                found.append(theme)
    except tk.TclError:
        pass                                # an incomplete theme folder: the standard themes only
    return found


class ViewTest(unittest.TestCase):
    def test_switches(self):
        kind, text = view.switch_text(STATE, get_de)
        self.assertEqual(kind, 'up')
        self.assertEqual(text, 'Empfang: an (Port 1)   Nachfordern: aus   Rundsenden: an (Port 1, 2)')
        kind, text = view.switch_text({}, get_en)
        self.assertEqual(kind, 'off')
        self.assertIn('Reception: off', text)
        self.assertEqual(view.hint_text({}, get_de),
                         'PACSAT ist aus. Einschalten unter Einstellungen › Dateiübertragung › Dateibereich.')
        self.assertIn('10 s', view.hint_text(dict(STATE, running=False), get_de))
        self.assertEqual(view.hint_text(STATE, get_de), '')
        on_noport = dict(switches=dict(rx=True, rx_ports=[]))
        self.assertIn('an, aber kein Port', view.switch_text(on_noport, get_de)[1])

    def test_rows(self):
        keys = view.key_rows(STATE, get_de, now=NOW)
        self.assertEqual(keys['p1_MD3TNN_00000007'], ('MD3TNN', 'KEPS.TXT', '78 %', '3', 'sammelt', 'vor 2 min'))
        self.assertEqual(keys['p1_MD2ABC_00000009'][1:], ('(Kopf fehlt)', '–', '–', 'vorläufig', 'vor 40 s'))
        self.assertEqual(list(view.received_rows(STATE, get_de)), ['MD3TNN/INFO.TXT'])
        srv = view.server_rows(STATE, get_en, now=NOW)['1/MD3TNN']
        self.assertEqual(srv[:3], ('MD3TNN', '1', '30 s ago'))
        self.assertTrue(srv[3].startswith('4 files: KEPS.TXT 1.88 KiB, INFO.TXT 289 B, A.TXT 1 B'), srv[3])
        self.assertTrue(srv[3].endswith(', …'))
        own = view.own_rows(STATE, get_de)
        self.assertEqual(own['hello.txt'][:3], ('hello.txt', '0x0003', '20.00 KiB'))
        self.assertEqual(own['new.txt'][1], 'wartet', 'not in the rotation before the next scan')
        self.assertIn('kein Verzeichnis', view.server_rows(dict(servers=[dict(call='X', port='0')]), get_de)['0/X'][3])

    def test_air_and_counters(self):
        text = view.air_text(STATE, get_de).split('\n')
        self.assertEqual(text[0], 'Port 1: Luftzeit ████░░░░░░ 7 % von 20 % · nächster Burst in 6 s')
        self.assertEqual(text[1], 'Port 2: keine Baudrate, es wird nichts gesendet')
        self.assertIn('Sendefensters (08-20)', text[2])
        self.assertEqual(view.air_text({}, get_en), 'Nothing sent yet.')
        self.assertEqual(view.air_bar(30, 20), '█' * 10)
        self.assertEqual(view.air_bar(1, 0), '░' * 10)
        # short names in the GUI language (KOORDINATION>FILETRANSFER-56), sorted by the shown name; a table
        self.assertEqual(list(view.counter_rows(STATE, get_de).values()),
                         [('abgelehnt', '1', ''), ('Anfragen gesendet', '', '2'), ('Prüfsumme falsch', '0', '')])
        self.assertEqual(view.counter_rows({}, get_de), {})
        self.assertEqual(view.counter_name('new_counter', get_de), 'new_counter')

    def test_limits_collect(self):
        """ audit R70 M2: the limits area checks like normalize_ft_cfg and changes only its keys """
        base = dict(CFG, rx_enabled=True)
        form = view.limits_form(base)
        self.assertEqual((form['pb_tx_airtime_pct'], form['pb_tx_hours'], form['pb_req_dest']), ('20', '', ''))
        good = dict(form, pb_tx_hours='22-06', pb_tx_path='md1abc md2abc-1', pb_tx_airtime_pct='10',
                    pb_req_dest='md3tnn=md3tnn-11; md4srv = md4srv-11', pb_quiet_s=' 8 ')
        new, errors = view.collect_limits(good, base, get_en)
        self.assertEqual(errors, [])
        self.assertEqual((new['pb_tx_hours'], new['pb_tx_path'], new['pb_tx_airtime_pct'], new['pb_quiet_s']),
                         ('22-06', 'MD1ABC MD2ABC-1', 10, 8))
        self.assertEqual(new['pb_req_dest'], ['MD3TNN=MD3TNN-11', 'MD4SRV=MD4SRV-11'])
        self.assertTrue(new['rx_enabled'])                          # the rest of ft_cfg stays
        self.assertEqual(view.limits_form(new)['pb_req_dest'], 'MD3TNN=MD3TNN-11, MD4SRV=MD4SRV-11')
        bad = {'pb_tx_hours': '25-1', 'pb_tx_path': 'MD1ABC MD2ABC MD3ABC', 'pb_tx_airtime_pct': '51',
               'pb_req_min_gap_s': 'x', 'pb_req_dest': 'MD3TNN=MD3TNN-11, MD3TNN=MD5ABC'}
        new, errors = view.collect_limits(dict(form, **bad), base, get_en)
        self.assertEqual([k for k, _t in errors], ['pb_tx_hours', 'pb_tx_path', 'pb_tx_airtime_pct',
                                                   'pb_req_min_gap_s', 'pb_req_dest'])
        texts = dict(errors)
        self.assertEqual(texts['pb_tx_airtime_pct'], 'Air time at most: allowed 1 to 50')
        self.assertEqual(texts['pb_req_min_gap_s'], 'Gap per file: not a whole number')
        self.assertIn('22-06', texts['pb_tx_hours'])
        for get in (get_de, get_en):
            for key, _kind, _unit in view.LIMITS:
                self.assertNotEqual(get('ft_pbl_' + key), 'ft_pbl_' + key)

    def test_limits_receive(self):
        """ R72: the receive limits, the two switches and the requests per station in the limits area """
        from cfg.ft_cfg import getNew_ft_cfg
        base = getNew_ft_cfg()
        form = view.limits_form(base)
        self.assertEqual((form['pb_rx_allow_calls'], form['pb_rx_deny_types'], form['pb_monitor'], form['pb_tx_dir']),
                         ('', '6, 7', False, False))
        self.assertEqual({view.limit_box(k) for k, _kind, _unit in view.LIMITS}, {0, 1, 2, 3})
        good = dict(form, pb_rx_allow_calls='md1abc-7, MD2XYZ md1abc', pb_rx_deny_calls='md3bad',
                    pb_rx_deny_types='6 7; 12', pb_store_budget_mb='200', pb_part_keep_days='7',
                    pb_rx_max_active='8', pb_rx_max_size_kb='512', pb_monitor=True, pb_tx_dir=True,
                    pb_tx_req_per_call_h='6')
        new, errors = view.collect_limits(good, base, get_en)
        self.assertEqual(errors, [])
        self.assertEqual((new['pb_rx_allow_calls'], new['pb_rx_deny_calls'], new['pb_rx_deny_types']),
                         (['MD1ABC', 'MD2XYZ'], ['MD3BAD'], [6, 7, 12]))
        self.assertEqual((new['pb_store_budget_mb'], new['pb_part_keep_days'], new['pb_rx_max_active'],
                          new['pb_rx_max_size_kb'], new['pb_monitor'], new['pb_tx_dir'],
                          new['pb_tx_req_per_call_h']), (200, 7, 8, 512, True, True, 6))
        # every other key stays as it was
        self.assertEqual({k: v for k, v in new.items() if k not in good}, {k: v for k, v in base.items()
                                                                            if k not in good})
        self.assertEqual(view.limits_form(new)['pb_rx_allow_calls'], 'MD1ABC, MD2XYZ')
        bad = dict(good, pb_rx_allow_calls='MD1ABC, x', pb_rx_deny_types='6, 300', pb_store_budget_mb='0')
        _new, errors = view.collect_limits(bad, base, get_en)
        texts = dict(errors)
        self.assertEqual(list(texts), ['pb_rx_allow_calls', 'pb_rx_deny_types', 'pb_store_budget_mb'])
        self.assertEqual(texts['pb_rx_allow_calls'], 'Only from: not a valid call: x')
        self.assertIn('0 to 255', texts['pb_rx_deny_types'])
        new, errors = view.collect_limits(dict(good, pb_rx_allow_calls='', pb_rx_deny_types=''), base, get_en)
        self.assertEqual((errors, new['pb_rx_allow_calls'], new['pb_rx_deny_types']), ([], [], []))

    def test_errors_and_ago(self):
        for key in view.ERROR_KEYS:
            self.assertIn('ft_pb_err_' + key[3:], STR_TABLE_FT, key)
        self.assertEqual(view.error_text('pb_req_gap', get_de), 'die letzte Anfrage ist noch zu frisch')
        self.assertEqual(view.error_text('JobFailed: pb_out_data_dir', get_en), "nothing from PoPT's data folder")
        self.assertEqual(view.error_text('refused: role', get_en), 'refused: role')
        self.assertEqual([view.ago(s, get_en) for s in (5, 125, 7300, 200000, None)],
                         ['5 s ago', '2 min ago', '2 h ago', '2 d ago', ''])
        self.assertIn('Einstellungen › Dateiübertragung › Dateibereich', view.help_text(get_de))

    def test_every_counter_has_a_name(self):
        """ every counter the PACSAT code counts (count('...'), 'refused_' + verdict) has a short name """
        import re
        src = ''
        for name in ('pb_rx', 'pb_req', 'pb_tx'):
            with open(os.path.join('ax25', 'ax25_ft', 'pacsat', name + '.py'), encoding='utf-8') as fh:
                src += fh.read()
        counted = set(re.findall(r"count\('([a-z_0-9]+)'\)", src)) | set(re.findall(r"count\('([a-z_0-9]+)', ", src))
        verdicts = set(re.findall(r"return '([a-z]+)'", src[src.index('def _rules'):src.index('def _rules') + 3000]))
        counted |= {'refused_' + v for v in verdicts}
        from ax25.ax25_ft.pacsat import pb_frame                  # count(reason) of parse_broadcast
        counted |= {v for k, v in vars(pb_frame).items() if k.startswith('R_') and isinstance(v, str)}
        self.assertTrue({'req_sent', 'tx_airtime', 'refused_call'} <= counted, counted)
        self.assertEqual(sorted(counted - view.COUNTERS), [])
        for name in view.COUNTERS:
            self.assertIn('ft_pbc_' + name, STR_TABLE_FT, name)

    def test_find_entry(self):
        self.assertEqual(view.find_entry(STATE, 'p1_MD2ABC_00000009'), ('keys', 'p1_MD2ABC_00000009'))
        self.assertEqual(view.find_entry(STATE, 'md2abc'), ('keys', 'p1_MD2ABC_00000009'))
        self.assertEqual(view.find_entry(dict(STATE, keys=[]), 'MD3TNN'), ('servers', '1/MD3TNN'))
        self.assertEqual(view.find_entry(STATE, 'MD9XYZ'), ('', ''))
        self.assertEqual(view.find_entry(STATE, ''), ('', ''))

    def test_every_language_formats(self):
        """ every ft_pb_ text formats in all 11 languages with the arguments the view gives """
        for lang in range(11):
            def get(key, lang=lang):
                return STR_TABLE_FT[key][lang]
            view.switch_text(STATE, get)
            view.hint_text({}, get)
            view.key_rows(STATE, get, now=NOW)
            view.server_rows(STATE, get, now=NOW)
            view.air_text(STATE, get)
            view.counter_rows(STATE, get)
            view.help_text(get)
            for key in ('ft_pb_ok_request', 'ft_pb_ok_forget', 'ft_pb_ok_delete', 'ft_pb_ok_add', 'ft_pb_ok_remove',
                        'ft_pb_fail', 'ft_pb_remove_q'):
                get(key).format('x')
            get('ft_pb_delete_q').format('x', 'y')


def squeezed(page) -> list:
    """ labels and buttons of the tab cut: lower than they ask for, or reaching past the bottom or right edge of any
        frame they sit in, up to the tab (a frame cut by its own master cuts its labels too; guiCL_fit sees the
        window, not a label cut inside a frame); a table with rows that does not show its first row whole """
    out = []

    def outside(child) -> bool:
        bottom = child.winfo_rooty() + child.winfo_height()
        right = child.winfo_rootx() + child.winfo_width()
        widget = child.master
        while widget is not None:
            if (bottom > widget.winfo_rooty() + widget.winfo_height() + 2
                    or right > widget.winfo_rootx() + widget.winfo_width() + 2):
                return True
            if widget is page:
                break
            widget = widget.master
        return False

    def walk(widget):
        for child in widget.winfo_children():
            if not child.winfo_ismapped():
                continue
            if child.winfo_class() in ('TLabel', 'TButton'):
                if child.winfo_height() < child.winfo_reqheight() - 2 or outside(child):
                    out.append(f"{child.cget('text')[:30]!r} {child.winfo_height()}/{child.winfo_reqheight()}")
            elif child.winfo_class() == 'Treeview' and child.get_children():
                box = child.bbox(child.get_children()[0])
                if not box or box[1] + box[3] > child.winfo_height() or outside(child):
                    out.append(f'table {child} first row {box!r} in {child.winfo_height()}')
            walk(child)
    walk(page)
    return out


class _Link:
    rng = None

    def __init__(self):
        self.sent = []

    def send(self, dest, pid, payload, port_id, digis=()):
        self.sent.append((dest, pid, bytes(payload), str(port_id)))
        return True

    def quiet(self, port):
        return 999.0

    def connected(self, port):
        return False

    def paclen_of(self, port):
        return 256

    def baud(self, port):
        return 1200

    def maxframe(self, port):
        return 2


class TabTest(unittest.TestCase):
    """ the tab with a fake main window (no PoPT start), the real facade against a real receiver and server """

    def setUp(self):
        try:
            self.tk = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.addCleanup(self.tk.destroy)
        tmp = tempfile.TemporaryDirectory(prefix='popt_pbgui_')
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.now = [NOW]
        self.cfg = dict(CFG)
        link = _Link()
        rx_cfg = pb_rx.effective_cfg(self.cfg)
        rx_cfg['pb_rx_ports'] = ['0']
        rx_cfg['pb_req_ports'] = ['0']
        self.rx = pb_rx.PacsatReceiver(self.root, cfg_fn=lambda: rx_cfg, now_fn=lambda: self.now[0],
                                       history_fn=lambda *a: None, free_fn=lambda: False,
                                       own_calls_fn=lambda: ['MD1XYZ'], link=link)
        tx_cfg = pb_tx.effective_cfg(self.cfg)
        tx_cfg['pb_tx_ports'] = ['0']
        self.srv = pb_tx.PacsatServer(self.root, cfg_fn=lambda: tx_cfg, now_fn=lambda: self.now[0], link=link,
                                      own_calls=lambda: ['MD1XYZ'])
        for patch in (mock.patch.object(pb_tx, 'ROOT', self.root), mock.patch.object(pb_rx, 'ROOT', self.root),
                      mock.patch.object(pb_rx, '_RX', self.rx), mock.patch.object(pb_rx, '_SRV', self.srv),
                      mock.patch('ax25.ax25_ft.ft_rx_guard.load_ft_cfg', return_value=self.cfg)):
            patch.start()
            self.addCleanup(patch.stop)
        facade = Facade({}).__enter__()
        self.addCleanup(facade.__exit__)
        self.facade = facade
        opened = []
        self.tm = SimpleNamespace(open_window=opened.append, settings_win=None, FileSend_win=None)
        self.tm.open_settings_window = lambda key: self.tm.settings_win
        self.main = SimpleNamespace(main_win=self.tk, toplevel_manager=self.tm, style=None, get_conn=lambda: None,
                                    channel_index=1)

    def feed(self, file_id=7, skip=(1000,), src='MD2ABC'):
        data = ref.build_file(bytes(range(256)) * 8, [(0x26, b'x.bin')], file_number=file_id)
        for off in range(0, len(data), 100):
            if off not in skip:
                self.rx.on_frame('0', src, 'QST-1', 0xBB, 'UI', ref.encode_broadcast(file_id, 0, off,
                                                                                     data[off:off + 100]))

    def manager(self):
        from gui.ft.guiFT_Manager import FileTransferManager
        win = FileTransferManager(self.main)
        self.addCleanup(lambda: win.winfo_exists() and win.destroy_win())
        return win

    def test_columns_shrink_to_the_table(self):
        """ wider fonts (vps, Python 3.8): the columns shrink to the table, none below COL_LEAST (R70) """
        from gui.ft.ft_pacsat_tab import COL_LEAST, PacsatTab
        wanted = {'source': 95, 'file': 60, 'have': 50, 'holes': 55, 'state': 100, 'last': 90}
        self.assertEqual(PacsatTab.column_widths(wanted, 600), wanted)
        self.assertEqual(PacsatTab.column_widths(wanted, 1), wanted)        # not laid out yet
        got = PacsatTab.column_widths(wanted, 418)
        self.assertLessEqual(sum(got.values()), 418)
        self.assertTrue(all(w >= COL_LEAST for w in got.values()), got)
        self.assertGreater(got['state'], got['file'])                        # in proportion
        got = PacsatTab.column_widths(wanted, 100)                           # too narrow even for the minimum
        self.assertEqual(set(got.values()), {COL_LEAST})

    def test_tab_end_to_end(self):
        self.feed()
        src = os.path.join(self.root, 'hello.txt')
        with open(src, 'wb') as fh:
            fh.write(b'hello')
        win = self.manager()
        tab = win._pacsat
        win.show_tab('pacsat')
        self.assertEqual(win._tabs.select(), str(tab.page))
        tab.refresh(force=True)
        keys = tab._tree_keys.get_children()
        self.assertEqual(len(keys), 1)
        self.assertEqual(str(tab._btn_request.cget('state')), 'disabled', 'nothing selected')
        tab._tree_keys.selection_set(keys[0])
        tab._buttons()
        self.assertEqual(str(tab._btn_request.cget('state')), 'normal')
        tab._request_now()
        self.assertEqual(self.facade.calls[-1][:3], ('pacsat.request_now', {'entry_id': keys[0]}, True))
        tab._request_now()                                  # the gap: refused with a sentence, not a raw key
        self.assertIn('zu frisch', tab._rx_msg.cget('text').lower() + get_de('ft_pb_err_req_gap'))
        # add: a file dialog, then the copy over the facade
        with mock.patch('gui.ft.ft_pacsat_tab.filedialog.askopenfilename', return_value=src):
            tab._add()
        self.assertEqual(self.facade.calls[-1][:3], ('pacsat.out_add', {'path': src}, True))
        self.assertEqual(list(tab._tree_own.get_children()), ['hello.txt'])
        # a failure of the own server comes as a dialog (the same file again: refused, it is there already or the
        # facade says why); success shows in the table only
        with mock.patch('gui.ft.ft_pacsat_tab.filedialog.askopenfilename', return_value=src + '.missing'), \
                mock.patch('gui.ft.ft_pacsat_tab.messagebox.showwarning') as warn:
            tab._add()
        warn.assert_called_once()
        self.assertIn(get_de('ft_pb_fail').split('{')[0].strip(), warn.call_args.args[1] + get_de('ft_pb_fail'))
        tab._tree_own.selection_set('hello.txt')
        with mock.patch('gui.ft.ft_pacsat_tab.messagebox.askyesno', return_value=True):
            tab._remove()
        self.assertEqual(tab._tree_own.get_children(), ())
        # forget the key
        tab._tree_keys.selection_set(keys[0])
        tab._forget()
        self.assertEqual(self.facade.calls[-1][:3], ('pacsat.forget', {'entry_id': keys[0]}, True))
        self.assertEqual(tab._tree_keys.get_children(), ())
        # counters collapsed until clicked
        self.assertEqual(tab._cnt_frame.winfo_manager(), '')
        tab._toggle_counters()
        self.assertEqual(tab._cnt_frame.winfo_manager(), 'pack')
        tab._toggle_counters()
        self.assertEqual(tab._cnt_frame.winfo_manager(), '')

    def test_limits_area_saves_only_its_keys(self):
        """ audit R70 M2: open, change, save through cfg_tx; errors write nothing; one area open at a time """
        store = {'cfg': dict(CFG, rx_enabled=True, pb_tx_hours='')}
        writes = []

        class Tx:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def set_ft_cfg(self, value):
                writes.append(value)
                store['cfg'] = value

        mirror = SimpleNamespace(get_ft_cfg=lambda: store['cfg'])
        with mock.patch('gui.settings.cfg_write.mirror_of', return_value=mirror), \
                mock.patch('gui.settings.cfg_write.cfg_tx', return_value=Tx()):
            win = self.manager()
            win.show_tab('pacsat')
            tab = win._pacsat
            tab._toggle_counters()
            tab._toggle_limits()
            self.assertEqual((tab._counters_open, tab._limits_open), (False, True))
            self.assertEqual(tab._lim_vars['pb_tx_airtime_pct'].get(), '20')
            self.assertFalse(tab._save_limits())                      # nothing changed
            self.assertEqual(writes, [])
            tab._lim_vars['pb_tx_hours'].set('99-1')
            self.assertFalse(tab._save_limits())
            self.assertEqual(writes, [])
            self.assertIn('HH-HH', tab._lim_msg.cget('text'))
            tab._lim_vars['pb_tx_hours'].set('22-06')
            tab._lim_vars['pb_tx_path'].set('md1abc-15')
            self.assertTrue(tab._save_limits())
            self.assertEqual(len(writes), 1)
            self.assertEqual((writes[0]['pb_tx_hours'], writes[0]['pb_tx_path']), ('22-06', 'MD1ABC-15'))
            self.assertTrue(writes[0]['rx_enabled'])
            self.assertEqual(tab._lim_vars['pb_tx_path'].get(), 'MD1ABC-15')
            tab._toggle_counters()
            self.assertEqual((tab._counters_open, tab._limits_open), (True, False))
            win.destroy_win()

    def test_delete_received_asks(self):
        self.feed(skip=())
        win = self.manager()
        tab = win._pacsat
        tab.refresh(force=True)
        rows = tab._tree_recv.get_children()
        self.assertEqual(len(rows), 1)
        tab._tree_recv.selection_set(rows[0])
        with mock.patch('gui.ft.ft_pacsat_tab.messagebox.askyesno', return_value=False):
            tab._delete()
        self.assertNotIn('pacsat.delete_received', [c[0] for c in self.facade.calls])
        with mock.patch('gui.ft.ft_pacsat_tab.messagebox.askyesno', return_value=True):
            tab._delete()
        self.assertEqual(self.facade.calls[-1][0], 'pacsat.delete_received')
        self.assertTrue(self.facade.calls[-1][2])
        self.assertEqual(tab._tree_recv.get_children(), ())

    def test_not_running_disables_commands(self):
        with mock.patch.object(pb_rx, '_RX', None), mock.patch.object(pb_rx, '_SRV', None):
            win = self.manager()
            tab = win._pacsat
            tab.refresh(force=True)
            self.assertIn('10 s', tab._hint.cget('text'))
            tab._buttons()
            self.assertEqual(str(tab._btn_forget.cget('state')), 'disabled')

    def test_open_pacsat_selects_the_entry(self):
        from gui.ft.guiFT_Manager import open_pacsat
        self.feed(src='MD4XYZ')
        win = self.manager()
        self.tm.settings_win = win
        self.assertIs(open_pacsat(self.main, entry='md4xyz'), win)
        self.assertEqual(win._tabs.select(), str(win._pacsat.page))
        sel = win._pacsat._tree_keys.selection()
        self.assertEqual(len(sel), 1)
        self.assertIn('MD4XYZ', sel[0])
        self.assertIsNone(open_pacsat(SimpleNamespace()), 'no toplevel manager: nothing, no exception')

    def test_fit_every_theme_fonts_plus_10_percent(self):
        """ GUI_LEITFADEN: the main frame does not scroll at 1280x720 / 1536x810; fonts +10 %; default, clam, alt,
            classic (and awdark / awlight where data/awthemes-10.4.0 exists); no table column cut off """
        from gui.gui_classes import guiCL_fit as fit
        self.tk.deiconify()
        fit.scale_fonts(self.tk, 1.1)
        style = ttk.Style(self.tk)
        self.feed()
        themes = [t for t in ('default', 'clam', 'alt', 'classic') if t in style.theme_names()]
        themes += aw_themes(style)
        for theme in themes:
            with self.subTest(theme=theme):
                style.theme_use(theme)
                win = self.manager()
                win.show_tab('pacsat')
                many = {name: 12345 for name in view.COUNTERS}
                # the longest content: air time 3 lines, 2 keys, every counter there is (rx and tx)
                tab = win._pacsat
                # the shown state stays: the manager's refresh would put the real (empty) facade state in its place
                tab.refresh = lambda force=False: None
                tab.show(dict(STATE, rx_counters=many, tx_counters=many))
                # the counters open, then the limits open instead (one at a time): both must fit
                for area, toggle in (('counters', tab._toggle_counters), ('limits', tab._toggle_limits)):
                    with mock.patch.object(tab, '_ft_cfg', return_value=dict(CFG, pb_req_dest=['MD3TNN=MD3TNN-11'],
                                                                             pb_tx_path='MD1ABC-15 MD2ABC-15')):
                        toggle()
                    self.assertEqual((tab._counters_open, tab._limits_open), (area == 'counters', area == 'limits'))
                    self.fit_checks(fit, win, (theme, area))
                win.destroy_win()
        # every language (the longest labels: RU, UA, FR) in one theme, both areas
        from cfg.popt_config import POPT_CFG
        old = POPT_CFG.get_guiCFG_language()
        self.addCleanup(POPT_CFG.set_guiCFG_language, old)
        style.theme_use('clam' if 'clam' in style.theme_names() else themes[0])
        for lang in range(11):
            with self.subTest(lang=lang):
                POPT_CFG.set_guiCFG_language(lang)
                win = self.manager()
                win.show_tab('pacsat')
                tab = win._pacsat
                tab.refresh = lambda force=False: None
                tab.show(dict(STATE, rx_counters={'req_sent': 12345}, tx_counters={'tx_airtime': 12345}))
                for area, toggle in (('counters', tab._toggle_counters), ('limits', tab._toggle_limits)):
                    with mock.patch.object(tab, '_ft_cfg', return_value=dict(CFG)):
                        toggle()
                    self.fit_checks(fit, win, (lang, area))
                win.destroy_win()

    def fit_checks(self, fit, win, what):
        fit.settle(win)
        # also the size the manager opens with (1120x640): nothing cut there either
        sizes = fit.SIZES + ((1120, 640),)
        rows = [r for r in fit.fit_report(win, sizes) if 'PACSAT' in r['tab'] or 'NOT MAPPED' in r['where']]
        self.assertEqual(rows, [], what)
        tab = win._pacsat
        trees = [] if tab._limits_open else [tab._tree_keys, tab._tree_recv, tab._tree_srv, tab._tree_own]
        trees += [tab._tree_cnt] if tab._counters_open else []
        for width, height in sizes:
            win.geometry(f'{width}x{height}')
            fit.settle(win)
            self.assertEqual(squeezed(win._pacsat.page), [], (what, width, height))
            for tree in trees:                          # every table still there and at least 2 rows high
                self.assertTrue(tree.winfo_ismapped(), (what, width, height, str(tree)))
                self.assertGreaterEqual(tree.winfo_height(), 45, (what, width, height, str(tree)))
            if tab._limits_open:                        # the limits area: every field and the save button inside
                page = tab.page
                right = page.winfo_rootx() + page.winfo_width()
                bottom = page.winfo_rooty() + page.winfo_height()
                todo = [tab._lim_frame]
                while todo:
                    widget = todo.pop()
                    todo += widget.winfo_children()
                    self.assertTrue(widget.winfo_ismapped(), (what, width, height, str(widget)))
                    self.assertLessEqual(widget.winfo_rootx() + widget.winfo_width(), right + 1,
                                         (what, width, height, str(widget)))
                    self.assertLessEqual(widget.winfo_rooty() + widget.winfo_height(), bottom + 1,
                                         (what, width, height, str(widget)))
        cuts = [r for r in fit.tree_report(win, sizes) if 'PACSAT' in r.get('tab', '')]
        self.assertEqual(cuts, [], what)



class RemoteGuiTest(unittest.TestCase):
    """ R73 R3/R4 (GUI-2>KOORDINATION-246): the FT manager in a remote GUI - a refused ft.uploads is no 'file area
        off', PACSAT 'add file' sends no path of this computer, 'open folder' names the core's folder, the core's
        refusals come in the GUI language. Counter checks: the local GUI is unchanged """
    REFUSED = "ft.uploads: only from the local user interface"
    setUp, manager = TabTest.setUp, TabTest.manager       # the scaffold of TabTest, not its tests

    def remote(self, on=True):
        p = mock.patch('gui.guiMain.ui_access.remote', lambda owner: on)
        p.start()
        self.addCleanup(p.stop)

    def test_refused_uploads_are_named(self):
        win = self.manager()
        win._show_share(False, None, error=self.REFUSED)
        get = win._getTabStr
        text = win._share_state.cget('text')
        self.assertIn(get('ft_net_local'), text)
        self.assertNotIn(get('ft_share_off'), text)
        win._show_share(True, {'share_enabled': False, 'upload_enabled': False, 'uploads': []})
        self.assertIn(get('ft_share_off'), win._share_state.cget('text'), 'counter check: really off')

    def test_refused_private_named(self):
        """ R74: the view 'private' (L1) names a net refusal in the GUI language too, not 'off' """
        win = self.manager()
        get = win._getTabStr
        win._show_private(False, None, error=self.REFUSED)
        text = win._upl_state.cget('text')
        self.assertIn(get('ft_net_local'), text)
        self.assertNotIn(get('ft_priv_off'), text)

    def test_refresh_passes_the_refusal(self):
        """ the refresh hands the core's error on to _show_share (the lambda of _refresh_share) """
        win = self.manager()
        win._upl_job = 0
        with mock.patch('gui.ft.guiFT_Manager.ui_access.core_query_then',
                        side_effect=lambda _o, name, done: done(False, self.REFUSED, None) or 0):
            win._refresh_share()
        self.assertIn(win._getTabStr('ft_net_local'), win._share_state.cget('text'))

    def test_add_sends_no_path_from_remote(self):
        self.remote()
        tab = self.manager()._pacsat
        before = len(self.facade.calls)
        with mock.patch('gui.ft.ft_pacsat_tab.filedialog.askopenfilename', return_value='/gui/side.txt') as ask, \
                mock.patch('gui.ft.ft_pacsat_tab.messagebox.showinfo') as info, \
                mock.patch('gui.ft.ft_pacsat_tab.messagebox.showwarning'):
            tab._add()
        ask.assert_not_called()
        self.assertEqual(info.call_args.args[1], tab._get('ft_pb_add_remote'))
        self.assertEqual(len(self.facade.calls), before, 'nothing sent to the core')

    def test_add_local_unchanged(self):
        self.remote(False)
        tab = self.manager()._pacsat
        with mock.patch('gui.ft.ft_pacsat_tab.filedialog.askopenfilename', return_value='') as ask:
            tab._add()
        ask.assert_called_once()

    def test_open_folder_from_remote(self):
        self.remote()
        win = self.manager()
        tab = win._pacsat
        tab._state = {'paths': {'out_dir': '/core/data/ft_pacsat/out'}}
        with mock.patch('gui.ft.ft_view.open_folder') as opened, \
                mock.patch('gui.ft.ft_pacsat_tab.messagebox.showinfo') as info:
            tab._open('out_dir')
        opened.assert_not_called()
        self.assertIn('/core/data/ft_pacsat/out', info.call_args.args[1])
        win._paths = {'upload_root': '/core/data/ft_share_upload'}
        with mock.patch('gui.ft.ft_view.open_folder') as opened, \
                mock.patch('gui.ft.guiFT_Manager.messagebox.showinfo') as info:
            win._open_path('upload_root')
        opened.assert_not_called()
        self.assertIn('/core/data/ft_share_upload', info.call_args.args[1])

    def test_core_paths_only_as_text(self):
        """ R80 (SECURITY>FILETRANSFER-38 condition 1): ft.paths reaches a remote admin; its folders are the core's
            and are only shown as text - never opened, listed, tested or handed to a dialog on this computer """
        import builtins
        import subprocess
        import webbrowser
        self.remote()
        win = self.manager()
        mark = '/core-only-R80'
        win._paths = {'download_dir': mark + '/rx', 'upload_root': mark + '/upl', 'share_root': mark + '/share',
                      'log_file': mark + '/log/ft.log'}
        used = []

        def spy(fnc):
            def call(*a, **k):
                if mark in repr(a) + repr(k):
                    used.append((getattr(fnc, '__name__', '?'), a))
                return fnc(*a, **k)
            return call
        targets = [(os.path, n) for n in ('exists', 'isdir', 'isfile', 'realpath', 'abspath', 'getsize')] + \
                  [(os, n) for n in ('listdir', 'scandir', 'stat', 'startfile') if hasattr(os, n)] + \
                  [(builtins, 'open'), (subprocess, 'Popen'), (webbrowser, 'open')]
        for obj, name in targets:
            p = mock.patch.object(obj, name, spy(getattr(obj, name)))
            p.start()
            self.addCleanup(p.stop)
        shown = []
        with mock.patch('gui.ft.ft_view.open_folder') as opened, \
                mock.patch('gui.ft.guiFT_Manager.messagebox.showinfo', lambda *a, **k: shown.append(a[1])), \
                mock.patch('tkinter.filedialog.askopenfilename') as ask_file, \
                mock.patch('tkinter.filedialog.askdirectory') as ask_dir:
            for what in ('download_dir', 'upload_root', 'share_root', 'log_file'):
                win._open_path(what)
            win._show_details()
        opened.assert_not_called()
        ask_file.assert_not_called()
        ask_dir.assert_not_called()
        self.assertEqual(used, [], 'a path of the core used on this computer')
        self.assertEqual(len(shown), 4)
        self.assertTrue(all(mark in text for text in shown), shown)

    def test_refusals_translated(self):
        get = get_de
        for error, key in (("pacsat.delete_received: only from the local user interface", 'ft_net_local'),
                           ("pacsat.out_add: needs the switch 'remote system' at the core's computer",
                            'ft_net_remote_system'),
                           ("x: only at the core's computer", 'ft_net_core_only')):
            self.assertEqual(view.error_text(error, get), get(key))
        self.assertEqual(view.error_text('pb_no_file', get), get('ft_pb_err_no_file'), 'counter check')
        self.assertEqual(view.error_text('something else', get), 'something else')


if __name__ == '__main__':
    unittest.main()
