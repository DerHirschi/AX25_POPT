"""assertNoLogs for every Python PoPT supports (assertNoLogs exists only from 3.10).

    from tests.log_assert import assert_no_logs
    with assert_no_logs(self, 'PoPT', level='WARNING'):
        ...

Same arguments as unittest's assertNoLogs(logger=None, level=None). From 3.10 on it is that method; before, a handler
on the logger collects records at or above the level and the test fails if there are any (the real check, not a
no-op).

Before it starts collecting it waits for the background writer of the main config (CFG-Writer, flush_saves): a
save an earlier test left behind logs "Main CFG: Config saved ... in the background" from the writer thread, and
that line must not fall into this test's window (KOORDINATION>TESTWACHE-80, pi1). Only when cfg.popt_config is
loaded already (no import as a side effect); a writer that does not finish in BG_WAIT_S is left alone.
"""
import contextlib
import logging
import sys

BG_WAIT_S = 5.0


def settle_background_writers(timeout: float = BG_WAIT_S) -> bool:
    """ wait until the main config's background writer has nothing pending; True if idle (or there is none) """
    mod = sys.modules.get('cfg.popt_config')
    cfg = getattr(mod, 'POPT_CFG', None) if mod is not None else None
    flush = getattr(cfg, 'flush_saves', None)
    if flush is None:
        return True
    try:
        return bool(flush(timeout))
    except Exception:                       # a test that replaced the config must not break here
        return False


def _level(level):
    if level is None:
        return logging.INFO
    if isinstance(level, str):
        return logging.getLevelName(level.upper())
    return int(level)


@contextlib.contextmanager
def _fallback(case, logger=None, level=None):
    if isinstance(logger, logging.Logger):
        log = logger
    else:
        log = logging.getLogger(logger)
    lvl = _level(level)
    records = []

    class _Collect(logging.Handler):
        def emit(self, record):
            records.append(record)

    handler = _Collect(lvl)
    old_level, old_propagate, old_disabled = log.level, log.propagate, log.disabled
    log.addHandler(handler)
    log.setLevel(lvl)
    log.propagate = False
    log.disabled = False
    try:
        yield
    finally:
        log.removeHandler(handler)
        log.setLevel(old_level)
        log.propagate = old_propagate
        log.disabled = old_disabled
    if records:
        case.fail('Unexpected logs found: %r' % ['%s:%s:%s' % (r.levelname, r.name, r.getMessage())
                                                  for r in records[:5]])


@contextlib.contextmanager
def assert_no_logs(case, logger=None, level=None):
    settle_background_writers()
    native = getattr(case, 'assertNoLogs', None)
    with (native(logger, level) if native is not None else _fallback(case, logger, level)):
        yield
