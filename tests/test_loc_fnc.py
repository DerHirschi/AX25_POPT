import ast
import sys
import unittest

sys.path.insert(0, '.')

from fnc.loc_fnc import (
    decimal_degrees_to_aprs,
    locator_distance,
    clean_locator,
    locator_to_coordinates,
    coordinates_to_locator,
)

# =============================================================================
# decimal_degrees_to_aprs
# =============================================================================

class TestDecimalDegreesToAprs(unittest.TestCase):
    def test_eastern_longitude(self):
        lat_s, lon_s = decimal_degrees_to_aprs(52.123, 13.456)
        assert lat_s == "5207.38N"
        assert lon_s == "01327.36E"

    def test_western_longitude(self):
        lat_s, lon_s = decimal_degrees_to_aprs(40.0, -8.123)
        assert lat_s == "4000.00N"
        assert lon_s == "00807.38W"

    def test_western_longitude_ct1drb(self):
        lat_s, lon_s = decimal_degrees_to_aprs(38.5625, -9.458333)
        assert lat_s == "3833.75N"
        assert lon_s == "00927.50W"

    def test_zero_longitude(self):
        lat_s, lon_s = decimal_degrees_to_aprs(51.5, 0.0)
        assert lat_s == "5130.00N"
        assert lon_s == "00000.00E"

    def test_southern_hemisphere(self):
        lat_s, lon_s = decimal_degrees_to_aprs(-33.86, 151.21)
        assert lat_s == "3351.60S"
        assert lon_s == "15112.60E"

    def test_south_west(self):
        lat_s, lon_s = decimal_degrees_to_aprs(-33.86, -18.0)
        assert lat_s == "3351.60S"
        assert lon_s == "01800.00W"

    def test_negative_zero_lat(self):
        lat_s, lon_s = decimal_degrees_to_aprs(-0.0, 10.0)
        # -0.0 >= 0 is True in Python -> 'N'
        assert lat_s == "0000.00N"

    def test_atlantic_mid(self):
        lat_s, lon_s = decimal_degrees_to_aprs(0.0, -30.0)
        assert lat_s == "0000.00N"
        assert lon_s == "03000.00W"

    def test_rounding_hundredths_up(self):
        lat_s, lon_s = decimal_degrees_to_aprs(48.858333, 2.294444)
        assert lat_s == "4851.50N"
        assert lon_s == "00217.67E"

    def test_near_western_boundary(self):
        lat_s, lon_s = decimal_degrees_to_aprs(10.0, -179.999)
        assert lon_s[-1] == "W"
        assert int(lon_s[:3]) == 179

    def test_near_eastern_boundary(self):
        lat_s, lon_s = decimal_degrees_to_aprs(10.0, 179.999)
        assert lon_s[-1] == "E"
        assert int(lon_s[:3]) == 179

    def test_near_south_pole(self):
        lat_s, lon_s = decimal_degrees_to_aprs(-89.999, 0.0)
        assert lat_s[-1] == "S"
        assert int(lat_s[:2]) == 89

    def test_near_north_pole(self):
        lat_s, lon_s = decimal_degrees_to_aprs(89.999, 0.0)
        assert lat_s[-1] == "N"
        assert int(lat_s[:2]) == 89

    def test_hundredths_rollover_doesnt_break(self):
        for lon in [0.001, -0.001, 0.0001, -0.0001]:
            _, lon_s = decimal_degrees_to_aprs(0.0, lon)
            assert "00" in lon_s

    def test_western_all_positive_output(self):
        lat_vals = [38.5625, 40.0, -33.0, 51.0, -20.0]
        lon_vals = [-9.458333, -8.123, -18.0, -0.5, -120.0]
        for lat in lat_vals:
            for lon in lon_vals:
                lat_s, lon_s = decimal_degrees_to_aprs(lat, lon)
                assert lon_s[-1] == "W"
                assert lat_s[-1] == ("N" if lat >= 0 else "S")
                assert 0 <= int(lat_s[:2]) <= 90
                assert 0 <= int(lon_s[:3]) <= 180

    def test_eastern_full_range(self):
        for lon_deg in range(1, 179, 5):
            _, lon_s = decimal_degrees_to_aprs(0.0, float(lon_deg))
            assert lon_s[-1] == "E"

    def test_western_full_range(self):
        for lon_deg in range(1, 179, 5):
            _, lon_s = decimal_degrees_to_aprs(0.0, -float(lon_deg))
            assert lon_s[-1] == "W"

    def test_consistency_sign_flip(self):
        """East/West should give same numeric part, different letter"""
        for lon_deg in range(1, 179, 10):
            _, e_lon = decimal_degrees_to_aprs(0.0, float(lon_deg))
            _, w_lon = decimal_degrees_to_aprs(0.0, -float(lon_deg))
            assert e_lon[:-1] == w_lon[:-1], f"numeric mismatch: {e_lon} vs {w_lon}"
            assert e_lon[-1] == "E" and w_lon[-1] == "W"


# =============================================================================
# locator_to_coordinates
# =============================================================================

class TestLocatorToCoordinates(unittest.TestCase):
    def test_4_char_locator(self):
        lat, lon = locator_to_coordinates("JN47")
        assert abs(lat - 47.5) < 0.0001
        assert abs(lon - 9.0) < 0.0001

    def test_6_char_locator_eastern(self):
        lat, lon = locator_to_coordinates("JN47gn")
        assert lat == 47.5625
        assert lon == 8.541667

    def test_6_char_locator_western(self):
        lat, lon = locator_to_coordinates("IM58gn")
        assert lat == 38.5625
        assert lon == -9.458333

    def test_8_char_locator(self):
        lat, lon = locator_to_coordinates("JN47gn98")
        assert abs(lat - 47.577083) < 0.0001
        assert abs(lon - 8.579167) < 0.0001

    def test_10_char_locator(self):
        lat, lon = locator_to_coordinates("JN47gn98ab")
        assert abs(lat - 47.575260) < 0.0001
        assert abs(lon - 8.575174) < 0.0001

    def test_4_char_western(self):
        lat, lon = locator_to_coordinates("IM58")
        assert abs(lat - 38.5) < 0.0001
        assert abs(lon - (-9.0)) < 0.0001

    def test_4_char_northern(self):
        lat, lon = locator_to_coordinates("KP00")
        assert lat > 0
        assert lon >= 0

    def test_4_char_southern(self):
        lat, lon = locator_to_coordinates("GG00")
        assert lat < 0
        assert lon < 0  # GG00 has negative longitude

    def test_invalid_length_odd(self):
        lat, lon = locator_to_coordinates("JN4")
        assert lat == 0.0
        assert lon == 0.0

    def test_invalid_length_2(self):
        lat, lon = locator_to_coordinates("JN")
        assert lat == 0.0
        assert lon == 0.0

    def test_invalid_length_12(self):
        lat, lon = locator_to_coordinates("JN47gn98ab12")
        assert lat == 0.0
        assert lon == 0.0

    def test_empty_string(self):
        lat, lon = locator_to_coordinates("")
        assert lat == 0.0
        assert lon == 0.0

    def test_line99_overwrite_bug_fixed(self):
        """Locator with spaces must still give correct coordinates"""
        lat_clean, lon_clean = locator_to_coordinates("JN47gn")
        lat_spaced, lon_spaced = locator_to_coordinates("JN47 gn")
        assert lat_spaced == lat_clean, "space in locator caused wrong lat"
        assert lon_spaced == lon_clean, "space in locator caused wrong lon"

    def test_special_chars_same_as_clean(self):
        lat_clean, lon_clean = locator_to_coordinates("IM58gn")
        lat_special, lon_special = locator_to_coordinates("IM-58_gn!")
        assert lat_special == lat_clean
        assert lon_special == lon_clean

    def test_pacific_10char(self):
        lat, lon = locator_to_coordinates("BK29xx11aa")
        assert lat != 0.0
        assert lon != 0.0

    def test_4_char_brazil(self):
        lat, lon = locator_to_coordinates("GH00")
        assert lat < 0
        assert lon < 0

    def test_4_char_australia(self):
        lat, lon = locator_to_coordinates("QF44")
        assert lat < 0
        assert lon > 0

    def test_locator_outside_world(self):
        """AA00 is bottom-left corner, should not crash"""
        lat, lon = locator_to_coordinates("AA00")
        assert isinstance(lat, float)
        assert isinstance(lon, float)

    def test_locator_high_end(self):
        """RR99 is top-right, should not crash"""
        lat, lon = locator_to_coordinates("RR99")
        assert isinstance(lat, float)
        assert isinstance(lon, float)


# =============================================================================
# coordinates_to_locator
# =============================================================================

class TestCoordinatesToLocator(unittest.TestCase):
    def test_eastern_6char(self):
        loc = coordinates_to_locator(47.5625, 8.541667)
        # Center of JN47gn falls in 8-char subsquare
        assert len(loc) >= 6
        assert loc[:4] == "JN47"

    def test_western_6char(self):
        loc = coordinates_to_locator(38.5625, -9.458333)
        assert len(loc) >= 6
        assert loc[:4] == "IM58"

    def test_north_pole_field(self):
        loc = coordinates_to_locator(89.0, 0.0)
        assert loc[1] >= "P"  # lat field is high

    def test_south_pole_field(self):
        loc = coordinates_to_locator(-89.0, 0.0)
        assert loc[1] <= "B"  # lat field is low

    def test_invalid_lat_high(self):
        loc = coordinates_to_locator(91.0, 0.0)
        assert loc == ""

    def test_invalid_lat_low(self):
        loc = coordinates_to_locator(-91.0, 0.0)
        assert loc == ""

    def test_invalid_lon_high(self):
        loc = coordinates_to_locator(0.0, 181.0)
        assert loc == ""

    def test_invalid_lon_low(self):
        loc = coordinates_to_locator(0.0, -181.0)
        assert loc == ""

    def test_invalid_type_str(self):
        loc = coordinates_to_locator("47.0", 8.0)
        assert loc == ""

    def test_ids_berlin(self):
        loc = coordinates_to_locator(52.52, 13.405)
        assert loc[:2] in ("JO", "JN")

    def test_ids_tokyo(self):
        loc = coordinates_to_locator(35.676, 139.650)
        assert loc[0] in ("P", "Q")

    def test_ids_newyork(self):
        loc = coordinates_to_locator(40.712, -74.006)
        assert loc[0] in ("F", "G")

    def test_ids_sydney(self):
        loc = coordinates_to_locator(-33.868, 151.209)
        assert loc[0] in ("Q", "R")

    def test_8_char_locator_output(self):
        loc = coordinates_to_locator(47.564583, 8.545833)
        assert len(loc) >= 6

    def test_prime_meridian(self):
        loc = coordinates_to_locator(51.5, 0.0)
        # 0° falls in field J (9*20=180 range from -180)
        assert loc[0] == "J"
        assert loc[1] == "O"

    def test_international_date_line_east(self):
        loc = coordinates_to_locator(0.0, 179.9)
        assert loc[0] >= "Q"

    def test_international_date_line_west(self):
        loc = coordinates_to_locator(0.0, -179.9)
        assert loc[0] < "D"

    def test_10_char_input_gives_precise_output(self):
        loc = coordinates_to_locator(47.564844, 8.546007)
        assert len(loc) >= 6


# =============================================================================
# locator_distance
# =============================================================================

class TestLocatorDistance(unittest.TestCase):
    def test_same_locator(self):
        d = locator_distance("JN47gn", "JN47gn")
        assert d == 0.0

    def test_short_distance(self):
        d = locator_distance("JN47gn", "JN47gq")
        assert 10 < d < 20

    def test_long_distance_east_west(self):
        d = locator_distance("JN47gn", "IM58gn")
        assert 1700 < d < 1850

    def test_berlin_paris(self):
        d = locator_distance("JO62", "IN78")
        assert 1200 < d < 1500

    def test_newyork_london(self):
        d = locator_distance("FN20", "IO91")
        assert 5300 < d < 5700

    def test_tokyo_sydney(self):
        d = locator_distance("PM95", "QF44")
        assert 7100 < d < 8100

    def test_invalid_input_defaults_to_zero(self):
        d = locator_distance("", "JN47gn")
        assert d >= 0

    def test_symmetry(self):
        d1 = locator_distance("JN47gn", "IM58gn")
        d2 = locator_distance("IM58gn", "JN47gn")
        assert abs(d1 - d2) < 0.1

    def test_same_continent(self):
        d = locator_distance("JN47gn", "JO62gn")
        assert 500 < d < 700


# =============================================================================
# clean_locator
# =============================================================================

class TestCleanLocator(unittest.TestCase):
    def test_upper_clean(self):
        assert clean_locator("JN47gn") == "JN47GN"

    def test_lowercase(self):
        assert clean_locator("jn47gn") == "JN47GN"

    def test_with_spaces(self):
        assert clean_locator("JN 47 gn") == "JN47GN"

    def test_with_special_chars(self):
        assert clean_locator("JN-47_gn!") == "JN47GN"

    def test_truncated_to_10(self):
        assert clean_locator("JN47gn98ab12") == "JN47GN98AB"

    def test_empty(self):
        assert clean_locator("") == ""

    def test_all_special(self):
        assert clean_locator("!@#$%^&*()") == ""

    def test_dash_separator(self):
        assert clean_locator("IM-58-gn") == "IM58GN"

    def test_newline_and_tab(self):
        assert clean_locator("JN\t47\ngn") == "JN47GN"


# =============================================================================
# Round-trip: locator ↔ coordinates ↔ locator
# =============================================================================

class TestRoundtripLocatorCoordinate(unittest.TestCase):
    LOCATORS_4 = ["JN47", "IM58", "FN20", "IO91", "QF44", "PM95", "GH00", "KP00"]
    LOCATORS_6 = ["JN47gn", "IM58gn"]
    LOCATORS_8 = ["JN47gn98", "IM58gn51"]

    def test_roundtrip_4char_may_expand(self):
        for loc in self.LOCATORS_4:
            lat, lon = locator_to_coordinates(loc)
            loc2 = coordinates_to_locator(lat, lon)
            assert loc2[:4] == loc, f"4-char prefix mismatch: {loc} -> {loc2}"

    def test_roundtrip_6char_may_expand(self):
        for loc in self.LOCATORS_6:
            lat, lon = locator_to_coordinates(loc)
            loc2 = coordinates_to_locator(lat, lon)
            # Center of 6-char cell falls in a specific 8-char subsquare
            assert loc2[:6] == loc, f"6-char prefix mismatch: {loc} -> {loc2}"

    def test_roundtrip_8char_may_expand(self):
        for loc in self.LOCATORS_8:
            lat, lon = locator_to_coordinates(loc)
            loc2 = coordinates_to_locator(lat, lon)
            # Should at least keep the 4-char prefix
            assert loc2[:4] == loc[:4]

    def test_locator_to_coords_nonzero(self):
        all_locs = self.LOCATORS_4 + self.LOCATORS_6 + self.LOCATORS_8
        for loc in all_locs:
            lat, lon = locator_to_coordinates(loc)
            assert lat != 0.0 or lon != 0.0

    def test_roundtrip_8char_reversible(self):
        """8-char: find coords, convert back, ensure 8-char result is >= original"""
        for loc in self.LOCATORS_8:
            lat, lon = locator_to_coordinates(loc)
            loc2 = coordinates_to_locator(lat, lon)
            assert len(loc2) >= 8


# =============================================================================
# APRS-specific: APRS format consistency
# =============================================================================

class TestAprsFormatConsistency(unittest.TestCase):
    def test_aprs_always_2_digit_lat_degrees(self):
        for lat in range(-89, 90, 5):
            lat_s, _ = decimal_degrees_to_aprs(float(lat), 0.0)
            deg_part = lat_s[:2]
            assert deg_part.isdigit() and len(deg_part) == 2

    def test_aprs_always_3_digit_lon_degrees(self):
        for lon in range(-179, 180, 5):
            _, lon_s = decimal_degrees_to_aprs(0.0, float(lon))
            deg_part = lon_s[:3]
            assert deg_part.isdigit() and len(deg_part) == 3

    def test_aprs_ending_N_S(self):
        for lat in range(-85, 86, 10):
            lat_s, _ = decimal_degrees_to_aprs(float(lat), 0.0)
            assert lat_s[-1] in ("N", "S")

    def test_aprs_ending_E_W(self):
        for lon in range(-175, 176, 10):
            _, lon_s = decimal_degrees_to_aprs(0.0, float(lon))
            assert lon_s[-1] in ("E", "W")

    def test_aprs_minutes_never_60(self):
        for lat in [x * 0.01 for x in range(-8999, 9000, 237)]:
            lat_s, _ = decimal_degrees_to_aprs(lat, 0.0)
            mins = int(lat_s[2:4])
            assert 0 <= mins < 60, f"lat minutes overflow: {lat} -> {lat_s}"

    def test_aprs_lon_minutes_never_60(self):
        for lon in [x * 0.01 for x in range(-17999, 18000, 313)]:
            _, lon_s = decimal_degrees_to_aprs(0.0, lon)
            mins = int(lon_s[3:5])
            assert 0 <= mins < 60, f"lon minutes overflow: {lon} -> {lon_s}"

    def test_aprs_hundredths_never_100(self):
        for lat in [x * 0.001 for x in range(-89999, 90000, 571)]:
            lat_s, _ = decimal_degrees_to_aprs(lat, 0.0)
            h = int(lat_s[5:7])
            assert 0 <= h <= 99, f"lat hundredths overflow: {lat} -> {lat_s}"
            _, lon_s = decimal_degrees_to_aprs(0.0, lat)
            h = int(lon_s[6:8])
            assert 0 <= h <= 99, f"lon hundredths overflow: {lat} -> {lon_s}"

    def test_hundredths_may_round_to_100(self):
        """round() can give 100 hundredths, carry must handle it"""
        lat_s, lon_s = decimal_degrees_to_aprs(0.0017, 0.0)
        assert lat_s[-1] in ("N", "S")

    def test_zero_degrees_formatted(self):
        lat_s, lon_s = decimal_degrees_to_aprs(0.0, 0.0)
        assert lat_s[:2] == "00"
        assert lon_s[:3] == "000"

    def test_a_prs_fixed_format_length(self):
        """APRS position format has fixed total length: 8 chars for lat, 9 for lon"""
        for lat in [x * 1.0 for x in range(-80, 81, 10)]:
            for lon in [x * 1.0 for x in range(-170, 171, 20)]:
                lat_s, lon_s = decimal_degrees_to_aprs(lat, lon)
                assert len(lat_s) == 8, f"bad lat length: {lat_s} for {lat}"
                assert len(lon_s) == 9, f"bad lon length: {lon_s} for {lon}"


# =============================================================================
# module structure (dead copy of locator_to_coordinates in a string, review 2026-12-20)
# =============================================================================

class TestModuleStructure(unittest.TestCase):
    def setUp(self):
        with open('fnc/loc_fnc.py', encoding='utf-8') as f:
            self.tree = ast.parse(f.read())

    def test_each_function_defined_once(self):
        names = [n.name for n in self.tree.body if isinstance(n, ast.FunctionDef)]
        self.assertEqual(len(names), len(set(names)), names)
        self.assertIn('locator_to_coordinates', names)

    def test_no_function_code_hidden_in_strings(self):
        for node in self.tree.body:
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) \
                    and isinstance(node.value.value, str):
                self.assertNotRegex(node.value.value, r'(?m)^\s*def \w+\(', f"line {node.lineno}")

    def test_center_of_cell_for_every_length(self):
        # cell sizes (lon x lat): 2 x 1 deg, 5' x 2.5', 0.5' x 0.25', 1.25" x 0.625"
        for loc, lat, lon in (('AA00', -89.5, -179.0),
                              ('AA00aa', -90 + 1 / 48, -180 + 1 / 24),
                              ('AA00aa00', -90 + 1 / 480, -180 + 1 / 240),
                              ('AA00aa00aa', -90 + 1 / 11520, -180 + 1 / 5760)):
            got = locator_to_coordinates(loc)
            self.assertAlmostEqual(got[0], lat, places=6, msg=loc)
            self.assertAlmostEqual(got[1], lon, places=6, msg=loc)


if __name__ == '__main__':
    unittest.main()
