"""Test helper (DEV-Config): run PoPT config code in an empty temporary working directory."""
import os
import tempfile
import weakref


class TmpDataDirMixin:
    """ chdir into an empty temp dir with data/userdata/ (all PoPT paths are relative).

    KOORDINATION (R59, DEV-Testwache): the CFG-Writer of a Main_CFG writes data/popt_cfg.popt relative to the cwd
    when it runs. A save of this test still in the writer after the next test's chdir would land in THAT test's
    data/ (its Main_CFG would load this config). Every Main_CFG made during the test is remembered, and tearDown
    waits for its pending saves (flush_saves: written into this test's data/, no log line), before the cwd
    goes back and the temp dir is removed. Test code only. """

    def setUp(self):
        self._old_cwd = os.getcwd()
        self._tmp = tempfile.TemporaryDirectory()
        os.chdir(self._tmp.name)
        os.makedirs(os.path.join('data', 'userdata'))
        self._cfgs_made = weakref.WeakSet()
        self._cfg_init_patch = None
        try:
            import cli  # noqa: F401  (import order of the PoPT packages: before cfg)
            from cfg.popt_config import Main_CFG
        except ImportError:             # pragma: no cover - a mixin user without the PoPT config
            return
        made, real_init = self._cfgs_made, Main_CFG.__init__

        def init(cfg, *args, **kwargs):
            made.add(cfg)
            return real_init(cfg, *args, **kwargs)
        from unittest import mock
        self._cfg_init_patch = mock.patch.object(Main_CFG, '__init__', init)
        self._cfg_init_patch.start()

    def tearDown(self):
        if self._cfg_init_patch is not None:
            self._cfg_init_patch.stop()
            self._cfg_init_patch = None
        for cfg in list(self._cfgs_made):
            try:
                cfg.flush_saves(timeout=5)       # what is pending is written now, into THIS test's data/
            except Exception:           # noqa: BLE001 - a half-made Main_CFG: nothing of it can be pending
                pass
        os.chdir(self._old_cwd)
        self._tmp.cleanup()

    @staticmethod
    def read_bytes(path):
        with open(path, 'rb') as file:
            return file.read()
