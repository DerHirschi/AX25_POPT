"""PRIO 28 (KOORDINATION 26.12., R70), load finding of measure_side_qso_r70: limit_ch_vars_output runs for every
line of a QSO channel in the background. At the limit (PARAM_MAX_QSO_LEN lines) it wrapped the whole text by
string concatenation and searched the cut character by character - ~35 ms per line on ws, 105 of 190 s of a run
with three channels. Now: the same text, new_tags and output_win_tags as before (compared with the old code below),
but only long lines are wrapped and the cut is a slice. Tk-free; calls MD<n>xxx only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import random
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.constant import PARAM_MAX_MON_WIDTH
from fnc import gui_fnc
from fnc.str_fnc import find_eol_in_str, zeilenumbruch_lines


def old_limit(ch_vars, max_lines=5000):
    """ limit_ch_vars_output up to R69 (fnc/gui_fnc.py), the reference """
    text = ch_vars.output_win
    if not text:
        return
    eol = find_eol_in_str(text, default='\n')
    text = zeilenumbruch_lines(text, PARAM_MAX_MON_WIDTH, eol)
    newlines = text.count(eol)
    tk_lines = newlines if text.endswith(eol) else newlines + 1
    if tk_lines <= max_lines:
        return
    remove_count = tk_lines - max_lines
    count = 0
    trim_pos = 0
    for i, c in enumerate(text):
        if c == eol:
            count += 1
            if count == remove_count:
                trim_pos = i + 1
                break
    if trim_pos == 0:
        return
    removed_chars = trim_pos
    old_len = len(text)
    ch_vars.output_win = text[trim_pos:]
    old_text_len = old_len - sum(n for _, n in ch_vars.new_tags)
    if removed_chars > old_text_len:
        removed_from_new = removed_chars - old_text_len
        cum_len = 0
        keep = []
        for tag_name, tag_len in ch_vars.new_tags:
            if cum_len + tag_len <= removed_from_new:
                cum_len += tag_len
                continue
            elif cum_len < removed_from_new:
                keep.append((tag_name, cum_len + tag_len - removed_from_new))
            else:
                keep.append((tag_name, tag_len))
            cum_len += tag_len
        ch_vars.new_tags = keep
    if ch_vars.output_win_tags:
        result = {}
        for tag_name, ranges in ch_vars.output_win_tags.items():
            new_ranges = []
            for i in range(0, len(ranges), 2):
                start, end = str(ranges[i]), str(ranges[i + 1])
                start_line, end_line = int(start.split('.')[0]), int(end.split('.')[0])
                if start_line > remove_count:
                    new_ranges.extend([f"{start_line - remove_count}.{start.split('.')[1]}",
                                       f"{end_line - remove_count}.{end.split('.')[1]}"])
                elif end_line > remove_count:
                    new_ranges.extend(['1.0', f"{end_line - remove_count}.{end.split('.')[1]}"])
            if new_ranges:
                result[tag_name] = new_ranges
        ch_vars.output_win_tags = result


def text_of(rnd, lines: int, eol='\n') -> str:
    out = []
    for n in range(lines):
        width = rnd.choice((0, 5, 40, PARAM_MAX_MON_WIDTH, PARAM_MAX_MON_WIDTH + 1, 150, 260))
        words = []
        while sum(len(w) + 1 for w in words) < width:
            words.append(rnd.choice(('MD1QSO', 'x' * rnd.randint(1, 30), 'de', 'k', 'y' * 120)))
        out.append(' '.join(words)[:width] if rnd.random() < 0.3 else ' '.join(words))
    text = eol.join(out)
    return text + eol if rnd.random() < 0.5 else text


def ch_vars_of(rnd, text: str):
    tags = []
    left = len(text)
    while left > 0 and len(tags) < 6:
        n = rnd.randint(1, max(1, left))
        tags.insert(0, (rnd.choice(('RX-MD1QSO', 'TX-MD1QSO', 'SYS-MSG')), n))
        left -= n
    win_tags = {'RX-MD2OLD': ['1.0', '3.5', '7.2', '12.0'], 'SYS-MSG': ['20.0', '21.4']} if rnd.random() < 0.5 else {}
    return SimpleNamespace(output_win=text, new_tags=tags, output_win_tags=win_tags)


def state(cv):
    return cv.output_win, list(cv.new_tags), dict(cv.output_win_tags)


class TestSameAsBefore(unittest.TestCase):
    def test_random_texts(self):
        rnd = random.Random(70)
        for case in range(400):
            text = text_of(rnd, rnd.randint(0, 60), eol=rnd.choice(('\n', '\n', '\r', '\r\n')))
            max_lines = rnd.randint(1, 40)
            seed = rnd.random()
            old, new = ch_vars_of(random.Random(seed), text), ch_vars_of(random.Random(seed), text)
            old_limit(old, max_lines)
            gui_fnc.limit_ch_vars_output(new, max_lines)
            self.assertEqual(state(new), state(old), f'case {case}, {max_lines} lines: {text[:80]!r}')

    def test_edge_cases(self):
        for text, max_lines in (('', 3), ('\n', 1), ('\n\n\n', 1), ('a\nb', 1), ('a\nb\n', 1), ('z' * 500, 2),
                                ('a\r\nb\r\nc', 1), ('a\rb\rc\r', 2)):
            old, new = ch_vars_of(random.Random(1), text), ch_vars_of(random.Random(1), text)
            old_limit(old, max_lines)
            gui_fnc.limit_ch_vars_output(new, max_lines)
            self.assertEqual(state(new), state(old), repr(text))


class TestAtTheLimit(unittest.TestCase):
    LIMIT = 8000

    def full(self):
        line = 'MD1QSO line ' + 'x' * 60
        return SimpleNamespace(output_win='\n'.join([line] * self.LIMIT) + '\n', new_tags=[('RX-MD1QSO', 73)],
                               output_win_tags={})

    def test_only_long_lines_wrapped(self):
        """ a full channel and one more line: nothing is wrapped but the new long line """
        cv = self.full()
        cv.output_win += 'MD2NEW ' + 'y ' * 80 + '\n'
        with mock.patch.object(gui_fnc, 'zeilenumbruch', wraps=gui_fnc.zeilenumbruch) as wrap:
            gui_fnc.limit_ch_vars_output(cv, self.LIMIT)
        self.assertEqual(wrap.call_count, 1)
        self.assertEqual(cv.output_win.count('\n'), self.LIMIT)
        tail = cv.output_win.split('\n')[-4:-1]
        self.assertTrue(all(len(line) <= PARAM_MAX_MON_WIDTH for line in tail), tail)
        self.assertTrue(tail[-1].strip().endswith('y'), tail)

    def test_faster_than_before(self):
        """ measured, not a time limit of the host: the new way is several times faster than the old one """
        def run(fnc):
            cv = self.full()
            t = time.perf_counter()
            for n in range(20):
                cv.output_win += f'MD3NEW {n}\n'
                fnc(cv, self.LIMIT)
            return time.perf_counter() - t
        old, new = run(old_limit), run(gui_fnc.limit_ch_vars_output)
        print(f'MEASURE limit_ch_vars_output 8000 lines x20: old {old * 1000:.1f} ms, new {new * 1000:.1f} ms')
        self.assertLess(new * 2, old)                   # ~3-4x on ws, 3x under a full group run


if __name__ == '__main__':
    unittest.main()
