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
    'converse.converse_ui_port',        # D converse.state, converse.reload (DEV-GUI-2, Fern-S2)
    'core.net_inventory.ui_port',       # E netinv.running, netinv.reload (DEV-GUI-2, Fern-S2)
    'core.pipe_ui_port',                # I pipe.cfgs/remove/detach/save/attach (DEV-GUI-2, Fern-S2)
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
