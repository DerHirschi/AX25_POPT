"""assertNoLogs for every Python PoPT supports (assertNoLogs exists only from 3.10).

    from tests.log_assert import assert_no_logs
    with assert_no_logs(self, 'PoPT', level='WARNING'):
        ...

Same arguments as unittest's assertNoLogs(logger=None, level=None). From 3.10 on it is that method; before, a handler
on the logger collects records at or above the level and the test fails if there are any (the real check, not a
no-op).
"""
import contextlib
import logging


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


def assert_no_logs(case, logger=None, level=None):
    native = getattr(case, 'assertNoLogs', None)
    if native is not None:
        return native(logger, level)
    return _fallback(case, logger, level)
