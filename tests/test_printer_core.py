import cli  # noqa: F401  (import order: avoids circular imports)
"""
R40 printer stage 1 (DEV-TNC): core/printer - text formatting byte-exact, control codes, the security rule
(received control characters never reach the printer), the targets (file, FIFO/pty as device, mocked port
status, fake lpr, serial with a fake module) and print_job / test_page.
"""
import os
import stat
import sys
import tempfile
import threading
import unittest
from unittest import mock

import core.printer as P
from cfg.printer_cfg import getNew_printer_cfg
from core.printer import escp, sinks, text as T

NOW = 1798000000.0          # fixed time for the header


def cfg(**kw):
    out = getNew_printer_cfg()
    out.update(kw)
    return out


class TextTest(unittest.TestCase):
    def test_plain_text_bytes(self):
        data = T.format_text('Hallo\nWelt\n', cfg(form_feed='never'))
        self.assertEqual(data, b'Hallo\r\nWelt\r\n')

    def test_form_feed_end_and_page(self):
        c = cfg(page_lines=66, form_feed='end')
        self.assertEqual(T.format_text('a', c), b'a\r\n\x0c')
        lines = '\n'.join(str(i) for i in range(70))
        data = T.format_text(lines, cfg(page_lines=66, form_feed='page'))
        self.assertEqual(data.count(b'\x0c'), 2)
        first = data.split(b'\x0c')[0]
        self.assertEqual(first.count(b'\r\n'), 66)
        data = T.format_text(lines, cfg(page_lines=66, form_feed='end'))
        self.assertEqual(data.count(b'\x0c'), 1)

    def test_wrap(self):
        self.assertEqual(T.wrap_line('aaa bbb ccc', 7), ['aaa bbb', 'ccc'])
        self.assertEqual(T.wrap_line('x' * 10, 4), ['xxxx', 'xxxx', 'xx'])
        self.assertEqual(T.wrap_line('', 80), [''])
        for columns in (80, 136):
            data = T.format_text('w ' * 200, cfg(columns=columns, form_feed='never'))
            self.assertTrue(all(len(line) <= columns for line in data.split(b'\r\n')))

    def test_received_control_chars_never_reach_the_printer(self):
        bad = 'A\x1b@B\x07C\x0cD\x0fE\x12F\x1bR\x00G\x9bH\x7fI\x00J\rK'
        data = T.format_text(bad, cfg(form_feed='never'))
        self.assertEqual(data, b'A@BCDEFRGHIJ\r\nK\r\n')
        for byte in (b'\x1b', b'\x07', b'\x0c', b'\x0f', b'\x12', b'\x00', b'\x7f', b'\x9b'):
            self.assertNotIn(byte, data)
        data = T.format_text(bad, cfg(form_feed='never', title='x', header=True), title='\x1bE')
        self.assertNotIn(b'\x1b', data)

    def test_codecs(self):
        self.assertEqual(T.format_text('äÖß', cfg(codec='cp437', form_feed='never')), b'\x84\x99\xe1\r\n')
        self.assertEqual(T.format_text('äÖß', cfg(codec='cp850', form_feed='never')), b'\x84\x99\xe1\r\n')
        self.assertEqual(T.format_text('äÖß€é', cfg(codec='ascii', form_feed='never')), b'aeOessEURe\r\n')
        self.assertEqual(T.format_text('€', cfg(codec='cp437', form_feed='never')), b'?\r\n')

    def test_germany_charset_with_escp(self):
        data = T.format_text('Grüße ÄÖÜ §', cfg(control='escp', codec='germany', form_feed='never'))
        self.assertEqual(data, b'\x1b@\x1bR\x02Gr}~e [\\] @\r\n')
        data = T.format_text('Grüße', cfg(control='none', codec='germany', form_feed='never'))
        self.assertEqual(data, b'Gr}~e\r\n')                     # DIP switches: same bytes, no code

    def test_line_end(self):
        self.assertEqual(T.format_text('a\nb', cfg(eol='lf', form_feed='end')), b'a\nb\n\x0c')
        self.assertEqual(T.format_text('a\nb', cfg(eol='cr', form_feed='never')), b'a\rb\r')

    def test_margins(self):
        c = cfg(columns=20, margin_left=4, margin_top=2, form_feed='never')
        data = T.format_text('x ' * 12 + '\n\ny', c)
        self.assertEqual(data.split(b'\r\n'), [b'', b'', b'    x x x x x x x x', b'    x x x x', b'', b'    y', b''])
        self.assertTrue(all(len(line) <= 20 for line in data.split(b'\r\n')))

    def test_pages_without_page_feed_are_filled(self):
        text = '\n'.join(str(i) for i in range(15))
        for form_feed in ('end', 'never'):
            c = cfg(page_lines=10, margin_top=1, margin_bottom=2, form_feed=form_feed)
            lines = T.format_text(text, c).split(b'\r\n')
            self.assertEqual(lines[0], b'')
            self.assertEqual(lines[1:8], [str(i).encode() for i in range(7)])
            self.assertEqual(lines[8:10], [b'', b''])                 # bottom margin of page 1
            self.assertEqual(lines[10:12], [b'', b'7'])               # page 2: top margin, then text
        lines = T.format_text(text, cfg(page_lines=10, margin_bottom=2, form_feed='page')).split(b'\x0c')
        self.assertEqual(lines[0].count(b'\r\n'), 8)                 # form feed instead of filling

    def test_custom_sequences(self):
        c = cfg(control='custom', custom_init='<ESC>@<ESC>x<1>', custom_exit='1B 40', form_feed='never',
                condensed=True)
        self.assertEqual(T.format_text('a', c), b'\x1b@\x1bx\x01a\r\n\x1b@')
        self.assertEqual(T.wrap_control(b'x', cfg(control='custom')), b'x')
        self.assertEqual(T.wrap_control(b'x', cfg(control='custom', custom_init='<BAD>')), b'x')

    def test_header(self):
        c = cfg(header=True, form_feed='never', columns=80, page_lines=66)
        data = T.format_text('x', c, title='QSO MD1ABC', now=NOW)
        lines = data.split(b'\r\n')
        self.assertEqual(len(lines[0]), 80)
        self.assertTrue(lines[0].startswith(b'QSO MD1ABC'))
        self.assertTrue(lines[0].endswith(b'1/1'))
        self.assertEqual(lines[1:3], [b'', b'x'])
        many = T.format_text('\n'.join('l' for _ in range(130)), cfg(header=True, page_lines=66), title='T')
        self.assertIn(b'1/3', many)        # 64 body lines per page with header and gap
        self.assertIn(b'3/3', many)

    def test_test_page(self):
        for columns in (80, 136):
            text = T.test_page_text(cfg(columns=columns))
            self.assertIn('Umlauts', text)
            self.assertEqual(len(T.ruler(columns)[1]), columns)


class EscpTest(unittest.TestCase):
    def test_none_adds_nothing(self):
        self.assertEqual(T.wrap_control(b'x', cfg(control='none', condensed=True)), b'x')

    def test_escp_envelope(self):
        c = cfg(control='escp', codec='cp437', condensed=True)
        self.assertEqual(T.wrap_control(b'x', c), b'\x1b@\x1bR\x00\x1bt\x01\x0fx\x12')
        c = cfg(control='escp', codec='ascii')
        self.assertEqual(T.wrap_control(b'x', c), b'\x1b@x')

    def test_ibm(self):
        c = cfg(control='ibm', codec='germany', condensed=True)
        self.assertEqual(T.wrap_control(b'x', c), b'\x0fx\x12')

    def test_same_keys(self):
        self.assertEqual(set(escp.ESCP), set(escp.IBM))


class SinkTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_file_appends(self):
        path = os.path.join(self.dir, 'out.prn')
        sinks.write_file(path, b'a')
        sinks.write_file(path, b'b')
        with open(path, 'rb') as handle:
            self.assertEqual(handle.read(), b'ab')
        with self.assertRaises(sinks.PrintError) as ctx:
            sinks.write_file(self.dir, b'x')
        self.assertEqual(ctx.exception.key, 'error')
        with self.assertRaises(sinks.PrintError) as ctx:
            sinks.write_file(os.path.join(self.dir, 'no', 'such', 'f'), b'x')
        self.assertEqual(ctx.exception.key, 'missing')

    def test_status_bits(self):
        ok = sinks.LP_PSELECD | sinks.LP_PERRORP
        self.assertIsNone(sinks.status_error(None))
        self.assertIsNone(sinks.status_error(ok))
        self.assertEqual(sinks.status_error(ok | sinks.LP_POUTPA).key, 'paper')
        self.assertEqual(sinks.status_error(sinks.LP_PERRORP).key, 'offline')
        self.assertEqual(sinks.status_error(sinks.LP_PSELECD).key, 'offline')

    @unittest.skipUnless(sys.platform.startswith('linux'), 'Linux device driver')
    def test_device_pty(self):
        master, slave = os.openpty()
        try:
            name = os.ttyname(slave)
            sinks.write_device(name, b'hello')
            self.assertEqual(os.read(master, 100), b'hello')
        finally:
            os.close(master)
            os.close(slave)

    @unittest.skipUnless(sys.platform.startswith('linux'), 'Linux device driver')
    def test_device_fifo_reader_and_status(self):
        path = os.path.join(self.dir, 'lp0')
        os.mkfifo(path)
        reader = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        try:
            sinks.write_device(path, b'abc')
            self.assertEqual(os.read(reader, 10), b'abc')
            with mock.patch.object(sinks, 'lp_status', return_value=sinks.LP_POUTPA | sinks.LP_PSELECD):
                with self.assertRaises(sinks.PrintError) as ctx:
                    sinks.write_device(path, b'abc')
            self.assertEqual(ctx.exception.key, 'paper')
        finally:
            os.close(reader)

    @unittest.skipUnless(sys.platform.startswith('linux'), 'Linux device driver')
    def test_device_full_times_out(self):
        path = os.path.join(self.dir, 'lp0')
        os.mkfifo(path)
        reader = os.open(path, os.O_RDONLY | os.O_NONBLOCK)      # nobody reads: the pipe fills up
        ticks = iter(range(1000))
        try:
            with self.assertRaises(sinks.PrintError) as ctx:
                sinks.write_device(path, b'x' * (1 << 20), timeout=3, clock=lambda: next(ticks),
                                   sleep=lambda _s: None)
            self.assertEqual(ctx.exception.key, 'timeout')
        finally:
            os.close(reader)

    def test_device_missing_and_no_reader(self):
        with self.assertRaises(sinks.PrintError) as ctx:
            sinks.write_device(os.path.join(self.dir, 'nope'), b'x')
        self.assertEqual(ctx.exception.key, 'missing')
        if sys.platform.startswith('linux'):
            path = os.path.join(self.dir, 'fifo')
            os.mkfifo(path)
            with self.assertRaises(sinks.PrintError) as ctx:
                sinks.write_device(path, b'x')            # ENXIO: printer not there
            self.assertEqual(ctx.exception.key, 'offline')

    def test_windows_device_never_created(self):
        """ CORE-321 (Win VM): the Windows branch opened the device with 'wb' and made a plain file for a name that
            is not there - the job counted as printed. Played on every computer (os.name 'nt'): missing, no file """
        path = os.path.join(self.dir, 'printer.dev')        # no reserved Windows name (LPT9 is a device there)
        with mock.patch.object(sinks.os, 'name', 'nt'):
            with self.assertRaises(sinks.PrintError) as ctx:
                sinks.write_device(path, b'x')
        self.assertEqual(ctx.exception.key, 'missing')
        self.assertFalse(os.path.exists(path), 'no file made for the device name')
        open(path, 'wb').close()                            # counter-check: an existing device takes the job
        with mock.patch.object(sinks.os, 'name', 'nt'):
            sinks.write_device(path, b'job')
        with open(path, 'rb') as handle:
            self.assertEqual(handle.read(), b'job')

    def test_device_denied(self):
        if hasattr(os, 'geteuid') and os.geteuid() == 0:
            self.skipTest('root may write anything')
        path = os.path.join(self.dir, 'ro')
        open(path, 'w').close()
        os.chmod(path, stat.S_IRUSR)
        with self.assertRaises(sinks.PrintError) as ctx:
            sinks.write_device(path, b'x')
        self.assertEqual(ctx.exception.key, 'denied')

    def test_lpr_command(self):
        def which(name):
            return {'lpr': '/usr/bin/lpr', 'lp': '/usr/bin/lp'}.get(name)
        self.assertEqual(sinks.lpr_command('', which), ['/usr/bin/lpr', '-o', 'raw'])
        self.assertEqual(sinks.lpr_command('EPSON', which), ['/usr/bin/lpr', '-o', 'raw', '-P', 'EPSON'])
        self.assertEqual(sinks.lpr_command('EPSON', lambda n: '/usr/bin/lp' if n == 'lp' else None),
                         ['/usr/bin/lp', '-s', '-o', 'raw', '-d', 'EPSON'])
        self.assertIsNone(sinks.lpr_command('x', lambda n: None))
        with self.assertRaises(sinks.PrintError) as ctx:
            sinks.write_lpr('x', b'', which=lambda n: None)
        self.assertEqual(ctx.exception.key, 'lpr_missing')

    @unittest.skipIf(os.name == 'nt', 'shell script as fake lpr')
    def test_fake_lpr_in_path(self):
        out = os.path.join(self.dir, 'job')
        fake = os.path.join(self.dir, 'lpr')
        with open(fake, 'w') as handle:
            handle.write(f'#!/bin/sh\necho "$@" > "{out}.args"\ncat > "{out}"\n')
        os.chmod(fake, 0o755)
        which = lambda name: fake if name == 'lpr' else None       # noqa: E731
        sinks.write_lpr('Q1', b'\x1b@data', which=which)
        with open(out, 'rb') as handle:
            self.assertEqual(handle.read(), b'\x1b@data')
        with open(out + '.args') as handle:
            self.assertEqual(handle.read().split(), ['-o', 'raw', '-P', 'Q1'])
        with open(fake, 'w') as handle:
            handle.write('#!/bin/sh\necho "no such queue" >&2\nexit 1\n')
        with self.assertRaises(sinks.PrintError) as ctx:
            sinks.write_lpr('Q1', b'x', which=which)
        self.assertEqual(ctx.exception.key, 'lpr_failed')
        self.assertIn('no such queue', ctx.exception.detail)

    def test_serial_with_fake_module(self):
        class SerialException(Exception):
            pass

        class SerialTimeoutException(SerialException):
            pass

        written, opened = [], {}

        class Port:
            def __init__(self, **kw):
                opened.update(kw)

            def write(self, data):
                if fake.block_after is not None and len(b''.join(written)) >= fake.block_after:
                    raise SerialTimeoutException('write timeout')
                written.append(bytes(data))

            def flush(self):
                pass

            def close(self):
                opened['closed'] = True

        fake = mock.Mock(Serial=Port, SerialException=SerialException,
                         SerialTimeoutException=SerialTimeoutException, block_after=None)
        c = cfg(serial_port='/dev/ttyUSB0', serial_baud=4800, serial_bits=7, serial_parity='E', serial_flow='xonxoff')
        sinks.write_serial(c, b'y' * 600, serial_module=fake)
        self.assertEqual(b''.join(written), b'y' * 600)
        self.assertEqual([len(w) for w in written], [256, 256, 88])
        self.assertEqual((opened['baudrate'], opened['bytesize'], opened['parity'], opened['xonxoff'],
                          opened['rtscts'], opened['closed']), (4800, 7, 'E', True, False, True))
        written.clear()
        fake.block_after = 256
        with self.assertRaises(sinks.PrintError) as ctx:
            sinks.write_serial(c, b'y' * 600, serial_module=fake)
        self.assertEqual(ctx.exception.key, 'timeout')

        def missing(**_kw):
            raise SerialException('could not open port')
        fake.Serial = missing
        with self.assertRaises(sinks.PrintError) as ctx:
            sinks.write_serial(c, b'x', serial_module=fake)
        self.assertEqual(ctx.exception.key, 'missing')


class PrintJobTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, 'out.prn')

    def tearDown(self):
        self.tmp.cleanup()

    def read(self):
        with open(self.path, 'rb') as handle:
            return handle.read()

    def test_configured(self):
        self.assertFalse(P.printer_configured(cfg(file=self.path)))
        self.assertFalse(P.printer_configured(cfg(on=True)))
        self.assertTrue(P.printer_configured(cfg(on=True, file=self.path)))

    def test_job_bytes_unchanged_in_envelope(self):
        data = b'QSO\r\n\x84\r\n'
        self.assertEqual(P.print_job(data, cfg(on=True, file=self.path)), (True, ''))
        self.assertEqual(self.read(), data)
        c = cfg(on=True, file=self.path, control='escp', codec='germany')
        self.assertEqual(P.print_job(data, c), (True, ''))
        self.assertEqual(self.read(), data + b'\x1b@\x1bR\x02' + data)

    def test_job_control_bytes_removed(self):
        """ export bytes hold received text: no ESC/BEL/SI from it reaches the printer, layout and cp437 stay """
        data = b'A\x1b@B\x07\x0fC\x00\x7f\tD\r\n\x84\x9b\x0c'
        self.assertEqual(P.print_job(data, cfg(on=True, file=self.path)), (True, ''))
        self.assertEqual(self.read(), b'A@BC\tD\r\n\x84\x9b\x0c')
        c = cfg(on=True, file=self.path, control='custom', custom_init='<ESC>@')
        P.print_job(b'\x1bE', c)
        self.assertTrue(self.read().endswith(b'\x1b@E'))         # only the own sequence is ESC

    def test_off_and_no_target(self):
        self.assertEqual(P.print_job(b'x', cfg(file=self.path)), (False, 'prn_err_off'))
        self.assertEqual(P.print_job(b'x', cfg(on=True)), (False, 'prn_err_no_target'))
        self.assertFalse(os.path.exists(self.path))

    def test_error_key(self):
        bad = cfg(on=True, target='device', device=os.path.join(self.tmp.name, 'nope'))
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertEqual(P.print_job(b'x', bad), (False, 'prn_err_missing'))
        with mock.patch.object(sinks, 'write', side_effect=RuntimeError('boom')), self.assertLogs('PoPT', 'ERROR'):
            self.assertEqual(P.print_job(b'x', cfg(on=True, file=self.path)), (False, 'prn_err_error'))

    def test_test_page_also_while_off(self):
        self.assertEqual(P.test_page(cfg(file=self.path, columns=136)), (True, ''))
        data = self.read()
        self.assertIn(b'PoPT printer test page', data)
        self.assertTrue(data.endswith(b'\x0c'))

    def test_print_text(self):
        self.assertEqual(P.print_text('a\x1bb', cfg(on=True, file=self.path, form_feed='never')), (True, ''))
        self.assertEqual(self.read(), b'ab\r\n')

    def test_jobs_do_not_interleave(self):
        c = cfg(on=True, file=self.path)
        jobs = [bytes([65 + i]) * 5000 for i in range(4)]
        threads = [threading.Thread(target=P.print_job, args=(job, c)) for job in jobs]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(10)
        data = self.read()
        self.assertEqual(sorted(data[i:i + 5000] for i in range(0, len(data), 5000)), jobs)

    def test_default_cfg_from_popt_cfg(self):
        with mock.patch('cfg.popt_config.POPT_CFG') as popt:
            popt.get_printer_cfg.return_value = cfg()
            self.assertFalse(P.printer_configured())


if __name__ == '__main__':
    unittest.main()
