"""
FT bug hunt r42 (KOORDINATION>FILETRANSFER-24): FBB (BGET) sends only '#BIN#<len>'; the name is in the line before,
'Ready to send <name> with AUTOBIN protocol.'. PoPT takes it from there, made safe (base name only, no path or
drive, no control characters, length limited, an existing file is never replaced), else ft_<time>.dat.
"""
import os
import unittest

from ax25.ax25_ft.ax25FileTransfer import ft_rx_header_lookup, name_from_ready_line
from test_ft_bin import DATA, _Base
from ft_loopback import FtLoopback, ft_env


def ready(name: bytes) -> bytes:
    return b'Ready to send ' + name + b' with AUTOBIN protocol.'


class TestReadyLine(unittest.TestCase):
    def test_fbb_line(self):
        self.assertEqual(name_from_ready_line(ready(b'FTJ100K.BIN')), 'FTJ100K.BIN')
        self.assertEqual(name_from_ready_line(b'ready to send a.txt with autobin protocol'), 'a.txt')

    def test_path_attacks_give_the_base_name(self):
        self.assertEqual(name_from_ready_line(ready(b'../../etc/passwd')), 'passwd')
        self.assertEqual(name_from_ready_line(ready(b'..\\..\\WINDOWS\\x.exe')), 'x.exe')
        self.assertEqual(name_from_ready_line(ready(b'C:\\AUTOEXEC.BAT')), 'AUTOEXEC.BAT')
        self.assertEqual(name_from_ready_line(ready(b'C:x.bin')), 'x.bin')
        self.assertEqual(name_from_ready_line(ready(b'/abs/root.bin')), 'root.bin')
        self.assertEqual(name_from_ready_line(ready(b'..')), '')
        self.assertEqual(name_from_ready_line(ready(b'CON')), '_CON')

    def test_control_characters_and_length(self):
        self.assertEqual(name_from_ready_line(ready(b'a\x07b\x1bc.bin')), 'abc.bin')
        got = name_from_ready_line(ready(b'x' * 250 + b'.bin'))
        self.assertTrue(got.endswith('.bin'))
        self.assertLessEqual(len(got.encode('utf-8')), 255)
        self.assertEqual(name_from_ready_line(ready(b'x' * 300)), '')        # longer than any name: not taken

    def test_other_lines(self):
        for line in (b'', b'Ready to send', b'#BIN#100', b'Ready to send a b with AUTOBIN protocol.',
                     b'xReady to send a.bin with AUTOBIN protocol.', b'Ready to send a.bin with YAPP protocol.',
                     b'Ready to send a.bin with AUTOBIN protocol. more'):
            self.assertEqual(name_from_ready_line(line), '', line)


class TestLookup(unittest.TestCase):
    def test_line_right_before_the_header(self):
        ft = ft_rx_header_lookup(ready(b'FTJ100K.BIN') + b'\r#BIN#100\r', b'')
        self.assertEqual((ft.param_protocol, ft.param_filename), ('Bin', 'FTJ100K.BIN'))

    def test_line_in_the_previous_frame(self):
        ft = ft_rx_header_lookup(b'#BIN#100\r', ready(b'A.BIN') + b'\r')
        self.assertEqual(ft.param_filename, 'A.BIN')

    def test_after_the_prompt_of_the_previous_frame(self):
        # live r42: FBB's prompt 'C:\>' ends the previous frame without a CR, the line continues in this frame
        ft = ft_rx_header_lookup(ready(b'FTJ100K.BIN') + b'\r#BIN#100000\r', b'bytes free.\r\r(1) [115/0kb] C:\\>')
        self.assertEqual(ft.param_filename, 'FTJ100K.BIN')
        self.assertEqual(name_from_ready_line(b'C:\\>' + ready(b'..\\x.bin')), 'x.bin')

    def test_only_the_line_right_before_counts(self):
        ft = ft_rx_header_lookup(ready(b'OLD.BIN') + b'\rother text\r#BIN#100\r', b'')
        self.assertEqual(ft.param_filename, '')

    def test_header_with_its_own_name_wins(self):
        ft = ft_rx_header_lookup(ready(b'OTHER.BIN') + b'\r#BIN#100#|1#OWN.BIN\r', b'')
        self.assertEqual(ft.param_filename, 'OWN.BIN')


class TestReceive(_Base):
    def receive(self, name: bytes):
        with ft_env(self.dl):
            lb = FtLoopback()
            first = ready(name) + b'\r#BIN#%d\r' % len(DATA)
            ans = self.send_frames(lb, [first] + self.frames(DATA))
        self.assertIn(b'#OK#', ans)

    def test_saved_under_the_fbb_name_never_replaced(self):
        self.receive(b'FTJ100K.BIN')
        self.receive(b'FTJ100K.BIN')
        self.assertEqual(sorted(os.listdir(self.dl)), ['FTJ100K.BIN', 'FTJ100K_1.BIN'])
        with open(os.path.join(self.dl, 'FTJ100K_1.BIN'), 'rb') as fh:
            self.assertEqual(fh.read(), DATA)

    def test_path_attack_stays_in_the_download_folder(self):
        self.receive(b'../../evil.bin')
        self.receive(b'C:\\temp\\drive.bin')
        self.assertEqual(sorted(os.listdir(self.dl)), ['drive.bin', 'evil.bin'])
        self.assertEqual(sorted(os.listdir(self.base)), ['dl', 'src.bin'])     # nothing next to the folder

    def test_without_ready_line_the_fallback_name(self):
        with ft_env(self.dl):
            lb = FtLoopback()
            self.send_frames(lb, [b'#BIN#%d\r' % len(DATA)] + self.frames(DATA))
        names = os.listdir(self.dl)
        self.assertEqual(len(names), 1)
        self.assertTrue(names[0].startswith('ft_') and names[0].endswith('.dat'), names)


if __name__ == '__main__':
    unittest.main()
