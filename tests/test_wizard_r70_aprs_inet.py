"""
R70 L2 (audit R69, KOORDINATION>PLAN-WIZARD-35, with APRS>PLAN-WIZARD-7).

L2: the APRS assistant offers 'I-NET' (APRS-IS) as a beacon port when APRS-IS is on, is set up in the same run
or the call's beacon has it; the call's beacon ports are the start value (a second run keeps I-NET); a beacon
on I-NET alone is fine without a radio port; I-NET with APRS-IS off gives a note; the I-Gate stays radio only;
'I-NET' is stored in the form of ax25aprs.aprs_port_id.beacon_ports.
Example values: calls MD<n>xxx, addresses RFC 5737, ports from 10093.
"""
import unittest

from core.wizard import aprs_wizard, setup_check
from core.wizard.model import WizardRun

PORTS = {
    0: {'parm_PortName': 'Modem', 'parm_PortTyp': 'KISSTCP', 'parm_StationCalls': ['MD1ABC']},
    1: {'parm_PortName': 'AXIP', 'parm_PortTyp': 'AXIP', 'parm_StationCalls': []},
}
TELNET_ONLY = {2: {'parm_PortName': 'Telnet', 'parm_PortTyp': 'TELNET', 'parm_StationCalls': ['MD1ABC']}}
INET = aprs_wizard.INET_PORT


def _ais(**kw):
    cfg = {'ais_call': '', 'ais_pass': '', 'ais_loc': '', 'ais_lat': 0.0, 'ais_lon': 0.0,
           'ais_host': ('192.0.2.10', 10093), 'ais_active': False, 'aprs_beacons': {}}
    cfg.update(kw)
    return cfg


def _beacon_cfg(ports):
    return {'be_from': 'MD1ABC', 'be_enabled': True, 'be_ports': ports, 'be_symbol': '/-',
            'be_scheduler_cfg': {'repeat_min': 30}}


def _new_beacon():
    return {'be_scheduler_cfg': {}, 'be_text': '', 'be_symbol': '', 'be_from': 'NOCALL', 'be_via': '',
            'be_wide': 0, 'be_ports': [], 'be_enabled': False}


def _build(ais=None, ports=None):
    return aprs_wizard.build(_ais() if ais is None else ais, {'igate_ports': []}, PORTS if ports is None else ports,
                             ['MD1ABC'], 'JO62QM')


def _field(wizard, key):
    return [f for f in wizard.fields() if f.key == key][0]


def _values(wizard, key, state):
    return [c.value for c in _field(wizard, key).get_choices(state)]


def _walk(wizard, state):
    run = WizardRun(wizard, state=dict(state))
    while not run.is_preview():
        assert run.next(), run.errors
    return run


class TestInetChoice(unittest.TestCase):

    def test_the_constant_is_the_aprs_port_id(self):
        from ax25aprs.aprs_constant import APRS_INET_PORT_ID
        self.assertEqual(INET, APRS_INET_PORT_ID)
        self.assertEqual(setup_check.APRS_INET_PORT, APRS_INET_PORT_ID)

    def test_offered_only_with_aprs_is(self):
        state = {'aprs_call': 'MD1ABC', 'parts': ['beacon']}
        self.assertEqual(_values(_build(), 'be_ports', state), [0, 1])                   # APRS-IS off: radio only
        self.assertEqual(_values(_build(_ais(ais_active=True)), 'be_ports', state), [0, 1, INET])
        self.assertEqual(_values(_build(), 'be_ports', dict(state, parts=['beacon', 'is'])), [0, 1, INET])
        old = _ais(aprs_beacons={'MD1ABC': _beacon_cfg([0, INET])})
        self.assertEqual(_values(_build(old), 'be_ports', state), [0, 1, INET])          # the beacon has it
        # another call's beacon with I-NET does not count
        other = _ais(aprs_beacons={'MD2XYZ': _beacon_cfg([INET])})
        self.assertEqual(_values(_build(other), 'be_ports', state), [0, 1])

    def test_igate_stays_radio(self):
        state = {'aprs_call': 'MD1ABC', 'parts': ['beacon', 'is', 'igate']}
        self.assertEqual(_values(_build(_ais(ais_active=True)), 'igate_ports', state), [0, 1])

    def test_label_has_a_text_in_every_language(self):
        from cfg.string_tab_wizard import STR_TABLE_WIZARD
        for key in ('wz_aw_port_inet', 'wz_note_aw_inet_off'):
            self.assertEqual(len(STR_TABLE_WIZARD[key]), 11, key)
            self.assertTrue(all(STR_TABLE_WIZARD[key]), key)


class TestStartValueAndStore(unittest.TestCase):

    def test_second_run_keeps_inet(self):
        ais = _ais(ais_active=True, aprs_beacons={'MD1ABC': _beacon_cfg([1, INET])})
        run = _walk(_build(ais), {'parts': ['beacon'], 'aprs_call': 'MD1ABC'})
        self.assertEqual(run.state['be_ports'], [1, INET])
        cfg = aprs_wizard.build_beacon_cfg(run.state, _new_beacon(), lambda intervall=0: {'repeat_min': intervall})
        self.assertEqual(cfg['be_ports'], [1, INET])
        from ax25aprs.aprs_port_id import beacon_ports
        self.assertEqual(beacon_ports(cfg['be_ports']), cfg['be_ports'])               # the stored form

    def test_old_text_ports_and_gone_ports(self):
        ais = _ais(aprs_beacons={'MD1ABC': _beacon_cfg(['1', 'I-NET', 7, 'x'])})
        run = _walk(_build(ais), {'parts': ['beacon'], 'aprs_call': 'MD1ABC'})
        self.assertEqual(run.state['be_ports'], [1, INET])                              # 7 gone, 'x' no port

    def test_new_beacon_default_unchanged(self):
        run = _walk(_build(_ais(ais_active=True)), {'parts': ['beacon'], 'aprs_call': 'MD1ABC'})
        self.assertEqual(run.state['be_ports'], [0])                                    # the port with the call

    def test_inet_alone_without_radio_port(self):
        wizard = _build(_ais(ais_active=True), ports=TELNET_ONLY)
        run = _walk(wizard, {'parts': ['beacon'], 'aprs_call': 'MD1ABC'})
        self.assertEqual(run.state['be_ports'], [INET])
        # counter-check: no APRS-IS - no port at all, the step stops as before
        run = WizardRun(_build(ports=TELNET_ONLY), state={'parts': ['beacon'], 'aprs_call': 'MD1ABC'})
        while run.current_step().id != 'beacon':
            self.assertTrue(run.next(), run.errors)
        self.assertFalse(run.next())
        self.assertIn('wz_err_aw_no_port', repr(run.errors))

    def test_store_keeps_radio_ports_int(self):
        cfg = aprs_wizard.build_beacon_cfg({'aprs_call': 'MD1ABC', 'be_ports': ['0', 0, ' I-NET ', 'x', -1]},
                                           _new_beacon(), lambda intervall=0: {'repeat_min': intervall})
        self.assertEqual(cfg['be_ports'], [0, INET])


class TestInetNote(unittest.TestCase):

    def _keys(self, ais, state):
        return [n.text_key for n in aprs_wizard.notes(dict({'aprs_call': 'MD1ABC'}, **state), ais, {})]

    def test_note_when_aprs_is_stays_off(self):
        old = _ais(aprs_beacons={'MD1ABC': _beacon_cfg([INET])})
        self.assertIn('wz_note_aw_inet_off', self._keys(old, {'parts': ['beacon'], 'be_ports': [INET]}))
        self.assertIn('wz_note_aw_inet_off', self._keys(_ais(), {'parts': ['beacon', 'is'], 'be_ports': [INET],
                                                                  'is_active': False}))

    def test_no_note_counter_checks(self):
        self.assertNotIn('wz_note_aw_inet_off', self._keys(_ais(ais_active=True),
                                                            {'parts': ['beacon'], 'be_ports': [INET]}))
        self.assertNotIn('wz_note_aw_inet_off', self._keys(_ais(), {'parts': ['beacon', 'is'], 'be_ports': [INET],
                                                                     'is_active': True}))
        self.assertNotIn('wz_note_aw_inet_off', self._keys(_ais(), {'parts': ['beacon'], 'be_ports': [0]}))


if __name__ == '__main__':
    unittest.main()
