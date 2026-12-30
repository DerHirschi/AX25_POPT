import cli  # noqa: F401  (import order)
"""
KOORDINATION F1 / CORE-257 part 3 (R82): on the remote GUI the port page refused to save - the GPIO pins came as
'***' (leaks.REDACTED; DEV-Core 4ec4276e8 / ca6c79326 send them, the AXIP numbers and parm_telnet as plain values
now) and were no number (tn_err_number). The page's side, for any field that still comes masked (a key of the
same pattern later, a secret inside parm_telnet): the mark is unchanged - no error, nothing new written, cfg.set
from the net keeps the core's value for it (cfg_port._keep_redacted); a value the user types is a change as before.
The marks are set here (mask()), not taken from leaks, so the tests hold whatever leaks masks; the way: the port
config -> the page's model (form_from_cfg / collect) -> the core's cfg.get / cfg.set from the net.
Inventions only (MD<n>xxx, RFC 5737).
"""
import unittest
from unittest import mock

from cfg.default_config import getNew_port_cfg
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin
from core.ui_port import cfg_port, commands
from core.ui_port.leaks import REDACTED, redact_result
from gui.settings.port_settings import model, protocol_model as pm


def port_cfg():
    cfg = getNew_port_cfg()
    cfg.update(parm_PortNr=1, parm_PortName='KISS1', parm_PortTyp='KISSTCP', parm_PortParm=('192.0.2.10', 10094),
               parm_StationCalls=['MD2AAA'], parm_dcd_source='gpio', parm_dcd_gpio_pin=17,
               parm_ptt_gpio_pin=27, parm_tx_confirm='gpio')
    return cfg


def mask(conf, *keys):
    """ the core's answer to a network client, with keys masked as a later leaks rule might """
    out = redact_result(conf)
    out.update({key: REDACTED for key in keys})
    return out


PINS = ('parm_dcd_gpio_pin', 'parm_ptt_gpio_pin')


class TestMaskedPins(unittest.TestCase):
    def setUp(self):
        self.local = port_cfg()
        self.remote = mask(self.local, *PINS)            # what the remote GUI got before 4ec4276e8

    def collect(self, **protocol):
        form = model.form_from_cfg(self.remote, station_keys=('MD2AAA',))
        form['protocol'].update(protocol)
        return model.collect(self.remote, form)

    def test_unchanged_page_saves(self):
        new, errors = self.collect()
        self.assertEqual([e for e in errors if e[0] in ('dcd_pin', 'ptt_pin')], [])
        self.assertEqual(new['parm_dcd_gpio_pin'], REDACTED)        # not touched ...
        self.assertEqual(new['parm_ptt_gpio_pin'], REDACTED)
        self.assertEqual(new['parm_tx_confirm'], 'gpio')            # ... the TX confirmation stays
        kept = cfg_port._keep_redacted({'1': new}, {'1': self.local})['1']   # ... the core keeps its value
        self.assertEqual((kept['parm_dcd_gpio_pin'], kept['parm_ptt_gpio_pin']), (17, 27))

    def test_typed_pin_is_a_change(self):
        new, errors = self.collect(ptt_pin='22')
        self.assertEqual([e for e in errors if e[0] == 'ptt_pin'], [])
        self.assertEqual(new['parm_ptt_gpio_pin'], 22)
        new, errors = self.collect(dcd_pin='x')
        self.assertIn(('dcd_pin', 'tn_err_number', ()), errors)

    def test_pin_checks_and_ptt_fields(self):
        form = pm.form_of(self.remote)
        self.assertEqual(pm.dcd_pin_errors(1, form, self.remote), [])
        self.assertEqual(pm.ptt_pin_errors(1, form, self.remote), [])
        self.assertTrue(pm.ptt_gpio_on(form, self.remote))          # tx_confirm 'gpio': the PTT fields show
        self.assertFalse(pm.ptt_gpio_on(form, dict(self.remote, parm_tx_confirm='off')))
        self.assertFalse(pm.ptt_gpio_on(form))                     # without cfg as before

    def test_local_unchanged(self):
        form = model.form_from_cfg(self.local, station_keys=('MD2AAA',))
        new, errors = model.collect(self.local, form)
        self.assertEqual([e for e in errors if e[0] in ('dcd_pin', 'ptt_pin')], [])
        self.assertEqual((new['parm_dcd_gpio_pin'], new['parm_ptt_gpio_pin']), (17, 27))
        self.assertFalse(pm.redacted('17', 17))
        self.assertFalse(pm.redacted('***', 17))                   # a mark typed over a real value: no mark kept


def telnet_port():
    from ax25.ax25_ports.telnet.config import FIXED_PORT_PARAMS, PORT_TYPE
    cfg = getNew_port_cfg()
    cfg.update(FIXED_PORT_PARAMS)
    cfg.update(parm_PortNr=2, parm_PortName='TN', parm_PortTyp=PORT_TYPE, parm_PortParm=('0.0.0.0', 10095),
               parm_StationCalls=['MD2TNT'])
    tn = model.telnet_collect(model.telnet_form({}))[0]
    tn.update(station='MD2TNT', banner='Willkommen', idle_timeout=tn['idle_timeout'] + 5 if 'idle_timeout' in tn
              else None, link_ports=[1], guest_login=True)
    cfg['parm_telnet'] = {k: v for k, v in tn.items() if v is not None}
    return cfg


class TestTelnetMasked(TmpDataDirMixin, unittest.TestCase):
    """ KOORDINATION zu F1: the Telnet page with parm_telnet masked - whole ('***', as leaks does today: the key
        names an address) or in part - never saves the defaults over the station's values """

    def setUp(self):
        super().setUp()
        self.local = telnet_port()
        self.cfg = Main_CFG()
        self.cfg.request_save = lambda *a, **k: None
        for name in ('_cfg',):
            p = mock.patch.object(cfg_port, name, lambda: self.cfg)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(cfg_port, '_audit_area')
        p.start()
        self.addCleanup(p.stop)
        version, value = self.cfg.get_area('port_cfgs')
        self.cfg.set_area('port_cfgs', {**value, 2: self.local}, version)
        p = mock.patch.dict(cfg_port._read_by, {'': {'port_cfgs'}}, clear=True)
        p.start()
        self.addCleanup(p.stop)

    def save(self, remote_conf, **telnet):
        """ the page's model on remote_conf, the user's edits, cfg.set from the net -> (errors, stored telnet) """
        version = self.cfg.get_area('port_cfgs')[0]
        form = model.form_from_cfg(remote_conf, station_keys=('MD2TNT',))
        form['telnet'].update(telnet)
        new, errors = model.collect(remote_conf, form)
        if errors:
            return errors, None
        commands._as_origin(lambda: cfg_port._cfg_set(None, 'port_cfgs', {2: new}, version,
                                                       self.cfg.versions.epoch), 'net')()
        return [], self.cfg.get_area('port_cfgs')[1][2]

    def test_today_plain_round_trip(self):
        """ today's redact_result (parm_telnet plain since ca6c79326): an unchanged page saves the same """
        errors, stored = self.save(redact_result(self.local))
        self.assertEqual(errors, [])
        self.assertEqual(stored['parm_telnet'], self.local['parm_telnet'])

    def test_whole_mask_unchanged_keeps_everything(self):
        errors, stored = self.save(dict(self.local, parm_telnet=REDACTED))
        self.assertEqual(errors, [])
        self.assertEqual(stored['parm_telnet'], self.local['parm_telnet'])
        self.assertEqual(stored['parm_StationCalls'], ['MD2TNT'])

    def test_whole_mask_one_edit_keeps_the_rest(self):
        errors, stored = self.save(dict(self.local, parm_telnet=REDACTED), banner='Neu')
        self.assertEqual(errors, [])
        self.assertEqual(stored['parm_telnet'], dict(self.local['parm_telnet'], banner='Neu'))

    def test_part_mask(self):
        part = dict(self.local['parm_telnet'], station=REDACTED, link_ports=REDACTED)
        errors, stored = self.save(dict(self.local, parm_telnet=part))
        self.assertEqual(errors, [])
        self.assertEqual(stored['parm_telnet'], self.local['parm_telnet'])
        self.assertEqual(stored['parm_StationCalls'], ['MD2TNT'])
        errors, stored = self.save(dict(self.local, parm_telnet=part), station='MD3NEW')
        self.assertEqual(errors, [])
        self.assertEqual(stored['parm_telnet']['station'], 'MD3NEW')
        self.assertEqual(stored['parm_StationCalls'], ['MD3NEW'])
        self.assertEqual(stored['parm_telnet']['link_ports'], [1])

    def test_local_unchanged(self):
        form = model.form_from_cfg(self.local, station_keys=('MD2TNT',))
        new, errors = model.collect(self.local, form)
        self.assertEqual(errors, [])
        self.assertEqual(new['parm_telnet'], self.local['parm_telnet'])
        self.assertNotIn(REDACTED, str(new))


class TestCoreRoundTrip(TmpDataDirMixin, unittest.TestCase):
    """ the core's own handlers: cfg.get port_cfgs (masked as for a network client) -> the page's model ->
        cfg.set from the net: the station keeps its pins, nothing refused (device check: '***' kept is no hit) """

    def setUp(self):
        super().setUp()
        self.cfg = Main_CFG()
        self.cfg.request_save = lambda *a, **k: None
        for target, value in ((cfg_port, '_cfg'),):
            p = mock.patch.object(target, value, lambda: self.cfg)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(cfg_port, '_audit_area')
        p.start()
        self.addCleanup(p.stop)
        version, value = self.cfg.get_area('port_cfgs')
        self.cfg.set_area('port_cfgs', {**value, 1: port_cfg()}, version)
        p = mock.patch.dict(cfg_port._read_by, {'': {'port_cfgs'}}, clear=True)
        p.start()
        self.addCleanup(p.stop)

    def test_save_unchanged_and_typed(self):
        answer = cfg_port._cfg_get(None, 'port_cfgs')
        remote = redact_result(answer['value'])
        remote[1] = conf = mask(remote[1], *PINS)
        self.assertEqual((conf['parm_dcd_gpio_pin'], conf['parm_ptt_gpio_pin']), (REDACTED, REDACTED))
        form = model.form_from_cfg(conf, station_keys=('MD2AAA',))
        new, errors = model.collect(conf, form)
        self.assertEqual([e for e in errors if e[0] in ('dcd_pin', 'ptt_pin')], [])
        commands._as_origin(lambda: cfg_port._cfg_set(None, 'port_cfgs', {**remote, 1: new},
                                                       answer['version'], answer.get('epoch')), 'net')()
        stored = self.cfg.get_area('port_cfgs')[1][1]
        self.assertEqual((stored['parm_dcd_gpio_pin'], stored['parm_ptt_gpio_pin']), (17, 27))
        self.assertEqual(stored['parm_tx_confirm'], 'gpio')


if __name__ == '__main__':
    unittest.main()
