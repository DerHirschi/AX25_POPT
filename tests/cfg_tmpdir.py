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
    goes back and the temp dir is removed. The same for every UserDB of the test (save_data_soon thread, R61).
    Test code only. """

    def setUp(self):
        self._old_cwd = os.getcwd()
        self._tmp = tempfile.TemporaryDirectory()
        os.chdir(self._tmp.name)
        os.makedirs(os.path.join('data', 'userdata'))
        self._cfgs_made = weakref.WeakSet()
        self._udbs_made = weakref.WeakSet()
        self._init_patches = []
        from unittest import mock
        try:
            import cli  # noqa: F401  (import order of the PoPT packages: before cfg)
            from cfg.popt_config import Main_CFG
        except ImportError:             # pragma: no cover - a mixin user without the PoPT config
            return
        self._wrap_init(mock, Main_CFG, self._cfgs_made)
        try:
            from UserDB.UserDBmain import UserDB
        except ImportError:             # pragma: no cover
            return
        # KOORDINATION>TESTWACHE-79 (R61): save_data_soon writes data/UserDB.json from a thread up to 1 s later,
        # relative to the cwd then - a user DB of this test must not land in the next test's data/
        self._wrap_init(mock, UserDB, self._udbs_made)

    def _wrap_init(self, mock, cls, made):
        real_init = cls.__init__

        def init(obj, *args, **kwargs):
            made.add(obj)
            return real_init(obj, *args, **kwargs)
        patcher = mock.patch.object(cls, '__init__', init)
        patcher.start()
        self._init_patches.append(patcher)

    def tearDown(self):
        for patcher in reversed(self._init_patches):
            patcher.stop()
        self._init_patches = []
        for cfg in list(self._cfgs_made):
            try:
                cfg.flush_saves(timeout=5)       # what is pending is written now, into THIS test's data/
            except Exception:           # noqa: BLE001 - a half-made Main_CFG: nothing of it can be pending
                pass
        udbs = list(self._udbs_made)
        try:                            # R61: the User-DB of the process too (userdb_boot), never made here
            import UserDB.UserDBmain as _udbm
            single = _udbm._HOLD.get('db')
        except (ImportError, AttributeError):
            single = None
        if single is not None and all(single is not u for u in udbs):
            udbs.append(single)
        for udb in udbs:
            self._settle_user_db(udb)
        os.chdir(self._old_cwd)
        self._tmp.cleanup()

    @staticmethod
    def _settle_user_db(udb, timeout: float = 5.0):
        """ a requested save_data_soon is written now (flush_soon), and the soon worker has ended: it may have
            taken 'pending' just before and still write after flush_soon returned """
        import time
        try:
            udb.flush_soon()
        except Exception:               # noqa: BLE001 - a half-made UserDB: nothing of it can be pending
            return
        lock = getattr(udb, '_soon_lock', None)
        if lock is None:
            return
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            with lock:
                if not udb._soon_running:
                    return
            time.sleep(0.01)

    @staticmethod
    def read_bytes(path):
        with open(path, 'rb') as file:
            return file.read()
