"""
Testwache R71 (SECURITY>KOORDINATION-450): a remote GUI process (PoPT.py --remote) writes nothing into the data
folder of the local PoPT. Blind: the real PoPT.py --remote runs as its own process (Tk under xvfb) in a scratch
working folder that holds a local PoPT's configuration and data; the connect dialog is answered by a fake network
client (logged in as admin, every other call of the client answers nothing); the main window comes up and is
closed by its own close protocol. Before and after: path, size, mtime and SHA-256 of every file below the working
folder. Allowed: remote_gui.json and popt-remote*.log only.
"""
import cli  # noqa: F401
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from tests.display_ok import display_ok

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ALLOWED = ('remote_gui.json',)

PREP = textwrap.dedent('''
    import sys; sys.path.insert(0, {root!r})
    from cfg.cfg_fnc import init_dir_struct
    init_dir_struct()
    from cfg.popt_config import POPT_CFG
    POPT_CFG.save_MAIN_CFG_to_file()
    POPT_CFG.save_PORT_CFG_to_file()
    import os
    open(os.path.join('data', 'tw_marker.txt'), 'w').write('local station data')
''')

WRAP = textwrap.dedent('''
    import importlib.abc, importlib.util, os, sys, time
    sys.path.insert(0, {root!r}); sys.path.insert(0, os.path.join({root!r}, 'tests'))
    sys.argv = [os.path.join({root!r}, 'PoPT.py'), '--remote']
    HOLD = {hold}

    class Client:
        """ the NetClient interface as far as the login goes; anything else answers nothing """
        def __init__(self, *a, **k):
            self.pending = []
            self.role = 'admin'
        def login_async(self, call, password, done):
            self.pending.append(done); return 1
        def relogin_async(self, password, done):
            self.pending.append(done); return 2
        def poll(self):
            n = 0
            while self.pending:
                self.pending.pop(0)(True, '', {{'role': 'admin', 'call': 'MD5REM'}}); n += 1
            return n
        def subscribe(self, *a, **k): return 1
        def unsubscribe(self, *a, **k): return None
        def close(self): pass
        def __getattr__(self, name):
            return lambda *a, **k: 0

    def patch(mod):
        orig = mod.run_remote
        prof = {{'host': '127.0.0.1', 'port': 10093, 'call': 'MD5REM', 'tls': True}}
        def run_remote(*a, **k):
            k.setdefault('factory', Client)
            k.setdefault('ask', lambda factory, tr, store: (factory(), {{'role': 'admin'}}, prof))
            return orig(*a, **k)
        mod.run_remote = run_remote

    import tkinter
    _ml = tkinter.Misc.mainloop
    def mainloop(self, n=0):
        if isinstance(self, tkinter.Tk) and not getattr(self, '_tw_armed', False):
            self._tw_armed = True
            def close():
                print('WINDOW_UP', flush=True)
                cmd = self.protocol('WM_DELETE_WINDOW')
                if cmd:
                    self.tk.call(cmd)
                else:
                    self.destroy()
            self.after(int(HOLD * 1000), close)
        return _ml(self, n)
    tkinter.Misc.mainloop = mainloop
    from tkinter import messagebox
    for f in ('askyesno', 'askokcancel', 'askyesnocancel', 'askquestion'):
        setattr(messagebox, f, lambda *a, **k: True)

    class Finder(importlib.abc.MetaPathFinder):
        def find_spec(self, name, path, target=None):
            if name != 'gui.remote_connect.remote_start':
                return None
            sys.meta_path.remove(self)
            spec = importlib.util.find_spec(name)
            loader = spec.loader
            exec_module = loader.exec_module
            def exec_and_patch(module):
                exec_module(module); patch(module)
            loader.exec_module = exec_and_patch
            return spec
    sys.meta_path.insert(0, Finder())
    import runpy
    try:
        runpy.run_path(sys.argv[0], run_name='__main__')
    except SystemExit as ex:
        print('EXIT', ex.code, flush=True)
''')


def snapshot(top):
    out = {}
    for base, dirs, files in os.walk(top):
        dirs[:] = [d for d in dirs if d != '__pycache__']
        for f in files:
            p = os.path.join(base, f)
            if os.path.islink(p):
                continue
            st = os.stat(p)
            with open(p, 'rb') as fh:
                out[os.path.relpath(p, top)] = (st.st_size, st.st_mtime_ns, hashlib.sha256(fh.read()).hexdigest())
    return out


def allowed(rel):
    name = os.path.basename(rel)
    return name in ALLOWED or (name.startswith('popt-remote') and name.endswith('.log'))


@unittest.skipUnless(display_ok() or shutil.which('xvfb-run'), 'needs a display (Tk window) or xvfb-run')
class RemoteWritesNothingLocal(unittest.TestCase):
    HOLD = 6

    def setUp(self):
        self.work = tempfile.mkdtemp(prefix='popt_tw_remote_')
        self.addCleanup(shutil.rmtree, self.work, True)
        os.makedirs(os.path.join(self.work, 'data'))
        for d in ('help', 'image', 'sound'):
            src = os.path.join(ROOT, 'data', d)
            if os.path.isdir(src):
                os.symlink(src, os.path.join(self.work, 'data', d))
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
        self.env = env
        r = subprocess.run([sys.executable, '-c', PREP.format(root=ROOT)], cwd=self.work, env=env,
                           capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        self.before = snapshot(self.work)
        self.assertTrue(any(k.endswith('.popt') for k in self.before), sorted(self.before)[:20])

    def run_remote(self):
        wrap = os.path.join(tempfile.mkdtemp(prefix='popt_tw_wrap_'), 'wrap.py')
        self.addCleanup(shutil.rmtree, os.path.dirname(wrap), True)
        with open(wrap, 'w') as fh:
            fh.write(WRAP.format(root=ROOT, hold=self.HOLD))
        cmd = [sys.executable, wrap]
        if not display_ok():
            cmd = ['xvfb-run', '-a'] + cmd
        return subprocess.run(cmd, cwd=self.work, env=self.env, capture_output=True, text=True, timeout=180)

    def test_nothing_written_but_remote_gui_json_and_log(self):
        r = self.run_remote()
        self.assertIn('WINDOW_UP', r.stdout, f'the remote window did not come up: rc={r.returncode}\n'
                                             f'{r.stdout[-1500:]}\n{r.stderr[-3000:]}')
        after = snapshot(self.work)
        changed = sorted(k for k in set(self.before) | set(after)
                         if self.before.get(k) != after.get(k) and not allowed(k))
        detail = [(k, self.before.get(k, ('new',))[0], after.get(k, ('gone',))[0]) for k in changed]
        self.assertEqual(changed, [], f'written into the local PoPT folder by the remote GUI (path, size before, after): {detail}')

    def test_existing_local_logs_untouched(self):
        """ the local PoPT's logs of today exist (it runs next to it): the remote GUI must not append to them """
        import time
        day = time.strftime('%y%m%d')
        logs = os.path.join(self.work, 'data', 'logs')
        os.makedirs(logs, exist_ok=True)
        for prefix in ('popt', 'admin', 'bbs', 'cmd', 'log_book', 'ft'):
            with open(os.path.join(logs, f'{prefix}{day}.log'), 'w') as fh:
                fh.write('local line\n')
        self.before = snapshot(self.work)
        r = self.run_remote()
        self.assertIn('WINDOW_UP', r.stdout, r.stderr[-3000:])
        after = snapshot(self.work)
        changed = sorted(k for k in set(self.before) | set(after)
                         if self.before.get(k) != after.get(k) and not allowed(k))
        detail = [(k, self.before.get(k, ('new',))[0], after.get(k, ('gone',))[0]) for k in changed]
        self.assertEqual(changed, [], f'local logs touched (path, size before, after): {detail}')


if __name__ == '__main__':
    unittest.main()
