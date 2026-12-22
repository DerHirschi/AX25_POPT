import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""Webmail stage 1 (user order 21.12., sketch DEV-Web/berichte/SKIZZE_WEBMAIL.md): the page and its script fit
together. No browser here - the layout was checked in the browser; these guard what breaks silently."""
import re
import unittest

from web.static_files import load_area


class TestWebmailPage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        files = load_area('bbs')
        cls.html = files['/index.html'].body.decode('utf-8')
        cls.js = files['/bbs.js'].body.decode('utf-8')
        cls.map_js = files['/map.js'].body.decode('utf-8')
        cls.css = files['/app.css'].body.decode('utf-8')
        cls.ids = set(re.findall(r'\bid="([^"]+)"', cls.html))

    def test_background_polls_marked(self):
        """ Hunt R42 W-H4: the timers of the pages send X-Poll (no activity for the idle timeout), clicks do not. """
        import os
        root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'web', 'static')
        texts = {}
        for name in ('bbs/bbs.js', 'bbs/map.js', 'sys/sys.js'):
            with open(os.path.join(root, name), encoding='utf-8') as f:
                texts[name] = f.read()
        self.assertIn("opt.headers['X-Poll'] = '1'", texts['bbs/bbs.js'])
        self.assertIn("opt.headers['X-Poll'] = '1'", texts['sys/sys.js'])
        self.assertIn('setInterval(function () { refreshCount(true); }, 60000)', texts['bbs/bbs.js'])
        self.assertIn("api('GET', '/api/conv/poll?after=' + convNext, null, true)", texts['bbs/bbs.js'])
        self.assertIn('load(true); }', texts['bbs/map.js'])
        self.assertIn('loadTrack(track.id, poll)', texts['bbs/map.js'])
        self.assertIn('load(true); schedule();', texts['sys/sys.js'])

    def test_every_id_of_the_scripts_is_in_the_page(self):
        """ $('x') of a missing element throws and stops the whole page (it happened with old ids). """
        for name, js in (('bbs.js', self.js), ('map.js', self.map_js)):
            used = set(re.findall(r"\$\('([A-Za-z0-9_-]+)'\)", js))
            self.assertTrue(used, name)
            self.assertEqual(sorted(used - self.ids), [], name)

    def test_ids_unique(self):
        found = re.findall(r'\bid="([^"]+)"', self.html)
        self.assertEqual(len(found), len(set(found)))

    def test_no_inline_style_or_handler(self):
        """ CSP style-src 'self' / script-src 'self': inline style attributes and on*= handlers never work. """
        self.assertIsNone(re.search(r'\sstyle="', self.html))
        self.assertIsNone(re.search(r'\son[a-z]+="', self.html))

    def test_shell_parts(self):
        for part in ('shell', 'folders', 'nav', 'rubrics', 'content', 'app', 'list', 'reader', 'prev', 'nextp',
                     'range', 'sort', 'show', 'search', 'q', 'keys', 'menu'):
            self.assertIn(part, self.ids, part)
        for view in ('app', 'pwform', 'conv', 'map'):           # views of the content, all inside #content
            content = self.html[self.html.index('id="content"'):self.html.index('id="keys"')]
            self.assertIn(f'id="{view}"', content, view)

    def test_frame_does_not_scroll(self):
        """ Same rule as the GUI (B-0400): in the shell the body has the window height and does not scroll. """
        rule = re.search(r'body\.in-shell\s*\{([^}]*)\}', self.css).group(1)
        self.assertIn('overflow: hidden', rule)
        self.assertIn('100dvh', rule)

    def test_texts_only_as_text(self):
        """ Everything from the BBS came over radio: never innerHTML / insertAdjacentHTML / document.write. """
        for js in (self.js, self.map_js):
            for bad in ('innerHTML', 'outerHTML', 'insertAdjacentHTML', 'document.write'):
                self.assertNotIn(bad, js)


if __name__ == '__main__':
    unittest.main()
