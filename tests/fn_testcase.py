"""
Run test modules written as plain functions (``def test_x(tmp_path, monkeypatch): ...``) with unittest.

The PRP tests were written in that style; ``unittest discover`` ignores module-level functions, so they
never ran in the suite. At the end of such a module:

    TestSomething = function_test_case(globals(), fixtures={'setup': setup})

builds one ``unittest.TestCase`` with a method per ``test_*`` function. Parameters are filled by name:

* ``tmp_path``    – ``pathlib.Path`` of a fresh temporary directory, removed after the test
* ``monkeypatch`` – ``MonkeyPatch`` (``setattr``), undone after the test
* ``request``     – object with ``node.name`` = name of the test function
* any name in ``fixtures`` – a function (parameters resolved the same way); a generator function is
  set up up to its ``yield`` (the yielded value is passed) and finished after the test.

``autouse`` names fixtures that run for every test without being a parameter. A fixture may raise
``unittest.SkipTest``. Plain ``assert`` statements fail the test as usual.
"""
import functools
import inspect
import pathlib
import shutil
import tempfile
import unittest

_NOTSET = object()


class MonkeyPatch:
    """ Minimal monkeypatch: setattr with undo (class attributes keep their descriptor, e.g. staticmethod) """

    def __init__(self):
        self._undo = []

    def setattr(self, target, name, value):
        if inspect.isclass(target):
            old = target.__dict__.get(name, _NOTSET)
        else:
            old = getattr(target, name, _NOTSET)
        self._undo.append((target, name, old))
        setattr(target, name, value)

    def undo(self):
        while self._undo:
            target, name, old = self._undo.pop()
            if old is _NOTSET:
                delattr(target, name)
            else:
                setattr(target, name, old)


class _Request:
    def __init__(self, name):
        self.node = type('Node', (), {'name': name})()


class _Resolver:
    """ Resolves the parameters of one test run; values are created once and torn down in reverse order """

    def __init__(self, testcase, test_name, fixtures):
        self._tc = testcase
        self._fixtures = fixtures
        self._values = {}
        self._test_name = test_name

    def get(self, name):
        if name in self._values:
            return self._values[name]
        if name == 'tmp_path':
            path = tempfile.mkdtemp(prefix='popt_test_')
            self._tc.addCleanup(shutil.rmtree, path, True)
            value = pathlib.Path(path)
        elif name == 'monkeypatch':
            value = MonkeyPatch()
            self._tc.addCleanup(value.undo)
        elif name == 'request':
            value = _Request(self._test_name)
        elif name in self._fixtures:
            value = self._run_fixture(self._fixtures[name])
        else:
            raise TypeError(f'{self._test_name}: unknown parameter {name!r}')
        self._values[name] = value
        return value

    def call(self, fnc):
        kwargs = {p: self.get(p) for p in inspect.signature(fnc).parameters}
        return fnc(**kwargs)

    def _run_fixture(self, fnc):
        if not inspect.isgeneratorfunction(fnc):
            return self.call(fnc)
        gen = self.call(fnc)
        value = next(gen)

        def _finish():
            try:
                next(gen)
            except StopIteration:
                pass
        self._tc.addCleanup(_finish)
        return value


def _make_method(fnc, fixtures, autouse):
    @functools.wraps(fnc)
    def method(self):
        res = _Resolver(self, fnc.__name__, fixtures)
        for name in autouse:
            res.get(name)
        res.call(fnc)
    return method


def function_test_case(namespace: dict, fixtures=None, autouse=()):
    """ TestCase with one method per module-level ``test_*`` function of ``namespace`` (``globals()``) """
    fixtures = dict(fixtures or {})
    module = namespace.get('__name__', 'tests')
    attrs = {'__module__': module}
    for name, obj in namespace.items():
        if name.startswith('test_') and inspect.isfunction(obj) and obj.__module__ == module:
            attrs[name] = _make_method(obj, fixtures, tuple(autouse))
    case_name = 'Test_' + module.rsplit('.', 1)[-1].replace('test_', '', 1)
    return type(case_name, (unittest.TestCase,), attrs)
