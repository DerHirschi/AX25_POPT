import cli  # noqa: F401  (import order: avoids circular imports)
"""
GCV-96 (Blackbox R83 E10.08G, KOORDINATION>CORE-300): '--import-cfg --local' took digi_max_hops 0 and 9 and stored
them without a word; handbook: 1 to 7. Now a value outside 1..7 (or no whole number) is not taken: the local value
stays (the default 2 if that is unusable too), the preview names the path under kept_local.
"""
import unittest

from cfg import cfg_transfer as T
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin


class Rule(unittest.TestCase):
    def test_out_of_range_keeps_the_local_value(self):
        for bad in (0, 8, 9, -1, '3', 2.5, True, None):
            with self.subTest(bad=bad):
                new, kept = {'digi_max_hops': bad}, []
                T._digi_hops_in_range({'digi_max_hops': 4}, new, kept)
                self.assertEqual(new['digi_max_hops'], 4)
                self.assertEqual(kept, ['aprs_digi.digi_max_hops'])

    def test_unusable_local_value_gives_the_default(self):
        new, kept = {'digi_max_hops': 9}, []
        T._digi_hops_in_range({'digi_max_hops': 0}, new, kept)
        self.assertEqual(new['digi_max_hops'], 2)
        new, kept = {'digi_max_hops': 9}, []
        T._digi_hops_in_range(None, new, kept)
        self.assertEqual(new['digi_max_hops'], 2)

    def test_in_range_is_taken(self):
        """ counter-check: 1..7 come in unchanged, nothing kept """
        for good in range(1, 8):
            new, kept = {'digi_max_hops': good}, []
            T._digi_hops_in_range({'digi_max_hops': 4}, new, kept)
            self.assertEqual((new['digi_max_hops'], kept), (good, []))

    def test_constants_as_the_digi(self):
        from ax25aprs.aprs_limits_constant import DIGI_MAX_HOPS_DEFAULT, DIGI_MAX_HOPS_RANGE
        self.assertEqual((T.DIGI_MAX_HOPS_RANGE, T.DIGI_MAX_HOPS_DEFAULT),
                         (tuple(DIGI_MAX_HOPS_RANGE), DIGI_MAX_HOPS_DEFAULT))


class ImportEndToEnd(TmpDataDirMixin, unittest.TestCase):
    def _doc(self, hops):
        src = Main_CFG()
        digi = src.get_CFG_aprs_digi()
        digi['digi_max_hops'] = hops
        src.set_CFG_aprs_digi(digi)
        return T.loads_export(T.dumps_export(T.build_export(src, sections=['aprs'])))

    def test_import_local_and_plain(self):
        for local in (True, False):
            for hops, want in ((0, 3), (9, 3), (5, 5)):
                with self.subTest(local=local, hops=hops):
                    dst = Main_CFG()
                    digi = dst.get_CFG_aprs_digi()
                    digi['digi_max_hops'] = 3
                    dst.set_CFG_aprs_digi(digi)
                    doc = self._doc(hops)
                    preview = T.preview_import(dst, doc, sections=['aprs'], local=local)
                    kept = preview['aprs'].get('kept_local', [])
                    self.assertEqual('aprs_digi.digi_max_hops' in kept, hops != want, kept)
                    T.apply_import(dst, doc, sections=['aprs'], backup=False, local=local)
                    self.assertEqual(dst.get_CFG_aprs_digi()['digi_max_hops'], want)


if __name__ == '__main__':
    unittest.main()
