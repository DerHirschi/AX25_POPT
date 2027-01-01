import cli  # noqa: F401  (import order: avoids circular imports)
"""
D13.28 (blackbox B13): a beacon (beacon_tasks, is_enabled) or an APRS beacon (aprs_ais.aprs_beacons, be_enabled) of an
imported configuration arrived switched on and sent after the start - a foreign file must not make this station send
(like the MAIL beacon and the APRS bulletins, IMPORT_NEVER_SWITCHED_ON). Now it arrives off unless the same beacon
is on here already; switching off is taken. Inventions only (MD<n>xxx).
"""
import os
import tempfile
import unittest

from cfg import cfg_transfer as T
from cfg.default_config import getNew_BEACON_cfg
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin


def beacon(call='MD1BCN', on=True, text='hallo'):
    out = getNew_BEACON_cfg()
    out.update(own_call=call, dest_call='BEACON', port_id=0, is_enabled=on, text=text)
    return out


class ImportBeaconsTest(TmpDataDirMixin, unittest.TestCase):
    def _doc(self, section, setup):
        src = Main_CFG()
        setup(src)
        return T.loads_export(T.dumps_export(T.build_export(src, sections=[section])))

    def _import(self, doc, section, setup, get, mode=T.MODE_MERGE):
        with tempfile.TemporaryDirectory() as tmp:
            here = os.getcwd()
            os.chdir(tmp)
            try:
                os.makedirs(os.path.join('data', 'userdata'))
                dst = Main_CFG()
                setup(dst)
                T.apply_import(dst, doc, modes={section: mode}, sections=[section], backup=False)
                return get(dst)
            finally:
                os.chdir(here)

    def beacons(self, doc, local=(), mode=T.MODE_MERGE):
        got = self._import(doc, 'beacons', lambda c: c.set_Beacon_tasks(list(local)), Main_CFG.get_Beacon_tasks, mode)
        return {b['own_call']: b['is_enabled'] for b in got}

    def test_beacon_arrives_off(self):
        doc = self._doc('beacons', lambda c: c.set_Beacon_tasks([beacon('MD1BCN'), beacon('MD2BCN', on=False)]))
        for mode in (T.MODE_MERGE, T.MODE_REPLACE):
            with self.subTest(mode=mode):
                self.assertEqual(self.beacons(doc, mode=mode), {'MD1BCN': False, 'MD2BCN': False})

    def test_same_beacon_on_here_stays_on(self):
        doc = self._doc('beacons', lambda c: c.set_Beacon_tasks([beacon('MD1BCN', text='neu')]))
        self.assertEqual(self.beacons(doc, local=[beacon('MD1BCN')], mode=T.MODE_REPLACE), {'MD1BCN': True})

    def test_switching_off_is_taken(self):
        doc = self._doc('beacons', lambda c: c.set_Beacon_tasks([beacon('MD1BCN', on=False)]))
        self.assertEqual(self.beacons(doc, local=[beacon('MD1BCN')], mode=T.MODE_REPLACE), {'MD1BCN': False})

    def test_aprs_beacon_arrives_off(self):
        def setup(on):
            def run(c):
                ais = c.get_CFG_aprs_ais()
                ais['aprs_beacons'] = {'MD1APR-1': {'be_enabled': on, 'be_text': 'MD1APR test'}} if on is not None \
                    else {}
                c.set_CFG_aprs_ais(ais)
            return run

        def get(c):
            return {k: v.get('be_enabled') for k, v in c.get_APRS_beacon_cfg().items()}
        doc = self._doc('aprs', setup(True))
        self.assertTrue(doc['sections']['aprs']['aprs_ais']['aprs_beacons']['MD1APR-1']['be_enabled'])
        self.assertEqual(self._import(doc, 'aprs', setup(None), get), {'MD1APR-1': False})
        self.assertEqual(self._import(doc, 'aprs', setup(True), get), {'MD1APR-1': True})   # on here already


if __name__ == '__main__':
    unittest.main()
