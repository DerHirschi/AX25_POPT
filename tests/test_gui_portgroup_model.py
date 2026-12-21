"""Port group window, Tk-free model (PRIO 12, gui/portgroup/model.py)."""
import unittest

from ax25.ax25_ports.port_group import validate_groups, WARN_DOWN, WARN_SILENT, WARN_LATE_COPY
from cfg.string_tab_mon import STR_TABLE_MON
from gui.portgroup import model as m


def tr(key):
    return STR_TABLE_MON[key][1]        # English


PORTS = {
    1: dict(parm_PortName='VHF', parm_PortTyp='KISSTCP'),
    2: dict(parm_PortName='UHF', parm_PortTyp='KISSSER'),
    3: dict(parm_PortName='SDR', parm_PortTyp='KISSTCP'),
    4: dict(parm_PortName='Net', parm_PortTyp='AXIP'),
    5: dict(parm_PortName='Tel', parm_PortTyp='TELNET'),
}


def group(primary, members, **kw):
    cfg = dict(primary=primary, members=members)
    cfg.update(kw)
    return cfg


class TestPorts(unittest.TestCase):

    def test_only_radio_ports_are_listed(self):
        radio, other = m.port_list(PORTS)
        self.assertEqual([r['port'] for r in radio], [1, 2, 3])
        self.assertEqual(radio[0], dict(port=1, name='VHF', typ='KISSTCP'))
        self.assertEqual(other, [4, 5])

    def test_port_ids_as_strings(self):
        radio, _other = m.port_list({'2': PORTS[2]})
        self.assertEqual(radio[0]['port'], 2)


class TestForm(unittest.TestCase):

    def form(self, groups=None):
        return m.GroupForm(groups or {}, PORTS)

    def test_load_and_unchanged(self):
        form = self.form({1: group(1, [1, 2], name='Ost')})
        self.assertEqual(len(form.ids()), 1)
        self.assertEqual(form.label(form.ids()[0], tr), 'Ost (Port 1)')
        self.assertFalse(form.changed())

    def test_add_takes_a_free_port(self):
        form = self.form({1: group(1, [1, 2])})
        gid = form.add()
        self.assertEqual(form.cfg(gid)['primary'], 3)
        self.assertTrue(form.changed())
        self.assertIsNone(form.add())       # 1, 2, 3 are used; 4, 5 are no radio ports

    def test_port_of_another_group_can_not_be_taken(self):
        form = self.form({1: group(1, [1, 2])})
        gid = form.add()
        self.assertFalse(form.set_member(gid, 2, True))
        self.assertFalse(form.set_primary(gid, 1))
        rows = {r['port']: r for r in form.member_rows(gid, tr)}
        self.assertEqual(rows[2]['used_by'], 'in group Port 1')
        self.assertEqual(rows[3]['used_by'], '')

    def test_member_rx_only_primary(self):
        form = self.form({1: group(1, [1, 2])})
        gid = form.ids()[0]
        self.assertTrue(form.set_member(gid, 3, True))
        self.assertTrue(form.set_rx_only(gid, 3, True))
        self.assertFalse(form.set_rx_only(gid, 1, True))        # the primary sends
        self.assertEqual(form.senders(gid), [1, 2])
        self.assertTrue(form.set_primary(gid, 3))               # rx_only goes away
        cfg = form.cfg(gid)
        self.assertEqual((cfg['primary'], cfg['members'][0], cfg['rx_only']), (3, 3, []))

    def test_removing_the_primary_picks_a_sender(self):
        form = self.form({1: group(1, [1, 2, 3], rx_only=[2], tx_mode='fixed', tx_fixed=1,
                                   station_tx={'MD1TES': 1, 'MD2XYZ': 3})})
        gid = form.ids()[0]
        self.assertTrue(form.set_member(gid, 1, False))
        cfg = form.cfg(gid)
        self.assertEqual(cfg['primary'], 3)
        self.assertEqual(cfg['tx_fixed'], -1)
        self.assertEqual(cfg['station_tx'], {'MD2XYZ': 3})

    def test_numbers_are_clamped_like_the_core(self):
        form = self.form({1: group(1, [1, 2])})
        gid = form.ids()[0]
        self.assertEqual(form.set_field(gid, 'dedup_ms', 99999), 5000)
        self.assertEqual(form.set_field(gid, 'dedup_ms', 10), 200)
        self.assertEqual(form.set_field(gid, 'tx_guard_ms', 'x'), 150)      # not a number: kept
        self.assertEqual(form.set_field(gid, 'echo_ms', 100), 200)          # never below dedup_ms
        self.assertEqual(form.set_field(gid, 'tx_mode', 'nonsense'), 'primary')
        with self.assertRaises(KeyError):
            form.set_field(gid, 'members', [])

    def test_distance_band(self):
        form = self.form({1: group(1, [1, 2])})
        gid = form.ids()[0]
        self.assertEqual(form.set_dist(gid, 2, 30, 0), [30, 0])
        self.assertEqual(form.cfg(gid)['dist_km'], {2: [30, 0]})
        form.set_dist(gid, 2, 0, 0)
        self.assertEqual(form.cfg(gid)['dist_km'], {})

    def test_station_tx_only_to_senders(self):
        form = self.form({1: group(1, [1, 2, 3], rx_only=[3])})
        gid = form.ids()[0]
        self.assertTrue(form.set_station_tx(gid, 'md1tes', 2))
        self.assertFalse(form.set_station_tx(gid, 'MD2XYZ', 3))     # rx only
        self.assertEqual(form.cfg(gid)['station_tx'], {'MD1TES': 2})
        self.assertTrue(form.set_station_tx(gid, 'MD1TES', None))
        self.assertFalse(form.set_station_tx(gid, 'MD1TES', None))

    def test_to_cfg_keys_by_primary(self):
        form = self.form({1: group(1, [1, 2])})
        gid = form.ids()[0]
        form.set_primary(gid, 2)
        self.assertEqual(list(form.to_cfg()), [2])
        self.assertEqual(form.to_cfg()[2]['members'][:2], [2, 1])


class TestCheck(unittest.TestCase):

    def test_ok(self):
        form = m.GroupForm({1: group(1, [1, 2])}, PORTS)
        self.assertEqual(form.check(tr), [])
        self.assertTrue(form.can_save(tr))

    def test_one_port_is_an_error(self):
        form = m.GroupForm({}, PORTS)
        gid = form.add()
        self.assertEqual(form.check(tr), [(gid, m.LEVEL_ERROR, 'less than 2 ports')])
        self.assertFalse(form.can_save(tr))

    def test_no_primary(self):
        form = m.GroupForm({1: group(1, [1, 2])}, PORTS)
        gid = form.ids()[0]
        form.set_member(gid, 1, False)
        form.set_member(gid, 2, False)
        self.assertEqual(form.check(tr), [(gid, m.LEVEL_ERROR, 'no primary port')])

    def test_not_a_radio_port_from_an_old_config(self):
        form = m.GroupForm({1: group(1, [1, 4])}, PORTS)
        self.assertEqual(form.check(tr), [(form.ids()[0], m.LEVEL_ERROR, 'not a radio port: 4')])
        rows = {r['port']: r for r in form.member_rows(form.ids()[0], tr)}
        self.assertEqual(rows[4]['used_by'], 'not a radio port (any more)')

    def test_deleted_port_is_a_warning(self):
        form = m.GroupForm({1: group(1, [1, 2, 9])}, PORTS)
        self.assertEqual(form.check(tr), [(form.ids()[0], m.LEVEL_WARN, 'Port 9 is not set up and is left out.')])
        self.assertTrue(form.can_save(tr))

    def test_port_in_two_groups_from_an_old_config(self):
        form = m.GroupForm({1: group(1, [1, 2]), 3: group(3, [3, 2])}, PORTS)
        out = form.check(tr)
        self.assertIn((form.ids()[1], m.LEVEL_ERROR, 'port already in another group: 2'), out)

    def test_fixed_port_missing(self):
        form = m.GroupForm({1: group(1, [1, 2], tx_mode='fixed', tx_fixed=-1)}, PORTS)
        self.assertEqual(form.check(tr)[0][1:], (m.LEVEL_WARN, tr('pg_warn_fixed')))

    def test_every_core_text_has_a_translation(self):
        """ The texts of validate_groups() must match the patterns (a changed text breaks this) """
        types = {1: 'KISSTCP', 2: 'KISSTCP', 3: 'AXIP'}
        cases = [
            {-1: dict(primary=-1, members=[1, 2])},
            {1: dict(primary=1, members=[1, 2], rx_only=[1])},
            {1: dict(primary=1, members=[1, 3])},
            {1: dict(primary=1, members=[1])},
            {1: dict(primary=1, members=[1, 2, 7])},
            {7: dict(primary=7, members=[7, 1, 2])},
            {1: dict(primary=1, members=[1, 2]), 2: dict(primary=2, members=[2, 1])},
        ]
        seen = set()
        for groups in cases:
            warnings = []
            _valid, errors = validate_groups(groups, types, warnings)
            for text in errors + warnings:
                self.assertNotEqual(m.check_text(text, tr), text, text)
                seen.update(key for pattern, key in m._CHECK_TEXTS if pattern.match(text))
        self.assertEqual(seen, {key for _pattern, key in m._CHECK_TEXTS})


class TestStatus(unittest.TestCase):

    SNAP = dict(primary=1, cfg_primary=1, name='Ost', tx_mode='last_rx', on_air=2, stations=4,
                members=[dict(port=1, rx_only=False, rx=10, first=6, dup=4, echo=1, tx=3, tx_wait=0, only_here=1),
                         dict(port=2, rx_only=False, rx=8, first=4, dup=4, echo=0, tx=2, tx_wait=1, only_here=0),
                         dict(port=3, rx_only=True, rx=0, first=0, dup=0, echo=0, tx=0, tx_wait=0, only_here=0)],
                warn=[dict(port=3, code=WARN_SILENT, value=1800), dict(port=3, code=WARN_LATE_COPY, value=2)])

    def test_head(self):
        self.assertEqual(m.status_head(self.SNAP, tr),
                         'Primary port 1 · Sending: fastest on recent frames · 4 stations · on air: port 2')
        snap = dict(self.SNAP, primary=2, on_air=None)
        self.assertEqual(m.status_head(snap, tr).split(' · ')[0], 'Port 2 stands in for port 1')
        self.assertTrue(m.status_head(snap, tr).endswith('not sending'))

    def test_rows(self):
        rows = m.status_rows(self.SNAP, {1: 'VHF', 2: 'UHF'}, tr)
        self.assertEqual([r[0] for r in rows], [1, 2, 3])
        self.assertEqual(rows[0][1][:4], (1, 'VHF', 'primary', 10))
        self.assertEqual(rows[1][1][-1], 'sending')
        self.assertEqual(rows[1][2], ('up',))
        self.assertEqual(rows[2][1][2], 'RX only')
        self.assertEqual(rows[2][1][-1], 'hears nothing for 30 min, 2 late copies')
        self.assertEqual(rows[2][2], ('wait',))
        self.assertEqual(len(rows[0][1]), len(m.STATUS_COLUMNS))

    def test_down_is_red(self):
        snap = dict(self.SNAP, warn=[dict(port=1, code=WARN_DOWN, value=3)])
        rows = m.status_rows(snap, {}, tr)
        self.assertEqual(rows[0][2], ('down',))
        self.assertEqual(rows[0][1][-1], 'TNC link down (3×)')

    def test_unknown_warning_code_is_shown_raw(self):
        self.assertEqual(m.warn_text(dict(port=1, code='new_code', value=1), tr), 'new_code')


class TestStations(unittest.TestCase):

    def test_rows(self):
        rows = [dict(call='MD1TES', ports={1: 5, 2: 3}, first={1: 4}, last_s={1: 2.0}, only_here={},
                     first_port=1, last_port=2, tx_port=2, tx_reason='station', dist_km=42.4, age_s=75.0),
                dict(call='MD2XYZ', ports={2: 1}, first={}, last_s={}, only_here={}, first_port=None,
                     last_port=None, tx_port=1, tx_reason='primary', dist_km=None, age_s=4000)]
        out = m.station_rows(rows, {'md1tes': 2}, tr)
        self.assertEqual(out[0], ('MD1TES', ('MD1TES', '1 (5), 2 (3)', 1, 2, 'assigned to station', 2, '42 km', '75 s'),
                                  ('static',)))
        self.assertEqual(out[1][1], ('MD2XYZ', '2 (1)', '', 1, 'primary port', '', '', '66 min'))
        self.assertEqual(out[1][2], ())
        self.assertEqual(len(out[0][1]), len(m.STATION_COLUMNS))

    def test_primary_as_fallback_only_outside_mode_primary(self):
        row = [dict(call='MD1TES', tx_reason='primary', age_s=0)]
        self.assertEqual(m.station_rows(row, {}, tr)[0][1][4], 'primary port')
        self.assertEqual(m.station_rows(row, {}, tr, 'primary')[0][1][4], 'primary port')
        self.assertEqual(m.station_rows(row, {}, tr, 'last_rx')[0][1][4], 'primary port (fallback)')
        self.assertEqual(m.reason_text('held', 'best', tr), 'kept (link active)')

    def test_unknown_reason_raw(self):
        out = m.station_rows([dict(call='MD1TES', tx_reason='later', age_s=0)], {}, tr)
        self.assertEqual(out[0][1][4], 'later')

    def test_fmt_secs(self):
        self.assertEqual([m.fmt_secs(s) for s in (None, 5, 300, 7300, 200000)], ['', '5 s', '5 min', '2 h', '2 d'])

    def test_every_reason_and_warning_has_a_text(self):
        for key in list(m.REASON_KEYS.values()) + list(m.WARN_KEYS.values()):
            self.assertIn(key, STR_TABLE_MON)
        for mode in m.TX_MODES:
            self.assertIn('pg_mode_' + mode, STR_TABLE_MON)


if __name__ == '__main__':
    unittest.main()
