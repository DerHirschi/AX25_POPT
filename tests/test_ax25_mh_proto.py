"""
MH list: EAX.25 / DAMA seen on air (PLAN_PROTOKOLL P0 rest). The codec gives conf['eax'] for source
SSID reserved bits '01' (frame of a modulo-128 connection) and conf['dama'] for '10' (DAMA master,
PE1CHL EXTENDED.txt); '00' and '11' give no hint (review R17 S-1). The MH keeps the time of the last
such frame per station; a station sending to a known master counts as likely DAMA slave from 5 frames
(user decision P-13). Frames built byte by byte, see tests/test_ax25_eax_passive.py.
"""
import logging
import tempfile
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order: circular imports in PoPT)
from ax25.ax25_util import ax25MHList, ax25Statistics
from ax25.ax25_util.ax25MHList import MHList, MyHeard, DAMA_SLAVE_MIN_OBS
from tests.test_ax25_eax_passive import addr, decode, i_ctl, s_ctl, RR_BOTH, RR_EAX, RR_DAMA, RR_ZERO


def frame(src: str, dst: str, rr=RR_BOTH, ctl=b'\x03\xf0x', vias=()) -> bytes:
    """ src -> dst (command), optional digis that HAVE repeated it (H bit set) """
    call, _, ssid = src.partition('-')
    dcall, _, dssid = dst.partition('-')
    out = addr(dcall, int(dssid or 0), c=True) + addr(call, int(ssid or 0), last=not vias, rr=rr)
    for i, via in enumerate(vias):
        out += addr(via, 0, c=True, last=i == len(vias) - 1)
    return out + ctl


class _FakeUserDB:
    def get_entry(self, call, add_new=True):
        return SimpleNamespace(LOC='', Distance=0.0)

    def set_typ(self, **kwargs):
        pass

    def get_AXIP(self, call):
        return '', 0


def setUpModule():
    logging.disable(logging.WARNING)


def tearDownModule():
    logging.disable(logging.NOTSET)


class TestMHProto(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        for target, name, value in ((ax25MHList, 'CFG_mh_data_file', self._tmp.name + '/mh.popt'),
                                    (ax25MHList, 'USER_DB', _FakeUserDB())):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.mh = self.new_mh()

    @staticmethod
    def new_mh():
        return ax25Statistics.MH(SimpleNamespace(api=SimpleNamespace(set_dxAlarm=lambda: None)))

    def rx(self, raw: bytes, port_id=0, when=None):
        conf = decode(raw)
        conf['rx_time'] = when or datetime.now()
        self.mh.mh_input(conf, port_id, tx=False)
        self.mh.mh_task()

    def flags(self, call, port_id=-1):
        return self.mh.get_proto_flags(call, port_id)

    def test_eax_station(self):
        self.rx(frame('MD2XYZ-5', 'MD1ABC', RR_EAX, ctl=i_ctl(10, 20, False) + b'\xf0x'))
        f = self.flags('MD2XYZ-5')
        self.assertIsNotNone(f['eax_seen'])
        self.assertIsNone(f['dama_master_seen'])
        self.assertEqual([r['call'] for r in self.mh.get_proto_stations('eax')], ['MD2XYZ-5'])
        self.assertEqual(self.mh.get_proto_stations('dama_master'), [])

    def test_eax_u_frame_counts_too(self):
        """ PE1CHL/Linux clear the bit in U frames of the connection as well (UA, DISC ...) """
        self.rx(frame('MD2XYZ', 'MD1ABC', RR_EAX, ctl=b'\x73'))
        self.assertIsNotNone(self.flags('MD2XYZ')['eax_seen'])

    def test_dama_master_and_likely_slave(self):
        self.rx(frame('MD9DAM', 'MD3SLV', RR_DAMA, ctl=s_ctl(0, 1, True)))     # master polls
        self.assertTrue(self.flags('MD9DAM')['dama_master'])
        for n in range(1, DAMA_SLAVE_MIN_OBS + 1):
            self.rx(frame('MD3SLV', 'MD9DAM', ctl=b'\x01'))
            f = self.flags('MD3SLV')
            self.assertEqual(f['dama_slave_n'], n)
            self.assertEqual(f['dama_slave_likely'], n >= DAMA_SLAVE_MIN_OBS, n)
        self.assertFalse(self.flags('MD3SLV')['dama_master'])
        self.assertEqual([r['call'] for r in self.mh.get_proto_stations('dama_master')], ['MD9DAM'])
        self.assertEqual([r['call'] for r in self.mh.get_proto_stations('dama_slave')], ['MD3SLV'])

    def test_frames_to_a_non_master_do_not_count(self):
        self.rx(frame('MD4ANY', 'MD5ANY'))
        for _ in range(DAMA_SLAVE_MIN_OBS + 2):
            self.rx(frame('MD3SLV', 'MD4ANY'))
        self.assertEqual(self.flags('MD3SLV')['dama_slave_n'], 0)

    def test_master_on_other_port_does_not_count(self):
        self.rx(frame('MD9DAM', 'MD3SLV', RR_DAMA), port_id=1)
        self.rx(frame('MD3SLV', 'MD9DAM'), port_id=0)
        self.assertEqual(self.flags('MD3SLV', 0)['dama_slave_n'], 0)

    def test_old_master_does_not_count(self):
        old = datetime.now() - timedelta(days=2)
        self.rx(frame('MD9DAM', 'MD3SLV', RR_DAMA), when=old)
        self.assertFalse(self.flags('MD9DAM')['dama_master'])
        self.rx(frame('MD3SLV', 'MD9DAM'))
        self.assertEqual(self.flags('MD3SLV')['dama_slave_n'], 0)
        self.assertEqual(self.mh.get_proto_stations('dama_master'), [])
        self.assertEqual(len(self.mh.get_proto_stations('dama_master', max_age_s=None)), 1)

    def test_no_hint_for_00_and_11(self):
        self.rx(frame('MD6ZER', 'MD1ABC', RR_ZERO, ctl=b'\x00\xf0Hallo'))
        self.rx(frame('MD7ONE', 'MD1ABC', RR_BOTH))
        for call in ('MD6ZER', 'MD7ONE'):
            f = self.flags(call)
            self.assertEqual((f['eax_seen'], f['dama_master_seen'], f['dama_slave_n']), (None, None, 0), call)

    def test_digi_entry_gets_no_hint(self):
        """ the hint belongs to the sender; the digi that repeated it gets its own MH entry only """
        self.rx(frame('MD2XYZ', 'MD1ABC', RR_EAX, ctl=b'\x73', vias=('MD8DIG',)))
        self.assertIsNotNone(self.flags('MD2XYZ')['eax_seen'])
        self.assertIsNone(self.flags('MD8DIG')['eax_seen'])

    def test_port_filter_and_kind_check(self):
        self.rx(frame('MD2XYZ', 'MD1ABC', RR_EAX, ctl=b'\x73'), port_id=2)
        self.assertEqual(len(self.mh.get_proto_stations('eax', port_id=2)), 1)
        self.assertEqual(self.mh.get_proto_stations('eax', port_id=0), [])
        with self.assertRaises(ValueError):
            self.mh.get_proto_stations('nonsense')
        self.assertIsNone(self.mh.get_proto_flags('MD0NIX'))

    def test_saved_and_loaded(self):
        self.rx(frame('MD9DAM', 'MD3SLV', RR_DAMA))
        self.rx(frame('MD2XYZ', 'MD1ABC', RR_EAX, ctl=b'\x73'))
        self.mh.save_mh_data()
        mh2 = self.new_mh()
        self.assertTrue(mh2.get_proto_flags('MD9DAM')['dama_master'])
        self.assertIsNotNone(mh2.get_proto_flags('MD2XYZ')['eax_seen'])

    def test_entry_of_older_version(self):
        """ entries saved before P0 have no such attributes: defaults (also via _load_MH_update_ent) """
        f = MHList.proto_flags(SimpleNamespace())
        self.assertEqual((f['eax_seen'], f['dama_master'], f['dama_slave_likely']), (None, False, False))
        ent = MyHeard()
        self.assertEqual((ent.eax_seen, ent.dama_master_seen, ent.dama_slave_n), (None, None, 0))

    def test_label_and_sort(self):
        self.rx(frame('MD9DAM', 'MD3SLV', RR_DAMA))
        for _ in range(DAMA_SLAVE_MIN_OBS):
            self.rx(frame('MD3SLV', 'MD9DAM'))
        self.rx(frame('MD2XYZ', 'MD1ABC', RR_EAX, ctl=b'\x73'))
        self.rx(frame('MD7ONE', 'MD1ABC'))
        label = {c: MHList.proto_label(self.mh.mh_get_data_fm_call(c))
                 for c in ('MD9DAM', 'MD3SLV', 'MD2XYZ', 'MD7ONE')}
        self.assertEqual(label, {'MD9DAM': 'DAMA-M', 'MD3SLV': 'DAMA-S?', 'MD2XYZ': 'EAX', 'MD7ONE': ''})
        order = [e.own_call for e in self.mh.get_sort_mh_entry('proto', reverse=True).values()]
        self.assertEqual(order[0], 'MD7ONE')                  # '' first
        self.assertEqual(sorted(order), ['MD2XYZ', 'MD3SLV', 'MD7ONE', 'MD9DAM'])


class TestMHWindowColumn(unittest.TestCase):
    """ gui/guiMH/guiMH.py: column 'EAX/DAMA' after REJs, without a Tk window (fake self) """
    def test_row(self):
        """ Fern-S2: the label comes as field 'proto' of the mh.list row (mh_ui_port.row asks MHList.proto_label) """
        from gui.guiMH.guiMH import MHWin
        from gui.guiMH.mh_facade import MHEnt
        from ax25.ax25_util import mh_ui_port
        ent = MyHeard()
        ent.own_call, ent.port_id, ent.port, ent.pac_n, ent.rej_n = 'MD2XYZ', 0, '0', 3, 1
        ent.eax_seen = datetime.now()
        udb = SimpleNamespace(get_locator=lambda c: 'JO61', get_distance=lambda c: 12.0)
        core = SimpleNamespace(get_userDB=lambda: udb, get_aprs_ais=lambda: None)
        mh = SimpleNamespace(proto_label=MHList.proto_label, is_dx_alarm_f_call=lambda c: False)
        shown = MHEnt(mh_ui_port.row(core, mh, ent))
        fake = SimpleNamespace(_port_filter_var=SimpleNamespace(get=lambda: ''), _root_win=None)
        MHWin._format_tree_ent(fake, {'k': shown})
        row = fake._tree_data[0][0]
        self.assertEqual(row[:7], ('MD2XYZ', '0 0', 'JO61', '12.0', '3', '1', 'EAX'))
        self.assertEqual(len(row), 13)          # PRIO 99 a: the quality cell is the last value (empty here)
        self.assertEqual(row[-1], '')

    def test_old_core_without_label(self):
        from gui.guiMH.guiMH import MHWin
        from gui.guiMH.mh_facade import MHEnt
        fake = SimpleNamespace(_port_filter_var=SimpleNamespace(get=lambda: ''), _root_win=None)
        MHWin._format_tree_ent(fake, {'k': MHEnt({'call': 'MD2XYZ', 'distance': -1})})   # row without 'proto'
        self.assertEqual(fake._tree_data[0][0][6], '')

if __name__ == '__main__':
    unittest.main()
