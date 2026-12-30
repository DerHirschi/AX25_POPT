import cli  # noqa: F401  (import order: avoids circular imports)
"""
DEV-Config U1: metric/imperial units (cfg/units.py) and the 'unit_cfg' setting.
"""
import unittest

from cfg import units as U
from cfg import cfg_transfer as T
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin

IMP = 'imperial'
MET = 'metric'


class ConversionTest(unittest.TestCase):
    def test_known_values(self):
        self.assertAlmostEqual(U.km_to_mi(1.609344), 1.0)
        self.assertAlmostEqual(U.m_to_ft(0.3048), 1.0)
        self.assertAlmostEqual(U.kmh_to_mph(100), 62.137119, places=5)
        self.assertAlmostEqual(U.kmh_to_ms(36), 10.0)
        self.assertAlmostEqual(U.kmh_to_kn(1.852), 1.0)
        self.assertAlmostEqual(U.c_to_f(0), 32.0)
        self.assertAlmostEqual(U.c_to_f(100), 212.0)
        self.assertAlmostEqual(U.c_to_f(-40), -40.0)
        self.assertAlmostEqual(U.mm_to_in(25.4), 1.0)
        self.assertAlmostEqual(U.hpa_to_inhg(1013.25), 29.92, places=2)

    def test_round_trips(self):
        pairs = ((U.km_to_mi, U.mi_to_km), (U.m_to_ft, U.ft_to_m), (U.kmh_to_mph, U.mph_to_kmh),
                 (U.kmh_to_ms, U.ms_to_kmh), (U.kmh_to_kn, U.kn_to_kmh), (U.c_to_f, U.f_to_c),
                 (U.mm_to_in, U.in_to_mm), (U.hpa_to_inhg, U.inhg_to_hpa))
        for to, back in pairs:
            for value in (-12.5, 0, 1, 987.654):
                with self.subTest(fn=to.__name__, value=value):
                    self.assertAlmostEqual(back(to(value)), value)


class UnitCfgTest(unittest.TestCase):
    def test_default_metric(self):
        self.assertEqual(U.getNew_unit_cfg(), {'unit_system': MET, 'wind_unit': '', 'date_fmt': 'de'})   # P184 d

    def test_normalize(self):
        self.assertEqual(U.normalize_unit_cfg({'unit_system': ' Imperial '})['unit_system'], IMP)
        self.assertEqual(U.normalize_unit_cfg({'unit_system': 'nautical'})['unit_system'], MET)
        self.assertEqual(U.normalize_unit_cfg({'wind_unit': 'kn'})['wind_unit'], 'kn')
        self.assertEqual(U.normalize_unit_cfg({'wind_unit': 'bft'})['wind_unit'], '')
        self.assertEqual(U.normalize_unit_cfg(None), U.getNew_unit_cfg())
        self.assertEqual(U.normalize_unit_cfg({'unit_system': IMP, 'x': 1}),
                         {'unit_system': IMP, 'wind_unit': '', 'date_fmt': 'de'})

    def test_cfg_argument_forms(self):
        class Fake:
            def get_unit_cfg(self):
                return {'unit_system': IMP}
        for cfg in (IMP, {'unit_system': IMP}, Fake()):
            with self.subTest(cfg=cfg):
                self.assertTrue(U.is_imperial(cfg))
        self.assertFalse(U.is_imperial(object()))
        self.assertFalse(U.is_imperial(MET))


class FormatTest(unittest.TestCase):
    def test_distance(self):
        self.assertEqual(U.fmt_distance(12.345, MET), '12.3 km')
        self.assertEqual(U.fmt_distance(123.4, MET), '123 km')
        self.assertEqual(U.fmt_distance(0.85, MET), '850 m')
        self.assertEqual(U.fmt_distance(12.345, IMP), '7.7 mi')
        self.assertEqual(U.fmt_distance(0.128, IMP), '420 ft')
        self.assertEqual(U.fmt_distance(321.9, IMP), '200 mi')
        self.assertEqual(U.fmt_distance(12.345, MET, decimals=2), '12.35 km')

    def test_other_quantities(self):
        self.assertEqual(U.fmt_altitude(450, MET), '450 m')
        self.assertEqual(U.fmt_altitude(450, IMP), '1476 ft')
        self.assertEqual(U.fmt_speed(80, MET), '80 km/h')
        self.assertEqual(U.fmt_speed(80, IMP), '50 mph')
        self.assertEqual(U.fmt_wind(36, MET), '36 km/h')
        self.assertEqual(U.fmt_wind(36, IMP), '22 mph')
        self.assertEqual(U.fmt_wind(36, {'unit_system': MET, 'wind_unit': 'm/s'}), '10 m/s')
        self.assertEqual(U.fmt_wind(37.04, {'unit_system': IMP, 'wind_unit': 'kn'}), '20 kn')
        self.assertEqual(U.fmt_temperature(21.5, MET), '21.5 °C')
        self.assertEqual(U.fmt_temperature(21.5, IMP), '70.7 °F')
        self.assertEqual(U.fmt_rain(12.7, MET), '12.7 mm')
        self.assertEqual(U.fmt_rain(12.7, IMP), '0.50 in')
        self.assertEqual(U.fmt_pressure(1013.25, MET), '1013.2 hPa')
        self.assertEqual(U.fmt_pressure(1013.25, IMP), '29.92 inHg')

    def test_no_minus_zero(self):
        self.assertEqual(U.fmt_temperature(-0.01, MET), '0.0 °C')

    def test_not_a_number(self):
        for bad in (None, 'abc', float('nan'), float('inf'), True, [1]):
            with self.subTest(value=bad):
                self.assertEqual(U.fmt_distance(bad, MET), '')
                self.assertEqual(U.fmt_temperature(bad, IMP), '')
        self.assertEqual(U.fmt_distance('5', MET), '5.0 km')

    def test_units_and_display_values(self):
        self.assertEqual([U.distance_unit(MET), U.distance_unit(IMP)], ['km', 'mi'])
        self.assertEqual([U.altitude_unit(IMP), U.speed_unit(IMP), U.temperature_unit(IMP),
                          U.rain_unit(IMP), U.pressure_unit(IMP), U.wind_unit(IMP)],
                         ['ft', 'mph', '°F', 'in', 'inHg', 'mph'])
        self.assertEqual(U.to_display_distance(10, MET), 10)
        pairs = ((U.to_display_distance, U.from_display_distance),
                 (U.to_display_altitude, U.from_display_altitude),
                 (U.to_display_speed, U.from_display_speed),
                 (U.to_display_wind, U.from_display_wind),
                 (U.to_display_temperature, U.from_display_temperature),
                 (U.to_display_rain, U.from_display_rain),
                 (U.to_display_pressure, U.from_display_pressure))
        for cfg in (MET, IMP, {'unit_system': MET, 'wind_unit': 'kn'}):
            for to, back in pairs:
                with self.subTest(cfg=cfg, fn=to.__name__):
                    self.assertAlmostEqual(back(to(42.0, cfg), cfg), 42.0)


class ConfigTest(TmpDataDirMixin, unittest.TestCase):
    def test_setting_default_saved_and_reloaded(self):
        cfg = Main_CFG()
        self.assertEqual(cfg.get_unit_cfg()['unit_system'], MET)
        self.assertFalse(U.is_imperial(cfg))
        cfg.set_unit_cfg({'unit_system': IMP, 'wind_unit': 'kn'})
        cfg.save_MAIN_CFG_to_file()
        cfg2 = Main_CFG()
        self.assertEqual(cfg2.get_unit_cfg(), {'unit_system': IMP, 'wind_unit': 'kn', 'date_fmt': 'de'})
        self.assertEqual(U.fmt_wind(1.852, cfg2), '1 kn')

    def test_invalid_stored_value_reads_metric(self):
        cfg = Main_CFG()
        cfg._config['unit_cfg'] = {'unit_system': 'furlong'}
        self.assertEqual(cfg.get_unit_cfg()['unit_system'], MET)
        cfg.set_unit_cfg({'unit_system': 'furlong'})
        self.assertEqual(cfg._config['unit_cfg']['unit_system'], MET)

    def test_getter_returns_copy(self):
        cfg = Main_CFG()
        cfg.get_unit_cfg()['unit_system'] = IMP
        self.assertEqual(cfg.get_unit_cfg()['unit_system'], MET)

    def test_exported_in_general_section(self):
        cfg = Main_CFG()
        cfg.set_unit_cfg({'unit_system': IMP})
        doc = T.build_export(cfg, sections=['general'])
        self.assertEqual(doc['sections']['general']['unit_cfg']['unit_system'], IMP)


if __name__ == '__main__':
    unittest.main()
