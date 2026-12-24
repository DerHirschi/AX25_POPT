import cli  # noqa: F401  (import order: avoids circular imports)
""" Main window sketch accepted by the user 22.12.: protocol details fold out under the upper status bar (closed by
default), the bar itself stays as it was. Needs a display for the Tk part: xvfb-run -a. """
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.popt_config import POPT_CFG
from gui.guiMain.frames import ax25_details as det
from test_gui_main_status_bars import _Base, _station
from gui.guiMain.frames.guiMain_AX25StatusFrame import AX25StatusFrame


def tr(key):
    return key.replace('gtab_ax25d_', '')


def pairs(station, now):
    return {k: v for row in det.rows(station, tr, now=now) for k, v in row if k}


class TestRows(unittest.TestCase):
    def test_values_of_a_connection(self):
        now = 1000.0
        st = _station(vs=2, vr=5, n2=1, t1=now + 4.6, t3=now + 120, get_unACK_buff_len=1,
                      parm_N2=20, parm_MaxFrame=3, parm_MaxFrameAuto=False, parm_PacLen=128, _parm_T3=180,
                      get_param_T2=1.5, get_port_cfg={'parm_T2_auto': False}, port_id=2, port_name='KISS',
                      via_calls=['MD2DIG', 'MD3DIG'], tx_byte_count=300, rx_byte_count=4096, get_tx_buff_len=0,
                      modulo=8)
        got = pairs(st, now)
        self.assertEqual(got['vsvr'], '2 / 5')
        self.assertEqual(got['n2'], '1 / 20')
        self.assertEqual(got['t1'], '4 s')
        self.assertEqual(got['t2'], '1500 ms')
        self.assertEqual(got['t3'], '120 / 180 s')
        self.assertEqual(got['unack'], '1 / 3')
        self.assertEqual(got['paclen'], '128')
        self.assertEqual(got['bytes'], '300 / 4.0k')
        self.assertEqual(got['proto'], 'AX.25')
        self.assertEqual(got['port'], '2 KISS')
        self.assertEqual(got['digis'], 'MD2DIG MD3DIG')
        self.assertEqual(got['comp'], '-')

    def test_auto_values_direct_and_mod128(self):
        st = _station(get_port_cfg={'parm_T2_auto': True}, parm_MaxFrame=7, parm_MaxFrameAuto=True, modulo=128,
                      via_calls=[], t1=0)
        got = pairs(st, time.time())
        self.assertTrue(got['t2'].endswith(' A'))
        self.assertEqual(got['unack'], '0 / 7 A')
        self.assertEqual(got['proto'], 'AX.25 mod 128')
        self.assertEqual(got['digis'], 'direct')
        self.assertEqual(got['t1'], '- s')

    def test_snapshot_rows_show_the_same(self):
        """ Fern-GUI S2: the pane reads the snapshots channel_states / channels (the core's own row builders); the
        values must be those of the connection itself """
        from core.ui_port.chan_port import state_row
        from gui_fake_client import CoreRowsClient
        now = 1000.0
        for kw in ({'via_calls': ['MD2DIG', 'MD3DIG'], 'get_port_cfg': {'parm_T2_auto': False}, 'parm_MaxFrame': 3,
                    'parm_PacLen': 128, '_parm_T3': 180, 'get_param_T2': 1.5, 't1': now + 4.6, 't3': now + 120,
                    'tx_byte_count': 300, 'rx_byte_count': 4096, 'get_tx_buff_len': 0, 'n2': 1, 'parm_N2': 20,
                    'comp_link': SimpleNamespace(snapshot=lambda: {'state': 'on', 'saved_pct': 38})},
                   {'via_calls': [], 'parm_MaxFrameAuto': True, 'parm_MaxFrame': 7, 'modulo': 128, 't1': 0,
                    'parm_N2': 10, 'parm_PacLen': 256, 'get_tx_buff_len': 2048}):
            st = _station(vs=2, vr=5, port_id=2, port_name='KISS', **kw)
            chan = CoreRowsClient(lambda: {1: st}).query('channels')[1]
            self.assertEqual(pairs(det.station_of(state_row(st), chan), now), pairs(st, now), kw)
        self.assertIsNone(det.station_of(None))

    def test_three_rows_of_five(self):
        table = det.rows(_station(), tr)
        self.assertEqual([len(r) for r in table], [det.PAIRS] * det.ROWS)


class TestComp(unittest.TestCase):
    def test_snapshot_read_only_from_a_link(self):
        link = SimpleNamespace(snapshot=lambda: {'state': 'on', 'saved_pct': 38})
        self.assertEqual(det.comp_snapshot(SimpleNamespace(comp_link=link))['state'], 'on')
        self.assertIsNone(det.comp_snapshot(SimpleNamespace()))
        broken = SimpleNamespace(snapshot=mock.Mock(side_effect=RuntimeError('x')))
        self.assertIsNone(det.comp_snapshot(SimpleNamespace(comp_link=broken)))

    def test_texts(self):
        self.assertEqual(det.comp_text(None, tr), '-')
        self.assertEqual(det.comp_text({'state': 'off'}, tr), 'off')
        self.assertEqual(det.comp_text({'state': 'off', 'peer_can': True}, tr), 'comp_peer')
        self.assertEqual(det.comp_text({'state': 'on', 'saved_pct': 38}, tr), 'on 38 %')
        self.assertEqual(det.comp_text({'state': 'err'}, tr), 'comp_err')
        # FILETRANSFER>GUI-14: a TOP request may wait for minutes - 'waiting', not the raw 'ask'
        self.assertEqual(det.comp_text({'state': 'ask'}, tr), 'comp_wait')
        self.assertEqual(det.comp_text({'state': 'ask', 'slow': False}, tr), 'comp_wait')
        # FILETRANSFER>GUI-16: snapshot key slow, the request waits longer than 60 s
        self.assertEqual(det.comp_text({'state': 'ask', 'slow': True}, tr), 'comp_wait >60 s')
        self.assertEqual(det.comp_text({'state': 'tx'}, tr), 'on TX')


class TestFold(_Base):
    def setUp(self):
        super().setUp()
        self.bar = AX25StatusFrame(self.gui, self.root)
        self.bar.pack(fill='x')
        self.root.deiconify()
        self.root.update()

    def test_closed_by_default_and_takes_no_room(self):
        self.assertFalse(self.bar.details_open)
        self.assertFalse(self.bar._details.winfo_ismapped())
        closed = self.bar.winfo_reqheight()
        self.bar.toggle_details()
        self.root.update()
        self.assertTrue(self.bar._details.winfo_ismapped())
        self.assertGreater(self.bar.winfo_reqheight(), closed)
        self.bar.toggle_details()
        self.root.update()
        self.assertEqual(self.bar.winfo_reqheight(), closed)

    def test_open_shows_the_connection_and_the_bar_stays(self):
        self.gui.conn = _station(vs=1, vr=3)
        self.bar.toggle_details()
        self.bar.update_status_bar()
        self.root.update()
        texts = [w.cget('text') for w in self.bar._details.winfo_children()]
        self.assertIn('1 / 3', texts)
        self.assertEqual(self.bar._status_vs_var.get(), 'VS/VR: 1/3')       # the bar as before

    def test_arrow_click_toggles(self):
        self.bar._details_arrow.event_generate('<Button-1>', x=1, y=1)
        self.root.update()
        self.assertTrue(self.bar.details_open)


class TestOptional(_Base):
    """ user 22.12.: approved 'if the extended upper status bar is optional' - off = the bar as before """
    def setUp(self):
        super().setUp()
        self.bar = AX25StatusFrame(self.gui, self.root)
        self.bar.pack(fill='x')
        self.root.deiconify()
        self.root.update()
        self.row = self.bar._details_arrow.master

    def test_default_on_arrow_first(self):
        self.assertTrue(self.bar.details_enabled)
        self.assertIs(self.row.pack_slaves()[0], self.bar._details_arrow)

    def test_off_is_the_bar_as_before(self):
        before = [w for w in self.row.pack_slaves() if w is not self.bar._details_arrow]
        self.bar.toggle_details()                   # even when it was open
        self.bar.set_details_enabled(False)
        self.root.update()
        self.assertEqual(self.row.pack_slaves(), before)
        self.assertFalse(self.bar._details.winfo_manager())
        self.gui.conn = _station(vs=2, vr=5)
        self.bar._details.show = lambda station: self.fail('details shown while off')
        self.bar.update_status_bar()
        self.assertEqual(self.bar._status_vs_var.get(), 'VS/VR: 2/5')

    def test_on_again_arrow_back_in_front_and_open_state_kept(self):
        self.bar.toggle_details()
        self.bar.set_details_enabled(False)
        self.bar.set_details_enabled(True)
        self.root.update()
        self.assertIs(self.row.pack_slaves()[0], self.bar._details_arrow)
        self.assertTrue(self.bar._details.winfo_ismapped())

    def test_config_off(self):
        with mock.patch.object(POPT_CFG, 'load_guiPARM_main', return_value={det.DETAILS_ENABLED_KEY: False}):
            bar = AX25StatusFrame(self.gui, self.root)
        self.assertFalse(bar.details_enabled)
        self.assertFalse(bar._details_arrow.winfo_manager())


class TestOptionalSaved(unittest.TestCase):
    def test_settings_round_trip(self):
        from gui.settings import general_model as model
        from test_cfg_general_settings import start
        gui, unit, log = start()
        gui.pop(model.AX25_DETAILS_KEY, None)
        form = model.form_from_cfg(gui, unit, log)
        self.assertTrue(form['ax25_details'])                       # old config: on, no change
        result, _errors = model.collect(form, gui, unit, log)
        self.assertNotIn('gui', model.changed_parts(result, gui, unit, log))
        form['ax25_details'] = False
        result, _errors = model.collect(form, gui, unit, log)
        self.assertIs(result['gui'][model.AX25_DETAILS_KEY], False)
        self.assertIn('gui', model.changed_parts(result, gui, unit, log))
        self.assertEqual(model.AX25_DETAILS_KEY, det.DETAILS_ENABLED_KEY)

    def test_main_window_saves_and_global_tab_switches(self):
        import inspect
        from gui.guiMain import guiMain
        from gui.guiMain.frames import guiMain_TabbedSideFrame as side_frame
        src = inspect.getsource(guiMain)
        self.assertIn('guiCfg[DETAILS_ENABLED_KEY] = bool(self.setting_ax25_details.get())', src)
        # submenu 'Bars' in the right-click menu of the side tab row (GUI-103, was in the Global tab)
        side = inspect.getsource(side_frame.SideTabbedFrame._add_bars_menu)
        self.assertIn('variable=root.setting_ax25_details', side)
        self.assertIn('command=root.apply_ax25_details', side)



class TestCompMark(unittest.TestCase):
    def test_marks(self):
        self.assertIsNone(det.comp_mark(None))
        self.assertIsNone(det.comp_mark({'state': 'off'}))
        self.assertEqual(det.comp_mark({'state': 'off', 'peer_can': True}), det.PEER_CAN_MARK)
        self.assertEqual(det.comp_mark({'state': 'on'})[0], '\u21c5\u25cf')
        self.assertEqual(det.comp_mark({'state': 'err'})[0], '\u21c5!')
        self.assertIsNone(det.comp_mark({'state': 'unknown'}))


class _ChGui:
    channel_index = 1

    def __init__(self, conns):
        self.conns = conns
        self.switched = []
        self.vars = {}

    @property
    def ui_client(self):
        # Fern-GUI S2: the channel buttons read the snapshots channels/channel_states, built by the core's code
        from gui_fake_client import CoreRowsClient
        return CoreRowsClient(lambda: self.conns)

    def get_ch_var(self, ch_index=0):
        return self.vars.setdefault(ch_index, SimpleNamespace(new_data_tr=False))

    def switch_channel(self, ch):
        self.switched.append(ch)


class TestChannelButtons(_Base):
    def build(self, conns):
        from gui.guiMain.frames.guiMain_ChBtnFrame import ChBtnFrame
        self.chgui = _ChGui(conns)
        frame = ChBtnFrame(self.chgui, self.root)
        frame.pack(fill='x')
        self.root.deiconify()
        frame.ch_btn_status_update()
        self.root.update()
        return frame

    def conn(self, snap=None):
        link = SimpleNamespace(snapshot=lambda: snap) if snap is not None else None
        return SimpleNamespace(to_call_str='MD2ABC', is_link=False, pipe=None, comp_link=link)

    def test_mark_follows_the_state(self):
        on = {'state': 'on'}
        frame = self.build({1: self.conn(on), 2: self.conn({'state': 'off', 'peer_can': True}), 3: self.conn()})
        self.assertEqual(frame.comp_mark_of(1), det.COMP_MARKS['on'])
        self.assertEqual(frame.comp_mark_of(2), det.PEER_CAN_MARK)
        self.assertIsNone(frame.comp_mark_of(3))
        self.assertIsNone(frame.comp_mark_of(4))                  # free channel
        on['state'] = 'off'
        frame.ch_btn_status_update()
        self.assertIsNone(frame.comp_mark_of(1))

    def test_mark_gone_when_the_channel_is_free_and_click_opens_channel(self):
        frame = self.build({5: self.conn({'state': 'on'})})
        label = frame._comp_marks[5][0]
        self.assertTrue(label.winfo_ismapped())
        label.event_generate('<Button-1>', x=1, y=1)
        self.root.update()
        self.assertEqual(self.chgui.switched, [5])
        self.chgui.conns.clear()
        frame.ch_btn_status_update()
        self.root.update()
        self.assertFalse(label.winfo_ismapped())


if __name__ == '__main__':
    unittest.main()
