"""GUI-64/67: theme helpers without a display (fake widgets): colours and icons of a matplotlib toolbar."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest import mock

import gui.guiToplevelBase as base


DEFAULTS = {'background': '#d9d9d9', 'foreground': '#000000'}    # Tk's defaults for plain tk widgets


class FakeWidget:
    def __init__(self, cls, opts, children=(), image=None):
        self._cls, self._opts, self._children, self.conf = cls, set(opts), list(children), {}
        if image:
            self._image_file = image

    def winfo_class(self):
        return self._cls

    def keys(self):
        return list(self._opts)

    def winfo_children(self):
        return list(self._children)

    def configure(self, *args, **kw):
        if args:                                    # configure('background') -> (..., default, current)
            default = DEFAULTS.get(args[0], '')
            return (args[0], args[0], args[0].title(), default, self.conf.get(args[0], default))
        self.conf.update(kw)

    @staticmethod
    def winfo_rgb(colour):
        return str(colour).lower()


class TestThemeMplToolbar(unittest.TestCase):
    def _run(self, bar, fg='#ffffff'):
        style = mock.MagicMock()
        style.lookup.return_value = fg
        with mock.patch.object(base, 'theme_bg', return_value='#33393b'), \
                mock.patch.object(base.ttk, 'Style', return_value=style):
            base.theme_mpl_toolbar(bar)

    def test_buttons_take_the_theme_and_icons_are_recoloured(self):
        button = FakeWidget('Button', ('background', 'foreground', 'activebackground', 'highlightbackground'),
                            image='home.png')
        check = FakeWidget('Checkbutton', ('background', 'foreground', 'selectcolor'), image='zoom.png')
        label = FakeWidget('Label', ('background', 'foreground'))
        spacer = FakeWidget('Frame', ('background',))
        bar = FakeWidget('Frame', ('background',), [button, check, label, spacer])
        recoloured = []
        bar._set_image_for_button = recoloured.append
        self._run(bar)
        self.assertEqual(bar.conf, {'background': '#33393b'})
        self.assertEqual(button.conf, {'background': '#33393b', 'foreground': '#ffffff',
                                       'activebackground': '#33393b', 'highlightbackground': '#33393b'})
        self.assertEqual(check.conf['selectcolor'], '#33393b')
        self.assertEqual(label.conf, {'background': '#33393b', 'foreground': '#ffffff'})
        self.assertEqual(spacer.conf, {})                       # the separator line keeps its colour
        self.assertTrue(spacer.popt_separator)
        self.assertEqual(recoloured, [button, check])

    def test_no_theme_no_change(self):
        bar = FakeWidget('Frame', ('background',))
        with mock.patch.object(base, 'theme_bg', return_value=''):
            base.theme_mpl_toolbar(bar)
        self.assertEqual(bar.conf, {})

    def test_errors_do_not_escape(self):
        bar = FakeWidget('Frame', ('background',))
        bar.configure = mock.MagicMock(side_effect=base.tk.TclError('gone'))
        self._run(bar)


if __name__ == '__main__':
    unittest.main()
