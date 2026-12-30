""" KOORDINATION>GUI-310 (user, GUI-303 decision): the alarm/status bar of the main window only draws characters that
    every tested system has (ws/ws2 Debian 12, vps, Pi 1 / Pi 2 Raspberry Pi OS, macOS 11, Win 7: fontconfig, PIL
    over the system fonts, Tk; probe and table in DEV-GUI/berichte/ICON_GLYPHEN_R82.md). U+26DD, U+26BF and U+24B6
    had no glyph on Pi OS / macOS / Win (an empty box), U+27BF came as an arrow in mono fonts. A new symbol of the bar
    is checked on all systems first, then added to CHECKED. """
import cli  # noqa: F401  (import order)
import unittest

# every character here was found on all 7 systems (2026-12-30, GUI-303/310 probe)
CHECKED = set('∞⊘⊛☈⨀⤨✉⇄A☎◐⊠⋈☁⌨⧉✕ ')
GONE = {'⛝': 'conn_block', '⚿': 'remote_lock', 'Ⓐ': 'new_aprs_mail', '➿': 'diesel'}


def bar_symbols() -> dict:
    from gui.guiMain.frames.guiMain_AlarmFrame import STATUS_FRM_CFG
    out = {}
    for name, icon in STATUS_FRM_CFG['icon_cfg'].items():
        for key, state in icon['state_cfg'].items():
            out[f'{name}.{key}'] = state.get('symbol', '')
    return out


class TestBarGlyphs(unittest.TestCase):
    def test_only_checked_characters(self):
        bad = {k: s for k, s in bar_symbols().items() if not set(s) <= CHECKED}
        self.assertEqual(bad, {})

    def test_the_four_are_gone(self):
        found = {k: s for k, s in bar_symbols().items() if set(s) & set(GONE)}
        self.assertEqual(found, {})

    def test_the_new_ones(self):
        sym = bar_symbols()
        self.assertEqual((sym['diesel.default_state'], sym['conn_block.default_state'],
                          sym['new_aprs_mail.default_state'], sym['remote_lock.default_state']), ('∞', '⊘', 'A✉', '⊠'))

    def test_dx_and_activity_signs(self):
        import inspect
        from gui.guiMain.frames import guiMain_AlarmFrame as af
        src = inspect.getsource(af.AlarmIconFrame)
        self.assertIn("text='✕'", src)
        self.assertTrue({'⧉', '✕'} <= CHECKED)


if __name__ == '__main__':
    unittest.main()
