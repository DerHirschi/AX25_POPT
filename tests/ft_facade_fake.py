"""
Test helper (DEV-FileTransfer, R58): the facade of the main window for the FT windows without a running core.
Facade(connections) patches gui/guiMain/ui_access so that core_query, core_call, core_call_then and core_query_then
run the real queries and commands of ax25/ax25_ft/ft_ui_port.py and core/ui_port/ft_port.py against a fake core (get_all_connections), checked as
the local GUI client (role admin unless given) - the windows' way to the core, end to end, in one thread.
Commands and slow queries answer at once (as after the next core round). calls: [(name, args, ok, error)].
"""
from unittest import mock

from ax25.ax25_ft import ft_ui_port  # noqa: F401 - registers the ft.* names
from core.ui_port import commands, ft_port, queries  # noqa: F401 - ft_port: ft_offer, ft.send
from core.ui_port.plain import freeze, plain
from gui.guiMain import ui_access


class FakeCore:
    def __init__(self, connections=None):
        self.connections = connections if connections is not None else {}

    def get_all_connections(self):
        return self.connections


class Facade:
    def __init__(self, connections=None, role='admin'):
        self.core = FakeCore(connections)
        self.role = role
        self.calls = []
        self._patches = [mock.patch.object(ui_access, name, getattr(self, name))
                         for name in ('core_query', 'core_call', 'core_call_then', 'core_query_then')]

    def __enter__(self):
        for p in self._patches:
            p.start()
        return self

    def __exit__(self, *exc):
        for p in reversed(self._patches):
            p.stop()

    # ------------------------------------------------------------ as ui_access
    def core_query(self, owner, query, /, **args):
        q = queries.QUERIES[query]
        if commands.role_rank(self.role) < commands.role_rank(q.role):
            return None
        return freeze(plain(q.fnc(self.core, **args)))

    def run(self, name, args):
        """ (ok, error) of a command, as its job_done would say it """
        try:
            cmd, checked = commands.check('local', self.role, name, args)
            cmd.fnc(self.core, **checked)
        except Exception as ex:                 # noqa: the answer of the job (refused, failed)
            self.calls.append((name, dict(args), False, str(ex)))
            return False, str(ex)
        self.calls.append((name, dict(args), True, ''))
        return True, ''

    def core_call(self, owner, command, /, **args):
        ok, _error = self.run(command, args)
        return len(self.calls) if ok else 0

    def core_call_then(self, owner, command, done, /, **args):
        ok, error = self.run(command, args)
        done(ok, error)
        return len(self.calls)

    def core_query_then(self, owner, query, done, /, **args):
        try:
            got = self.core_query(owner, query, **args)
        except Exception as ex:                 # noqa: the answer of the job
            done(False, str(ex), None)
            return 1
        done(True, '', got)
        return 1
