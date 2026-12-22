"""Pipe S8 (PRIO 60): the run time takes the schema fields of cfg/pipe_cfg.py (DEV-Config). Line mode 'text'
turns CR / LF / CR LF into the line end of the other side, also when CR LF is split over two chunks; a partial put
takes as much as a raw put would; the queue limit comes from pipe_be_queue_kib within LIMITS; numbers are clamped
to LIMITS. No PoPT start, no sockets."""
import unittest

import cli  # noqa: F401  (import order: avoids circular imports)
from cfg.pipe_cfg import BACKENDS, LIMITS
from core import pipe_manager
from core.pipe import lines
from core.pipe.backends.base import Backend
from core.pipe.loop import PipeLoop
from core.pipe.runtime import clamped, file_c_text, line_mode, queue_limit


class _Feed(Backend):
    """ gives the chunks in self.out one per read, takes every write """
    kind = 'feed'

    def __init__(self, *chunks):
        super().__init__()
        self.out = list(chunks)
        self.written = bytearray()

    def open(self):
        self._set_state('up')

    def read(self, room):
        return self.out.pop(0)[:room] if self.out else b''

    def write(self, data):
        self.written += data
        return len(data)


class TestLineEnds(unittest.TestCase):
    def test_to_ax25(self):
        conv = lines.to_ax25()
        self.assertEqual(conv.convert(b'a\nb\r\nc\rd'), b'a\rb\rc\rd')

    def test_to_backend(self):
        conv = lines.to_backend()
        self.assertEqual(conv.convert(b'a\rb\r\nc\nd'), b'a\nb\nc\nd')

    def test_cr_lf_split_over_chunks(self):
        conv = lines.to_ax25()
        self.assertEqual(conv.convert(b'line\r') + conv.convert(b'\nnext\n'), b'line\rnext\r')

    def test_blank_lines_stay(self):
        self.assertEqual(lines.to_backend().convert(b'\r\r\n\r'), b'\n\n\n')
        self.assertEqual(lines.to_ax25().convert(b'\n\n'), b'\r\r')

    def test_all_other_bytes_unchanged(self):
        data = bytes(b for b in range(256) if b not in (0x0A, 0x0D))
        self.assertEqual(lines.to_ax25().convert(data), data)
        self.assertEqual(lines.to_backend().convert(data), data)


class TestLoopLineMode(unittest.TestCase):
    def setUp(self):
        self.loop = PipeLoop(start_thread=False)
        self.addCleanup(self.loop.stop)

    def test_text_both_ways(self):
        be = _Feed(b'hello\r', b'\nworld\n')
        ch = self.loop.add(be, line_mode='text')
        self.assertEqual(self.loop.put(ch, b'from air\r'), 9)
        for _ in range(5):
            self.loop.run_once(0)
        self.assertEqual(bytes(be.written), b'from air\n')
        self.assertEqual(ch.to_ax25.get(), b'hello\rworld\r')

    def test_raw_unchanged(self):
        be = _Feed(b'a\r\nb\n')
        ch = self.loop.add(be)
        self.loop.put(ch, b'x\r\n')
        for _ in range(5):
            self.loop.run_once(0)
        self.assertEqual((bytes(be.written), ch.to_ax25.get()), (b'x\r\n', b'a\r\nb\n'))

    def test_partial_put_counts_like_raw(self):
        ch = self.loop.add(_Feed(), limit=4096, line_mode='text')
        ch.to_backend.put(b'.' * 4090)
        self.assertEqual(self.loop.put(ch, b'ab\r\ncdef'), 6)           # 6 raw bytes fit, CR LF -> one LF
        self.assertEqual(ch.to_backend.get()[-5:], b'ab\ncd')
        self.assertEqual(ch.to_backend.dropped, 2)

    def test_whole_put_refused_when_too_big(self):
        ch = self.loop.add(_Feed(), limit=4096, line_mode='text')
        ch.to_backend.put(b'.' * 4090)
        self.assertEqual(self.loop.put(ch, b'1234567\r', partial=False), 0)
        self.assertEqual((len(ch.to_backend), ch.to_backend.dropped), (4090, 8))


class TestCfgFields(unittest.TestCase):
    def test_queue_limit(self):
        self.assertEqual(queue_limit({}), 64 * 1024)
        self.assertEqual(queue_limit({'pipe_be_queue_kib': 1}), LIMITS['pipe_be_queue_kib'][0] * 1024)
        self.assertEqual(queue_limit({'pipe_be_queue_kib': 99999}), LIMITS['pipe_be_queue_kib'][1] * 1024)
        self.assertEqual(queue_limit({'pipe_be_queue_kib': 'x'}), 64 * 1024)

    def test_line_mode(self):
        self.assertEqual([line_mode(c) for c in ({}, {'pipe_parm_line_mode': 'text'},
                                                 {'pipe_parm_line_mode': 'bogus'})], ['raw', 'text', 'raw'])

    def test_clamped_numbers(self):
        self.assertEqual(clamped({'pipe_parm_PacLen': 999}, 'pipe_parm_PacLen', 0), 256)
        self.assertEqual(clamped({'pipe_parm_MaxFrame': -3}, 'pipe_parm_MaxFrame', 0), 0)
        self.assertEqual(clamped({'pipe_parm_pipe_loop_timer': 0}, 'pipe_parm_pipe_loop_timer', 10), 1)

    def test_backends_one_source(self):
        self.assertIs(pipe_manager.BACKENDS, BACKENDS)

    def test_queue_limit_reaches_the_channel(self):
        loop = PipeLoop(start_thread=False)
        self.addCleanup(loop.stop)
        cfg = {'pipe_be_queue_kib': 8, 'pipe_parm_line_mode': 'text'}
        ch = loop.add(_Feed(), limit=queue_limit(cfg), line_mode=line_mode(cfg))
        self.assertEqual((ch.to_backend.limit, ch.to_ax25.limit), (8192, 8192))
        self.assertIsNotNone(ch.conv_to_ax25)

    def test_file_c_text_in_text_mode(self):
        loop = PipeLoop(start_thread=False)
        self.addCleanup(loop.stop)
        ch = loop.add(_Feed(), line_mode='text')
        file_c_text({'pipe_parm_backend': 'file', 'pipe_parm_c_text': 'Hallo\nWelt\n'}, ch)
        self.assertEqual(ch.to_ax25.get(), b'Hallo\rWelt\r')


if __name__ == '__main__':
    unittest.main()
