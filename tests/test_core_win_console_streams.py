"""Bug hunt 'Windows paths': a console tool whose stdout is redirected on Windows writes in the ANSI code page
(errors='strict'); a path with characters outside it ended the tool with UnicodeEncodeError.
PoPT.safe_console_streams switches such streams to backslashreplace."""
import io
import unittest

import PoPT


class TestSafeConsoleStreams(unittest.TestCase):
    def _stream(self, errors='strict'):
        return io.TextIOWrapper(io.BytesIO(), encoding='cp1252', errors=errors)

    def test_strict_code_page_stream_no_longer_raises(self):
        out = self._stream()
        with self.assertRaises(UnicodeEncodeError):
            print('C:\\Users\\Łukasz\\PoPT\\data', file=out)
        PoPT.safe_console_streams([out])
        print('C:\\Users\\Łukasz\\PoPT\\data Jörg', file=out)
        out.flush()
        text = out.buffer.getvalue().decode('cp1252')
        self.assertIn('\\u0141ukasz', text)
        self.assertIn('Jörg', text)                    # what the code page holds stays as it is

    def test_other_error_modes_and_missing_streams_are_left_alone(self):
        out = self._stream('replace')
        PoPT.safe_console_streams([None, out, object()])
        self.assertEqual(out.errors, 'replace')

    def test_main_guarded_sets_it_up_first(self):
        import inspect
        src = inspect.getsource(PoPT.main_guarded)
        self.assertLess(src.index('safe_console_streams()'), src.index('main(argv)'))


if __name__ == '__main__':
    unittest.main()
