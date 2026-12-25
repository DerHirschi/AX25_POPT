"""
User report on 2.127.80 (KOORDINATION, R63 VORRANG): in the main text monitor every frame, TX and RX, was red - the
port colours set per port were gone. The monitor stream of the core (core/ui_port/streams.py) carries the port id
only, not the port's configuration; the frame conf had no 'port_conf' any more, mon_format.frame_tag() made
'tx-1' / 'rx-1' of it and the text kept its default foreground (MON_SYS_MSG_CLR_FG, red). Also the port name was
missing in every monitor line.
Here the whole way: frames into the core's monitor stream, read by the real StreamReader over a client that freezes
its answers as the real UiClient does (core.ui_port.plain.freeze), drawn by the main monitor into a real Tk text;
the ports reach the snapshot only after the monitor set its tags (a port the core opens later).
Tk part: xvfb-run -a. Calls MD<n>xxx only.
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import itertools
import tkinter as tk
import unittest
from types import SimpleNamespace

from cfg.cfg_mirror import CfgMirror
from core.ui_port.plain import freeze
from core.ui_port.streams import streams
from device_fakes import ui_frame_bytes
from gui.guiMain.ui_streams_tk import StreamReader
from gui_fake_client import CoreRowsClient

PORT_CFGS = {
    1: {'parm_PortNr': 1, 'parm_PortName': 'KISS1', 'parm_PortTyp': 'KISSSER',
        'parm_mon_clr_tx': '#123456', 'parm_mon_clr_rx': '#abcdef', 'parm_mon_clr_bg': '#000000'},
    2: {'parm_PortNr': 2, 'parm_PortName': 'AXIP2', 'parm_PortTyp': 'AXIP',
        'parm_mon_clr_tx': '#fedcba', 'parm_mon_clr_rx': '#0f0f0f', 'parm_mon_clr_bg': '#101010'},
}


class FrozenClient(CoreRowsClient):
    """ the core's own queries; snapshots (as 'ports') frozen as the real UiClient hands them out (queries.py) """

    def query(self, name, /, **args):
        from core.ui_port.queries import SNAPSHOTS
        got = super().query(name, **args)
        return freeze(got) if name in SNAPSHOTS else got


def frame_conf(text, port, tx):
    from ax25.ax25_l2.ax25dec_enc import AX25Frame
    frame = AX25Frame()
    frame.decode_ax25frame(ui_frame_bytes('MD1ABC', 'MD2XYZ', text))
    conf = dict(frame.get_frame_conf())
    conf.update(tx=tx, port=port)
    return conf


def world(ports):
    """ (gui root, mirror): a client over the core's queries, its 'ports' from the dict ports (filled later) """
    client = FrozenClient(dict, port_manager=SimpleNamespace(ax25_ports=ports),
                          api=SimpleNamespace(get_stat_calls_fm_port=lambda _p: []))
    mirror = CfgMirror(client=client)
    mirror.get_port_CFG_fm_id = lambda pid: freeze(PORT_CFGS.get(pid, {}))   # the mirror's copy: frozen
    return SimpleNamespace(ui_client=client, ui_collector=None, cfg_mirror=mirror, mon_colors=None), mirror


def open_ports(ports):
    for pid, cfg in PORT_CFGS.items():
        ports[pid] = SimpleNamespace(portname=cfg['parm_PortName'], _port_cfg=dict(cfg))


class TestStreamCarriesThePortConf(unittest.TestCase):

    def test_port_conf_back_on_every_frame(self):
        ports = {}
        open_ports(ports)
        gui, _mirror = world(ports)
        reader = StreamReader(gui)
        reader.monitor_confs()                                  # the first read switches the stream on
        st = streams(gui.ui_client.core)
        st.feed_monitor(frame_conf(b'eins', 1, True))
        st.feed_monitor(frame_conf(b'zwei', 2, False))
        st.feed_monitor(frame_conf(b'drei', 7, False))          # a port without configuration in the mirror
        got = reader.monitor_confs()
        self.assertEqual([(c['port'], c['port_conf']['parm_PortNr'], c['port_conf'].get('parm_PortName'))
                          for c in got], [(1, 1, 'KISS1'), (2, 2, 'AXIP2'), (7, 7, None)])
        self.assertIs(type(got[0]['port_conf']), dict)          # a plain copy per frame, never the mirror's own
        self.assertIsNot(got[0]['port_conf'], got[1]['port_conf'])
        from gui.guiMain.mon_format import frame_tag
        self.assertEqual([frame_tag(c) for c in got], ['tx1', 'rx2', 'rx7'])


class TestMainMonitorColours(unittest.TestCase):

    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def monitor(self, gui):
        from gui.guiMain.frames.guiMain_MonFrame import MonitorFrame

        class Scroller:
            def at_end(self):
                return True

            def after_insert(self, *_a):
                pass

            def cut_top(self, n):
                text.delete('1.0', f'{n + 1}.0')
        var = lambda v: SimpleNamespace(get=lambda: v)           # noqa: E731
        mon = MonitorFrame.__new__(MonitorFrame)
        text = tk.Text(self.root)
        mon.__dict__.update(mon_txt=text, _gui_root=gui, _scroller=Scroller(), _mon_dec_dist_var=var(False),
                            _mon_dec_aprs_var=var(False), _mon_dec_nr_var=var(False), _mon_prp_dec_var=var('off'),
                            _mon_dec_hex_var=var(False), _setting_mon_encoding=var('Auto'))
        return mon

    def colours_of_lines(self, mon):
        """ [(line text, foreground of its port tag)] - '' when no tag colours it (the text's red then) """
        text = mon.mon_txt
        out = []
        last = int(text.index('end-1c').split('.')[0])
        for line in range(1, last + 1):
            idx = f'{line}.2'
            words = text.get(f'{line}.0', f'{line}.end')
            if not words.strip():
                continue
            tags = [t for t in text.tag_names(idx) if t[:2] in ('tx', 'rx')]
            out.append((words, text.tag_cget(tags[-1], 'foreground') if tags else ''))
        return out

    def test_tx_and_rx_in_the_port_colour_also_when_the_ports_come_after_set_tags(self):
        ports = {}                                              # the snapshot 'ports' empty at set_tags
        gui, _mirror = world(ports)
        mon = self.monitor(gui)
        mon.set_tags()
        self.assertNotIn('tx1', mon.mon_txt.tag_names())
        open_ports(ports)                                       # the core opens the ports
        reader = StreamReader(gui)
        reader.monitor_confs()
        st = streams(gui.ui_client.core)
        st.feed_monitor(frame_conf(b'eins', 1, True))
        st.feed_monitor(frame_conf(b'zwei', 1, False))
        st.feed_monitor(frame_conf(b'drei', 2, True))
        st.feed_monitor(frame_conf(b'vier', 2, False))
        mon.monitor_q_task(reader.monitor_confs())
        got = self.colours_of_lines(mon)
        self.assertNotIn('', [c for _w, c in got], got)            # no line in the text's default red
        # a frame is a few lines: one colour per frame, in order
        self.assertEqual([c for c, _g in itertools.groupby(c for _w, c in got)],
                         ['#123456', '#abcdef', '#fedcba', '#0f0f0f'], got)
        heads = [w for w, _c in got if 'MD1ABC' in w]               # the header line of every frame
        self.assertEqual(len(heads), 4, got)
        self.assertTrue(all('KISS1' in w for w in heads[:2]) and all('AXIP2' in w for w in heads[2:]), heads)

    def test_set_tags_with_the_ports_in_the_snapshot(self):
        ports = {}
        open_ports(ports)
        gui, _mirror = world(ports)
        mon = self.monitor(gui)
        mon.set_tags()
        self.assertEqual(mon.mon_txt.tag_cget('rx2', 'foreground'), '#0f0f0f')
        self.assertEqual(mon.mon_txt.tag_cget('tx1', 'background'), '#000000')

    def test_category_colour_stays_on_top_of_a_new_port_tag(self):
        from gui.guiMain.mon_color_model import CATEGORIES, tag_name
        ports = {}
        gui, _mirror = world(ports)
        mon = self.monitor(gui)
        mon.set_tags()
        open_ports(ports)
        from gui.guiMain.frames.guiMain_MonFrame import new_port_tag
        self.assertTrue(new_port_tag(mon, 'rx1'))
        order = list(mon.mon_txt.tag_names())
        self.assertLess(order.index('rx1'), order.index(tag_name(CATEGORIES[0])))
        self.assertFalse(new_port_tag(mon, 'rx-1'))             # never a tag for no port
        self.assertFalse(new_port_tag(mon, tag_name(CATEGORIES[0])))


if __name__ == '__main__':
    unittest.main()
