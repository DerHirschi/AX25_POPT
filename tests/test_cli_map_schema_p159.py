"""
P159 step 4 (KOORDINATION>WEB-49 F4/F5): MAP SCHEMA - the system schema in the CLI, sysop only.

- The view model lives in core/schema_model.py; gui/schema/model.py is the same module (imports and patches of
  the old name reach it, the schema window is unchanged).
- cli/cli_map_schema.py renders build_view() in three columns, every line 7-bit and at most 79 characters.
- MAP SCHEMA for other users: ' # Sysop login (SYS) required', nothing collected; the brake as for MAP.
Calls MD<n>xxx, addresses RFC 5737, ports from 10093.
"""
import unittest
from types import SimpleNamespace
from unittest import mock

from cli import cli_map_render as mr
from cli import cli_map_schema as ms
from core import schema_model
from test_cli_map_p159 import check_lines, make_map


def demo_view():
    from gui.schema.demo import demo_inputs
    return schema_model.build_view(demo_inputs(1000.0), None, ms.tr_en)


class TestModelMove(unittest.TestCase):

    def test_old_name_is_the_core_module(self):
        import gui.schema
        import gui.schema.model as old
        from gui.schema.model import build_view
        self.assertIs(old, schema_model)
        self.assertIs(gui.schema.model, schema_model)
        self.assertIs(build_view, schema_model.build_view)

    def test_patch_on_the_old_name_reaches_the_model(self):
        with mock.patch('gui.schema.model.RATE_HIGH', 5.0):
            self.assertEqual(schema_model.RATE_HIGH, 5.0)
        self.assertEqual(schema_model.RATE_HIGH, 1000.0)

    def test_core_model_imports_no_gui(self):
        import ast
        import inspect
        tree = ast.parse(inspect.getsource(schema_model))
        names = [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
        names += [n.module or '' for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
        self.assertEqual([n for n in names if n.split('.')[0] in ('gui', 'tkinter', 'cli')], [])


class TestRender(unittest.TestCase):

    def test_demo_fits_and_is_7bit(self):
        lines = ms.render(demo_view(), 'MD1TES', '28.12.26 20:15')
        check_lines(self, lines)
        self.assertTrue(lines[0].startswith(' MAP SCHEMA MD1TES'))
        self.assertTrue(lines[0].endswith('28.12.26 20:15'))
        self.assertEqual(lines[1].split(), ['RADIO', 'HOST', 'IP'])
        self.assertEqual(lines[-1], ms.LEGEND)

    def test_three_columns(self):
        text = '\n'.join(ms.render(demo_view(), 'MD1TES', ''))
        self.assertIn(' P0 KISSSER    ok  --+ HOST       ok    running', text)
        self.assertIn('+-- P3 AXIP        ok', text)
        self.assertIn('ROUTER     warn  Links 3/4', text)
        self.assertIn('SECURITY   warn', text)
        self.assertIn('Connections: 7   Warnings: 2', text)
        self.assertNotIn('sy_', text)                       # every key translated

    def test_no_data(self):
        view = schema_model.build_view({'ts': 1.0}, None, ms.tr_en)
        lines = ms.render(view, 'MD1TES', '')
        check_lines(self, lines)
        self.assertIn('n/a', '\n'.join(lines))

    def test_symbols_written_out(self):
        self.assertEqual(ms.ascii_text('BBS ● 2 · TLS → P1 …'), 'BBS * 2 , TLS > P1 ..')
        self.assertEqual(ms.ascii_text('Grüße 中'), 'Gruesse ?')

    def test_states(self):
        self.assertEqual(set(ms.STATE_WORD), {schema_model.OK, schema_model.ACTIVE, schema_model.WARN,
                                              schema_model.FAULT, schema_model.OFF, schema_model.NODATA})


class TestInputs(unittest.TestCase):

    def test_inputs_of_adds_security_lines(self):
        src = SimpleNamespace(collect=lambda: {'ts': 1.0, 'security': None, 'security_state': None})
        rows = [{'service': 'axip', 'port_id': 3, 'proto': 'UDP', 'level': 'full', 'alarm': 'calm',
                 'peer': '192.0.2.7'}]
        with mock.patch('core.ui_port.schema_port._sources', return_value=src), \
                mock.patch('core.ui_port.schema_port._security_lines',
                           return_value=(rows, {'running': True, 'enabled': True})):
            state = ms.inputs_of(object())
        self.assertEqual(state['security'], [{'service': 'axip', 'port_id': 3, 'proto': 'UDP', 'level': 'full',
                                              'alarm': 'calm'}])          # only the fields of the model
        self.assertEqual(state['security_state'], ('', 'ok'))

    def test_inputs_of_without_security(self):
        src = SimpleNamespace(collect=lambda: {'ts': 1.0, 'security': None, 'security_state': None})
        with mock.patch('core.ui_port.schema_port._sources', return_value=src), \
                mock.patch('core.ui_port.schema_port._security_lines', return_value=(None, None)):
            state = ms.inputs_of(object())
        self.assertIsNone(state['security'])
        self.assertIsNone(state['security_state'])


class TestCommand(unittest.TestCase):

    def run_schema(self, sysop, args=('SCHEMA',)):
        cmd, _cli, patches = make_map(sysop, None, args)
        for p in patches:
            p.start()
        try:
            with mock.patch.object(ms, 'schema_lines', return_value=['line one', 'line two']) as lines:
                return cmd.cmd_map(), lines
        finally:
            for p in patches:
                p.stop()

    def test_sub(self):
        self.assertIn('SCHEMA', mr.SUBS)
        for word in ('S', 'sch', 'SCHEMA'):
            self.assertEqual(mr.resolve_sub(word), 'SCHEMA')

    def test_sysop_only(self):
        out, lines = self.run_schema(sysop=False)
        self.assertEqual(out, '\r # Sysop login (SYS) required\r')
        lines.assert_not_called()

    def test_sysop(self):
        for args in (('SCHEMA',), ('S',)):
            with self.subTest(args=args):
                out, lines = self.run_schema(sysop=True, args=args)
                self.assertEqual(out, '\rline one\rline two\r')
                core, call, _clock = lines.call_args.args
                self.assertEqual(call, 'MD1NOD-3')

    def test_broken_source_says_no_data(self):
        cmd, _cli, patches = make_map(True, None, ('SCHEMA',))
        for p in patches:
            p.start()
        try:
            with mock.patch.object(ms, 'inputs_of', side_effect=RuntimeError):
                with self.assertLogs('PoPT', 'WARNING'):
                    self.assertEqual(cmd.cmd_map(), '\r # MAP SCHEMA: no data\r')
        finally:
            for p in patches:
                p.stop()

    def test_brake(self):
        clock = [100.0]
        cmd, _cli, patches = make_map(True, None, ('SCHEMA',), clock=lambda: clock[0])
        for p in patches:
            p.start()
        try:
            with mock.patch.object(ms, 'schema_lines', return_value=['x']):
                self.assertEqual(cmd.cmd_map(), '\rx\r')
                self.assertIn('please wait', cmd.cmd_map())
        finally:
            for p in patches:
                p.stop()


if __name__ == '__main__':
    unittest.main()
