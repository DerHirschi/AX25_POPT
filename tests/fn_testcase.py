"""
Run test modules written as plain functions (``def test_x(tmp_path, monkeypatch): ...``) with unittest.

The PRP tests were written in that style; ``unittest discover`` ignores module-level functions, so they
never ran in the suite. At the end of such a module:

    TestSomething = function_test_case(globals(), fixtures={'setup': setup})

builds one ``unittest.TestCase`` with a method per ``test_*`` function. Parameters are filled by name:

* ``tmp_path``    – ``pathlib.Path`` of a fresh temporary directory, removed after the test
* ``monkeypatch`` – ``MonkeyPatch`` (``setattr``, ``setitem``, ``setenv``/``delenv``), undone after the test
* ``request``     – object with ``node.name`` = name of the test function
* any name in ``fixtures`` – a function (parameters resolved the same way); a generator function is
  set up up to its ``yield`` (the yielded value is passed) and finished after the test.

``autouse`` names fixtures that run for every test without being a parameter. A fixture may raise
``unittest.SkipTest``. Plain ``assert`` statements fail the test as usual.
"""
import functools
import importlib
import inspect
import os
import pathlib
import shutil
import tempfile
import unittest

_NOTSET = object()


class MonkeyPatch:
    """ Minimal monkeypatch with undo: setattr (also 'pkg.mod.attr' form), setitem, setenv/delenv """

    def __init__(self):
        self._undo = []

    def setattr(self, target, name, value=_NOTSET):
        if isinstance(target, str):                     # setattr('pkg.mod.attr', value)
            if value is not _NOTSET:
                raise TypeError('string target: setattr("pkg.mod.attr", value)')
            value = name
            mod_name, name = target.rsplit('.', 1)
            target = _resolve(mod_name)
        if inspect.isclass(target):
            old = target.__dict__.get(name, _NOTSET)     # keeps the descriptor (staticmethod ...)
        else:
            # Only what the instance itself holds; an inherited (class) attribute is removed again on undo,
            # not copied into the instance
            old = vars(target).get(name, _NOTSET) if hasattr(target, '__dict__') else getattr(target, name, _NOTSET)
        self._undo.append(lambda: delattr(target, name) if old is _NOTSET else setattr(target, name, old))
        setattr(target, name, value)

    def setitem(self, mapping, key, value):
        old = mapping.get(key, _NOTSET) if hasattr(mapping, 'get') else _NOTSET
        self._undo.append(lambda: mapping.pop(key, None) if old is _NOTSET else mapping.__setitem__(key, old))
        mapping[key] = value

    def setenv(self, name, value):
        self.setitem(os.environ, name, str(value))

    def delenv(self, name, raising=True):
        if name not in os.environ:
            if raising:
                raise KeyError(name)
            return
        old = os.environ[name]
        self._undo.append(lambda: os.environ.__setitem__(name, old))
        del os.environ[name]

    def undo(self):
        while self._undo:
            self._undo.pop()()


def _resolve(dotted: str):
    """ 'pkg.mod' or 'pkg.mod.Class' -> object """
    parts = dotted.split('.')
    for i in range(len(parts), 0, -1):
        try:
            obj = importlib.import_module('.'.join(parts[:i]))
        except ImportError:
            continue
        for attr in parts[i:]:
            obj = getattr(obj, attr)
        return obj
    raise ImportError(dotted)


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
