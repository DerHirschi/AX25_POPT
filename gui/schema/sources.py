"""The sources of the system schema live in the core (core/schema_sources.py, Fern-S2 order 8 o, DEV-Core
CORE>GUI-2-8): this module keeps the names for the windows and the detail views, and adds what only the window has.

- SchemaSources(core, cfg).collect(sec_snap=None): the core's, with the window's security lines (gui/security/model).
  Kept for the tests of the sources and the tools; the windows no longer read the core with it.
- FacadeSource(ui, cfg): what the schema window and the side tab read (S2 facade): query schema.state (operator,
  DEV-Core). The security lines come from DEV-Security's area later (the core leaves them None); until then they
  are built here only from a security snapshot the security window already holds (sec_snap, SY4 tab) - no core
  access. Refused or failed: None, the frame keeps its last picture.
"""
import core.schema_sources as _core_sources  # noqa: F401  (tests patch _log_warning there)
from core.schema_sources import *  # noqa: F401,F403
from core.schema_sources import (Background, SchemaSources as _CoreSources, SEC_FIELDS, _as_count,  # noqa: F401
                                 _call, _log_source_error, _log_warning, _safe, converse_details, conn_input,
                                 lock_counts, map_path, routing_peers)


class SchemaSources(_CoreSources):
    def collect(self, sec_snap=None, sec_model=None) -> dict:
        if sec_model is None:
            from gui.security import model as sec_model
        return super().collect(sec_snap, sec_model)


def security_lines(sec_snap, cfg) -> tuple:
    """ (lines, state) of the schema's security box from a security snapshot (as SchemaSources._security) """
    from gui.security import model as sec_model
    if not hasattr(sec_model, 'line_states'):
        return None, None
    snap = sec_snap or {}
    sec_cfg = _call(cfg, 'get_CFG_by_key', 'security') if cfg is not None else None
    lines = [{key: x.get(key) for key in SEC_FIELDS} for x in sec_model.line_states(snap, sec_cfg or {})]
    state = _safe(sec_model.system_state, snap) if hasattr(sec_model, 'system_state') else None
    return lines, state


class FacadeSource:
    """ source(sec_snap=None) -> inputs dict of gui/schema/model.py, over the S2 facade """

    def __init__(self, ui, cfg=None):
        self._ui = ui
        self._cfg = cfg
        self._failed = False

    def __call__(self, sec_snap=None):
        try:
            state = self._ui.query('schema.state')
        except Exception as ex:     # noqa: BLE001 - refused (role) / core gone: the frame keeps its picture
            if not self._failed:
                self._failed = True
                _log_warning(f'System schema: schema.state: {ex}')
            return None
        self._failed = False
        if not isinstance(state, dict):
            return None
        if state.get('security') is None and isinstance(sec_snap, dict):
            state['security'], state['security_state'] = _safe(security_lines, sec_snap, self._cfg) or (None, None)
        return state


def facade_source(root_win, cfg=None):
    """ FacadeSource of the window's UiClient, None without one """
    get = getattr(root_win, 'get_ui_client', None)
    ui = get() if callable(get) else None
    return FacadeSource(ui, cfg) if ui is not None else None
