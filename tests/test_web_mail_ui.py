import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""Webmail stage 1 (user order 21.12., sketch DEV-Web/berichte/SKIZZE_WEBMAIL.md): the page and its script fit
together. No browser here - the layout was checked in the browser; these guard what breaks silently."""
import os
import re
import unittest

from web.static_files import load_area


def _request_statements(js: str) -> list:
    """ every statement that starts with api(/send( (not 'return ...'): (line, text up to its ';' at depth 0) """
    out = []
    for m in re.finditer(r"(?m)^[ \t]*(?:api|send)\('", js):
        i = j = m.start()
        depth, quote = 0, None
        while j < len(js):
            c = js[j]
            if quote:
                if c == '\\':
                    j += 2
                    continue
                if c == quote:
                    quote = None
            elif c in '\'"`':
                quote = c
            elif c in '([{':
                depth += 1
            elif c in ')]}':
                depth -= 1
            elif c == ';' and depth == 0:
                break
            j += 1
        out.append((js.count('\n', 0, i) + 1, js[i:j]))
    return out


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

    def test_page_fixes_of_the_hunt(self):
        """ Hunt R42: list answers by generation and no double page step (W-H7), Enter on a focused button stays
        the button's (W-H8), 'Passwort geändert' after the list (W-H9), no wrapped map box at low zoom (W-H10). """
        import os
        root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'web', 'static', 'bbs')
        with open(os.path.join(root, 'bbs.js'), encoding='utf-8') as f:
            bbs = f.read()
        with open(os.path.join(root, 'map.js'), encoding='utf-8') as f:
            map_js = f.read()
        self.assertIn('if ((dir === 1 || dir === -1) && listBusy) { return Promise.resolve(); }', bbs)
        self.assertIn('if (gen !== listGen) { return; }', bbs)
        self.assertIn("t.tagName === 'BUTTON' || t.tagName === 'A'", bbs)
        self.assertIn("Promise.resolve(selectBox(box, rubric)).then(function () { status('Passwort geändert.'); });",
                      bbs)
        self.assertIn('return load(null);', bbs)
        self.assertIn('if (b.w * 1.2 >= worldSize(view.z)) { return \'\'; }', map_js)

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

    def test_list_fits_phone(self):
        """ Browser hunt 375x812: the list column grew to the min width of its content (378 px) and pushed the
        date column out - the list pane has one column that may shrink. """
        rule = re.search(r'\.list-pane\s*\{([^}]*)\}', self.css).group(1)
        self.assertIn('grid-template-columns: minmax(0, 1fr)', rule)

    def test_every_request_handles_lost_network(self):
        """ Browser hunt: with the server gone (stopped, Wi-Fi lost) requests without .catch gave unhandled
        rejections, and 'Einen Moment …' / 'Anmeldung …' stayed for good. Every request statement of the three
        pages ends in .catch, or returns its promise into a chain that has one. """
        sys_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'web', 'static', 'sys',
                                'sys.js')
        with open(sys_path, encoding='utf-8') as f:
            sys_js = f.read()
        for name, js in (('bbs.js', self.js), ('map.js', self.map_js), ('sys.js', sys_js)):
            found = _request_statements(js)
            self.assertGreater(len(found), 1, name)
            for line, text in found:
                self.assertRegex(text, r'\)\.catch\((offline|function)', '%s:%d' % (name, line))

    def test_requests_end_after_a_timeout(self):
        """ Hunt O-3: on a half open connection a request never ended - the System-Web stood still (busy stayed
        true). Both pages abort every request after REQ_TIMEOUT_MS, longer than the converse poll waits. """
        from web.conv_hub import POLL_WAIT
        sys_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'web', 'static', 'sys',
                                'sys.js')
        with open(sys_path, encoding='utf-8') as f:
            sys_js = f.read()
        for name, js in (('bbs.js', self.js), ('sys.js', sys_js)):
            ms = int(re.search(r'const REQ_TIMEOUT_MS = (\d+);', js).group(1))
            self.assertGreater(ms, POLL_WAIT * 1000 + 5000, name)
            self.assertEqual(js.count('fetch('), 1, name)                      # one place sends
            self.assertIn('opt.signal = ctl.signal', js, name)
            self.assertIn('ctl.abort()', js, name)

    def test_texts_only_as_text(self):
        """ Everything from the BBS came over radio: never innerHTML / insertAdjacentHTML / document.write. """
        for js in (self.js, self.map_js):
            for bad in ('innerHTML', 'outerHTML', 'insertAdjacentHTML', 'document.write'):
                self.assertNotIn(bad, js)


if __name__ == '__main__':
    unittest.main()
