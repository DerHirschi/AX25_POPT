""" R42 leftovers (CLEANUP>GUI-10, BBS>GUI-49): rows with Spanish twice (12 entries), dead keys of the global side
page, the two fixed English texts of the FWDNEG window. The shown texts stay the same. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

from cfg.string_tab import STR_TABLE
from fnc.str_fnc import get_strTab

ES = 10


class TestRows(unittest.TestCase):
    def test_four_rows_have_eleven_languages_and_keep_their_spanish(self):
        for key, es in (('linkholder', 'Mantenedor de enlace'), ('clean_qso', 'Borrar QSO'),
                        ('new_beacon', 'Nueva baliza'), ('data', 'Datos')):
            self.assertEqual(len(STR_TABLE[key]), 11, key)
            self.assertEqual(get_strTab(key, ES), es, key)

    def test_no_row_longer_than_eleven(self):
        self.assertEqual(sorted(k for k, v in STR_TABLE.items() if len(v) > 11), [])

    def test_dead_keys_gone(self):
        for key in ('gtab_glb_svc', 'gtab_glb_sound'):
            self.assertNotIn(key, STR_TABLE)


class TestFwdnegTexts(unittest.TestCase):
    def test_no_fixed_english_texts(self):
        import inspect
        from gui.bbs_gui.bbs_settings import guiBBS_Fwdneg
        src = inspect.getsource(guiBBS_Fwdneg)
        self.assertNotIn("text='Info'", src)
        self.assertNotIn("format('BBS off')", src)
        self.assertIn("'bbs_fwdneg_no_bbs'", src)
        self.assertIn("'bbs_fwdneg_col_info'", src)


if __name__ == '__main__':
    unittest.main()
