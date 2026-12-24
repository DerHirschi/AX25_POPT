"""
S2 (Fern-GUI), DX mode in the main window (GUI>KOORDINATION-294 Q13, gui/guiMain/frames/side_global.py):

    snapshot dx_state   {'available', 'active', 'ports', 'by', 'left_s', 'tail_left_s', 'auto', 'auto_reasons'}
                        (DxMode.status(); times as seconds left, the mode's clock is monotonic), every 1 s
    command  dx.start(ports=[])   the DX mode on: the ports given, else those of the DX settings
    command  dx.stop              the DX mode off

Operator, local only (S3: Security). The settings: dx.set_cfg (settings_port.py). Tk-free (Python >= 3.8).
"""
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import snapshot

DX_REFRESH_S = 1.0
OFF = {'available': False, 'active': False, 'ports': [], 'by': '', 'left_s': 0, 'tail_left_s': 0, 'auto': False,
       'auto_reasons': []}


def _dx(core):
    from automation.dx_mode_view import get_dx
    return get_dx(core)


@snapshot('dx_state', role='operator', refresh_s=DX_REFRESH_S, local_only=True)
def _dx_state(core):
    """ the DX mode: available, active, ports, started by, seconds left (also of the tail after a DX alarm),
        automatic start on a DX alarm and its reasons """
    dx = _dx(core)
    if dx is None:
        return dict(OFF)
    st = dx.status()
    clock = getattr(dx, '_clock', None)
    tail = st.get('tail_until') or 0
    tail_left = max(0, int(tail - clock())) if tail and callable(clock) else 0
    ports = [int(p) for p in st.get('ports') or []]
    return {'available': True, 'active': bool(ports), 'ports': ports, 'by': str(st.get('by') or ''),
            'left_s': int(st.get('left_s') or 0), 'tail_left_s': tail_left, 'auto': bool(st.get('auto')),
            'auto_reasons': [str(r) for r in st.get('auto_reasons') or []]}


@command('dx.start', role='operator', local_only=True, args={'ports': (list, [])})
def _dx_start(core, ports):
    """ the DX mode on, for the ports given (else those of the DX settings or of the DX alarm) """
    if not all(type(p) is int for p in ports):
        raise ValueError('ports: port ids')
    dx = _dx(core)
    if dx is None:
        raise JobFailed('no DX mode')
    if not dx.start(ports=list(ports) or None, by='hand'):
        raise JobFailed('DX mode not started (no radio port)')
    _dirty(core)


@command('dx.stop', role='operator', local_only=True, args={})
def _dx_stop(core):
    """ the DX mode off """
    dx = _dx(core)
    if dx is None:
        raise JobFailed('no DX mode')
    if not dx.stop(by='hand'):
        raise JobFailed('DX mode was not on')
    _dirty(core)


def _dirty(core):
    snaps = getattr(core, 'ui_snapshots', None)
    if snaps is not None:
        snaps.mark_dirty('dx_state')
