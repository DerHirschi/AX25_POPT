"""
S2: query and command modules of other areas (BBS, Converse, routing ...), registered by their owners themselves
(core/ui_port/REGISTRIEREN.md). The core imports them once at its start (PoPTCore._init_parts -> load()); a module
that fails to import is logged and left out - the rest of the facade works on.

    AREA_MODULES   the modules, one line each, added by the owner of the area in his commit (DEV-Core reviews)

Tk-free (Python >= 3.8).
"""
import importlib
import logging

from cfg.logger_config import logger

AREA_MODULES = (
    'bbs.bbs_ui_port',          # DEV-BBS: 7plus attachments (PRIO 88 stage 4)
    'bbs.bbs_ui_port_msg',      # DEV-BBS: compose window (Fern-GUI S2 order 6)
    'bbs.bbs_ui_port_center',   # DEV-BBS: message center (KOORDINATION>BBS-104)
    'automation.automation_ui_port',         # DEV-Core for the automation (G16): automation.reload
)

_loaded = {}


def load(modules=None) -> dict:
    """ imports the area modules not imported yet; {module: '' | error text} of this call """
    out = {}
    for name in (AREA_MODULES if modules is None else modules):
        if name in _loaded:
            continue
        try:
            importlib.import_module(name)
            _loaded[name] = out[name] = ''
        except Exception as ex:      # noqa: one broken area must not stop the core
            _loaded[name] = out[name] = f'{type(ex).__name__}: {ex}'
            logger.log(logging.ERROR, f"UI facade: area module {name} not loaded: {ex!r}", exc_info=True)
    return out
