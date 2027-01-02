import cli  # noqa: F401  (import order: avoids circular imports)
"""
R83-2 D4 (user 02.01.): a C-text file held "\\033[1;36m" (backslash and letters) and PoPT sent the nine characters.
Now a station text the CLI loads (files: C, bye, info, long info, news, each variant, .utx) sends "\\033[",
"\\x1b[" / "\\x1B[", "\\e[" as ESC [ - only before '[', so a path "C:\\etc" stays; a real ESC stays; the stored
text is not changed. KOORDINATION>CORE-376 (user 02.01., ASCII art must never break): only for a text with its
switch 'ANSI' on (station config stat_parm_ansi_texts: 'ctx', '<variant>.ctx' ...); off / missing = byte for
byte as before, also "\\e[" and "\\033[" inside ASCII art; the user DB C-text stays literal. The send filter
afterwards removes the sequence for a peer without ANSI and keeps it for one with ANSI. The preview of the station
text tab (Tk-free model) shows the same. Calls MD<n>xxx.
"""
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fnc.ansi_notation import ansi_notation_to_esc
from fnc.ansi_strip import conn_text_out

ESC = '\x1b'
RAW = '\\033[1;36mHallo\\033[0m'
# ASCII art with backslashes, "\\e[" and "\\033[" as parts of the picture
ART = ' /\\_/\\\r( o.o )\\e[ \\033[ \\x1b[\r \\_^_/ C:\\e\r'


class TestNotation(unittest.TestCase):
    def test_three_notations(self):
        for raw in ('\\033[1;36m', '\\x1b[1;36m', '\\x1B[1;36m', '\\e[1;36m'):
            self.assertEqual(ansi_notation_to_esc(f'A{raw}B'), f'A{ESC}[1;36mB', raw)

    def test_only_before_bracket(self):
        for text in ('C:\\etc\\e.txt', 'C:\\e', '\\033', '\\x1b;', '\\e]0;t', 'ab\\\\', '\\x1c[1m', '\\03[1m'):
            self.assertEqual(ansi_notation_to_esc(text), text, text)

    def test_real_esc_and_many(self):
        self.assertEqual(ansi_notation_to_esc(f'{ESC}[1m\\e[0m \\033[32mX'), f'{ESC}[1m{ESC}[0m {ESC}[32mX')

    def test_not_a_str(self):
        for value in (None, b'\\033[1m', 7):
            self.assertIs(ansi_notation_to_esc(value), value)


def _peer(ansi):
    return SimpleNamespace(is_link=False, pipe=None, bbs_connection=None, to_call_str='MD2XYZ',
                           user_db_ent=SimpleNamespace(ansi=ansi, Encoding='UTF-8', software_str=''))


def _node_cli(ctext='', on=('ctx',), raw=RAW):
    """ a NODE CLI as tests/cli_fake builds it, with the user DB C-text of the other station; on: the texts with
    the switch 'ANSI' """
    from cli.cli_frontends.cliNODE import NodeCLI
    conn = MagicMock()
    conn.get_stat_cfg = {'stat_parm_Call': 'MD1NODE', 'stat_parm_ansi_texts': list(on)}
    conn.my_call_str, conn.to_call_str, conn.port_id, conn.is_link, conn.bbs_connection = \
        'MD1NODE', 'MD2XYZ', 0, False, False
    conn.user_db_ent = SimpleNamespace(Encoding='UTF-8', software_str='', CText=ctext, Language=1, cli_sidestop=0,
                                       sys_pw='', sys_pw_parm=[], TYP='', Name='x', bbs_newUser=False)
    conn.own_port.popt_handler.get_routing_engine.return_value = None
    sent = []
    conn.send_data.side_effect = lambda d, use_prp=False: sent.append(bytes(d))
    with patch('cli.cli_main.cliMain.get_str_fm_file', return_value=raw):
        c = NodeCLI(conn)
    c._encoding = ('UTF-8', 'ignore')
    c.can_sidestop = False
    sent.clear()
    return c, sent


class TestCli(unittest.TestCase):
    def load(self, name, on, raw=RAW):
        from cli.cli_main.cliMain import DefaultCLI
        from cfg.station_text_cfg import ansi_texts
        me = SimpleNamespace(_stat_cfg_index_call='MD1NODE', _ansi_texts=ansi_texts({'stat_parm_ansi_texts': on}))
        with patch('cli.cli_main.cliMain.get_str_fm_file', return_value=raw) as read:
            text = DefaultCLI.load_fm_file(me, name)
        read.assert_called_once()                               # read only - nothing is written back
        return text

    def test_file_text_loaded_with_esc(self):
        text = self.load('MD1NODE.ctx', ['ctx'])
        self.assertIn(f'{ESC}[1;36mHallo{ESC}[0m', text)
        self.assertNotIn('\\033', text)

    def test_switch_off_byte_for_byte(self):
        """ ASCII art: every text without the switch goes out as it is - also with a switch on another text """
        from fnc.str_fnc import zeilenumbruch_lines
        for name in ('MD1NODE.ctx', 'MD1NODE.btx', 'MD1NODE.itx', 'MD1NODE.litx', 'MD1NODE.atx', 'MD1NODE.utx',
                     'MD1NODE.afk.ctx'):
            for on in ([], ['btx'] if name != 'MD1NODE.btx' else ['ctx'], ['afk.btx']):
                self.assertEqual(self.load(name, on, ART), zeilenumbruch_lines(ART), (name, on))
        self.assertEqual(self.load('MD1NODE.ctx', None, ART), zeilenumbruch_lines(ART))        # key missing

    def test_each_text_and_variant_on_its_own(self):
        for name, key in (('MD1NODE.utx', 'utx'), ('MD1NODE.afk.ctx', 'afk.ctx'), ('MD1NODE.news.atx', 'news.atx')):
            self.assertIn(f'{ESC}[1;36m', self.load(name, [key]), name)
            self.assertIn('\\033[1;36m', self.load(name, ['ctx']), name)
        self.assertIn('\\033[1;36m', self.load('MD1NODE.afk.ctx', ['ctx', 'afk.btx']))   # only its own switch
        self.assertIn('\\033[1;36m', self.load('MD9OTH.ctx', ['ctx']))                    # not this station's

    def test_station_ctext_from_file(self):
        c, _sent = _node_cli()
        self.assertIn(f'{ESC}[1;36mHallo', c._c_text)
        c, _sent = _node_cli(on=(), raw=ART)
        self.assertNotIn(ESC, c._c_text)
        self.assertIn('( o.o )\\e[ \\033[ \\x1b[', c._c_text)

    def test_user_db_ctext_literal(self):
        """ the user DB C-text of a station has no switch: it goes out as it is """
        c, _sent = _node_cli(ctext='\\e[31mRot\\e[0m')
        self.assertEqual(c._c_text, '\\e[31mRot\\e[0m')
        self.assertEqual(c._connection.user_db_ent.CText, '\\e[31mRot\\e[0m')      # stored text unchanged

    def test_send_filter_after(self):
        """ the CLI's bytes, then the send filter of the connection (AX25Conn.send_data, conn_text_out) """
        c, sent = _node_cli()
        c.send_output(c._c_text, env_vars=False)
        data = b''.join(sent)
        self.assertIn(b'\x1b[1;36mHallo', data)
        self.assertEqual(conn_text_out(_peer('yes'), data), data)                   # peer with ANSI: kept
        plain = conn_text_out(_peer('no'), data)
        self.assertNotIn(b'\x1b', plain)
        self.assertNotIn(b'[1;36m', plain)                                          # the whole sequence goes
        self.assertIn(b'Hallo', plain)


class TestPreview(unittest.TestCase):
    def test_preview_as_sent(self):
        from gui.settings import station_text_model as M
        form = M.form_from_cfg({}, lambda _name: '', 'MD1NODE')
        normal = {'ctx': RAW}
        text, reason = M.preview(form, 'MD1NODE', 'ctx', None, normal_texts=normal, normal_ansi=['ctx'])
        self.assertEqual((text, reason), (f'{ESC}[1;36mHallo{ESC}[0m', 'normal'))
        self.assertEqual(M.preview(form, 'MD1NODE', 'ctx', None, normal_texts=normal)[0], RAW)   # switch off
        self.assertEqual(normal['ctx'], RAW)                                        # the editor text stays
        self.assertEqual(M.PREVIEW_ESC, '\u241b')

    def test_preview_variant_switch(self):
        from gui.settings import station_text_model as M
        form = M.form_from_cfg({'variants': ['afk'], 'port_variant': {0: 'afk'}}, lambda _name: RAW, 'MD1NODE')
        self.assertEqual(M.preview(form, 'MD1NODE', 'ctx', 0)[0], RAW)
        form['variants'][0]['ansi'] = {'ctx'}
        self.assertEqual(M.preview(form, 'MD1NODE', 'ctx', 0)[0], f'{ESC}[1;36mHallo{ESC}[0m')
        self.assertEqual(M.ansi_keys(form, ['utx']), ['utx', 'afk.ctx'])


if __name__ == '__main__':
    unittest.main()
