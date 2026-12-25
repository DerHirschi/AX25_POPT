"""Test package. Run as 'python -m unittest tests.<module>' (suite.sh) the logging is set up here once, as a start of
PoPT does it (CONFIG-86): log files in the test copy's log folder, handlers, exception hooks. A test that needs
the log files or handlers calls cfg.logger_config.setup_logging() itself - a run from inside tests/
('cd tests; python -m unittest <module>') does not load this file."""
from cfg.logger_config import setup_logging

setup_logging('test')
