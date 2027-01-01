"""
Checks of the 7PLUS replay test (KOORDINATION>TESTWACHE-241/242, doc/protokolle/7plus.md), shared by
tests/test_sevenplus_replay_r83.py (a real collection, path in POPT_FUNK_7PLUS_KORPUS, never in the repo) and
tests/test_sevenplus_replay_gegen_r83.py (a small corpus made with sevenplus.encode, runs in every full run).
Not a test module itself (no test_ prefix).

Privacy: the real collection is confidential. Nothing here prints a file name, a call or content: subtests are
named 'datei_07' with the file extension only, messages carry counters, part and line numbers. Data are compared
with assertTrue(a == b, text), never assertEqual (that would print the bytes).

Per file: decode_mails over all mails; a complete file is complete and verified, without errors and warnings,
len(data) == size; ZIP testzip() clean, RAR head 'Rar!', JPG SOI/EOI; round trip encode -> decode_mails gives the
same bytes. An incomplete file: missing names exactly the parts no mail carries, data None, no crash.
Robustness with the same data: random order (fixed seed) with every part twice; str (latin-1) and bytes; text /
BBS head before and after; LF, CRLF and CR line ends; one character changed in a code line: repaired (repaired >= 1)
or reported as a missing line, never wrong data; one part removed: missing names exactly that part.
"""
import io
import random
import re
import zipfile

from fnc import sevenplus
from tests.log_assert import assert_no_logs

SEED = 241
_LINES = re.compile(rb'\r\n|\r|\n')
BBS_HEAD = (b'R:270101/0000Z @:MD9BBS.#TEST.DEU.EU\r\nFrom: MD9BBS\r\nTo: 7PLUS@ALL\r\nSubject: 7plus replay\r\n\r\n'
            b'Some text in front of the code.\r\n')
BBS_TAIL = b'\r\n73, some text behind the code.\r\n/EX\r\n'


def lines_of(mail: bytes) -> list:
    return _LINES.split(mail)


def with_ends(mail: bytes, end: bytes) -> bytes:
    return end.join(lines_of(mail))


def _head_tokens(line: bytes):
    tok = line.split()
    if len(tok) >= 4 and tok[0] == b'go_7+.' and tok[2] == b'of' and tok[1].isdigit():
        return int(tok[1])
    return None


def remove_part(mail: bytes, number: int) -> bytes:
    """ the mail without the go_7+ ... stop_7+ block of part number (other parts and text stay) """
    out, skip = [], False
    for line in lines_of(mail):
        if sevenplus._is_head(line):
            skip = _head_tokens(line.lstrip(b' ')) == number
        if not skip:
            out.append(line)
        elif sevenplus._is_foot(line):
            skip = False
    return b'\r'.join(out)


def flip_one(mail: bytes):
    """ the mail with one character changed in its middle code line, or None if it has no code line """
    lines = lines_of(mail)
    code = [i for i, line in enumerate(lines) if len(line) == sevenplus.LINE_CHARS
            and not sevenplus._is_head(line) and not sevenplus._is_foot(line) and not line.startswith(b'/')
            and sevenplus._inner_ok(line)]
    if not code:
        return None
    i = code[len(code) // 2]
    line = bytearray(lines[i])
    pos = 21
    v = sevenplus._VALUE[line[pos]]
    line[pos] = sevenplus._CODE_BYTES[(v + 37) % 216]
    lines[i] = bytes(line)
    return b'\r'.join(lines)


def _key(res):
    return res.name83.upper(), res.size, res.parts_total, res.timestamp


class Corpus:
    """ the mails grouped by file: files[i] = {'key', 'ext', 'mails': [index], 'parts': set} """

    def __init__(self, mails):
        self.mails = [bytes(m) for m in mails]
        self.files = []
        index = {}
        for n, mail in enumerate(self.mails):
            for res in sevenplus.decode_mails([mail]):
                key = _key(res)
                if key not in index:
                    index[key] = len(self.files)
                    self.files.append(dict(key=key, ext=res.name83.rpartition('.')[2].lower()[:4] or '-',
                                           mails=[], parts=set()))
                ent = self.files[index[key]]
                if n not in ent['mails']:
                    ent['mails'].append(n)
                ent['parts'].update(res.parts_found)

    def mails_of(self, ent):
        return [self.mails[n] for n in ent['mails']]


def _find(results, key):
    hits = [r for r in results if _key(r) == key]
    if len(hits) == 1:
        return hits[0]
    same = [r for r in results if _key(r)[:3] == key[:3]]
    return same[0] if len(same) == 1 else None


def _magic_ok(ext, data) -> str:
    """ '' or the reason """
    if ext == 'zip':
        try:
            bad = zipfile.ZipFile(io.BytesIO(data)).testzip()
        except Exception as ex:                 # noqa: the reason is the test result
            return f'zip not readable ({type(ex).__name__})'
        return '' if bad is None else 'zip: a member fails its CRC'
    if ext == 'rar':
        return '' if data[:4] == b'Rar!' else 'no RAR head'
    if ext in ('jpg', 'jpeg'):
        if data[:2] != b'\xff\xd8':
            return 'no JPG SOI'
        return '' if data.rstrip(b'\x00\x1a')[-2:] == b'\xff\xd9' else 'no JPG EOI'
    return ''


class ReplayChecks:
    """ mixin for a unittest.TestCase; corpus() gives the Corpus """

    def decode(self, mails):
        try:
            with assert_no_logs(self, None, level='WARNING'):
                return sevenplus.decode_mails(mails)
        except AssertionError:
            raise
        except Exception as ex:                 # noqa: never a crash, the type only (no content)
            self.fail(f'decode_mails raised {type(ex).__name__}')

    def _same_file(self, results, ent, what):
        res = _find(results, ent['key'])
        self.assertIsNotNone(res, f'{what}: file not found again ({len(results)} results)')
        return res

    def run_all(self, corpus: Corpus, want_files=None, want_incomplete=None):
        self.assertTrue(corpus.files, 'no 7PLUS file in the mails')
        if want_files is not None:
            self.assertEqual(len(corpus.files), want_files)
        every = self.decode(corpus.mails)
        base = {}
        incomplete = 0
        for i, ent in enumerate(corpus.files):
            with self.subTest(f'datei_{i:02d}', ext=ent['ext']):
                res = self._same_file(every, ent, 'all mails')
                total = res.parts_total
                if set(range(1, total + 1)) <= ent['parts']:
                    self._complete(res, ent)
                    base[i] = res.data
                else:
                    incomplete += 1
                    self._incomplete(res, ent)
        if want_incomplete is not None:
            self.assertEqual(incomplete, want_incomplete)
        for i, ent in enumerate(corpus.files):
            if i not in base:
                continue
            with self.subTest(f'datei_{i:02d}', ext=ent['ext']):
                self._robust(corpus, ent, base[i], i)
        return len(base), incomplete

    def _complete(self, res, ent):
        self.assertTrue(res.complete and res.verified, f'complete={res.complete} verified={res.verified} '
                        f'missing={res.missing} missing_lines={ {k: len(v) for k, v in res.missing_lines.items()} }')
        self.assertEqual((len(res.errors), len(res.warnings)), (0, 0), 'errors / warnings')
        self.assertIsNotNone(res.data)
        self.assertEqual(len(res.data), res.size)
        reason = _magic_ok(ent['ext'], res.data)
        self.assertEqual(reason, '')
        # round trip: encode -> decode_mails gives the same bytes
        again = self.decode(sevenplus.encode(res.data, res.name))
        self.assertEqual(len(again), 1)
        self.assertTrue(again[0].complete and again[0].data == res.data, 'round trip: other bytes')

    def _incomplete(self, res, ent):
        want = sorted(set(range(1, res.parts_total + 1)) - ent['parts'])
        self.assertEqual(res.missing, want)
        self.assertIsNone(res.data)
        self.assertFalse(res.complete)

    def _check_same(self, mails, ent, data, what):
        res = self._same_file(self.decode(mails), ent, what)
        self.assertTrue(res.complete and res.verified, f'{what}: complete={res.complete} missing={res.missing}')
        self.assertTrue(res.data == data, f'{what}: other bytes')

    def _robust(self, corpus, ent, data, i):
        mails = corpus.mails_of(ent)
        rnd = random.Random(SEED + i)
        twice = mails + mails
        rnd.shuffle(twice)
        self._check_same(twice, ent, data, 'random order, every part twice')
        self._check_same([m.decode('latin-1') for m in mails], ent, data, 'str latin-1')
        self._check_same([BBS_HEAD + m + BBS_TAIL for m in mails], ent, data, 'text before and after')
        for name, end in (('LF', b'\n'), ('CRLF', b'\r\n'), ('CR', b'\r')):
            self._check_same([with_ends(m, end) for m in mails], ent, data, name)
        # one character changed in a code line: repaired or a missing line, never wrong data
        flipped = None
        for k, m in enumerate(mails):
            f = flip_one(m)
            if f is not None:
                flipped = mails[:k] + [f] + mails[k + 1:]
                break
        self.assertIsNotNone(flipped, 'no code line to change')
        res = self._same_file(self.decode(flipped), ent, 'one character changed')
        if res.data is not None:
            self.assertTrue(res.data == data, 'one character changed: WRONG DATA')
            self.assertTrue(res.complete and res.repaired >= 1, f'repaired={res.repaired}')
        else:
            self.assertFalse(res.complete)
            self.assertTrue(res.missing_lines, 'one character changed: neither repaired nor a missing line')
            self.assertEqual(sum(len(v) for v in res.missing_lines.values()), 1)
        # one part removed: missing names exactly that part
        total = _find(self.decode(mails), ent['key']).parts_total
        if total >= 2:
            gone = (total + 1) // 2
            cut = [remove_part(m, gone) for m in mails]
            res = self._same_file(self.decode(cut), ent, 'one part removed')
            self.assertEqual(res.missing, [gone])
            self.assertIsNone(res.data)
            self.assertFalse(res.complete)
