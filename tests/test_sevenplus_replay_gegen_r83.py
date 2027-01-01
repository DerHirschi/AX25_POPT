"""
Counter-check of the 7PLUS replay test without the real collection (KOORDINATION>TESTWACHE-242): a small corpus made
with sevenplus.encode runs through the same checks as tests/test_sevenplus_replay_r83.py (ZIP, JPG- and RAR-like
data, several parts and one part, a long name, and an incomplete file), every mail with a BBS head and text around.
Runs in every full run. Switching off the line checks of the decoder turns it red (shown once in a scratch copy).
Calls MD<n>xxx.
"""
import io
import random
import unittest
import zipfile

from fnc import sevenplus
from tests.sevenplus_replay_checks import BBS_HEAD, BBS_TAIL, Corpus, ReplayChecks, lines_of


def _zip():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
        rnd = random.Random(1)
        zf.writestr('readme.txt', ('7plus test line %d\r\n' * 40) % tuple(range(40)))
        zf.writestr('data.bin', bytes(rnd.getrandbits(8) for _ in range(2500)))
    return buf.getvalue()


def _rnd(n, seed):
    rnd = random.Random(seed)
    return bytes(rnd.getrandbits(8) for _ in range(n))


FILES = [
    # (name, data, lines per part, parts to keep or None)
    ('TEST.ZIP', _zip(), 10, None),                                             # several parts
    ('BILD.JPG', b'\xff\xd8\xff\xe0' + _rnd(1800, 2) + b'\xff\xd9', 138, None),  # one part
    ('ARCHIV.RAR', b'Rar!\x1a\x07\x00' + _rnd(2300, 3), 8, None),               # several parts
    ('langer_dateiname_bild.jpg', b'\xff\xd8\xff\xdb' + _rnd(900, 4) + b'\xff\xd9', 5, None),   # long name
    ('INFO.INF', b'some text\r\n' * 30, 138, None),
    ('HALB.ZIP', _rnd(3000, 5), 6, (1, 3)),                                      # incomplete: parts 1 and 3
]


def build_mails(mixed_ends=True):
    mails = []
    for n, (name, data, lines, keep) in enumerate(FILES):
        for p, part in enumerate(sevenplus.encode(data, name, part_lines=lines, timestamp=0x5A2B3C4D), 1):
            if keep is not None and p not in keep:
                continue
            mail = BBS_HEAD + part + BBS_TAIL
            if mixed_ends and (n + p) % 2:
                mail = b'\n'.join(lines_of(mail))
            mails.append(mail)
    return mails


class TestSevenPlusCounterCheck(ReplayChecks, unittest.TestCase):
    def test_corpus(self):
        mails = build_mails()
        corpus = Corpus(mails)
        complete, incomplete = self.run_all(corpus, want_files=len(FILES), want_incomplete=1)
        self.assertEqual(complete, len(FILES) - 1)

    def test_incomplete_missing_exactly(self):
        res = [r for r in self.decode(build_mails()) if r.name83 == 'HALB.ZIP']
        self.assertEqual(len(res), 1)
        total = res[0].parts_total
        self.assertGreater(total, 3)
        self.assertEqual(res[0].missing, [p for p in range(1, total + 1) if p not in (1, 3)])
        self.assertIsNone(res[0].data)


if __name__ == '__main__':
    unittest.main()
