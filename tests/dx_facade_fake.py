"""
Fern-S2 order 8 (DEV-GUI-2): the DX mode window talks to the facade (dx_state, dx.start, dx.stop, dx.set_cfg,
dx.ack_hint). DxFacade runs those against a fake DxMode (tests/test_dx_mode_gui.FakeDx) the way core/ui_port/dx_port
does and publishes job_done at once (picked up at the window's next drain). Tk-free.
"""
from fake_ui_client import FakeUiClient


class DxFacade(FakeUiClient):
    def __init__(self, dx, port_ids=(1, 2, 3), clock=None):
        super().__init__(queries={'dx_state': self._state, 'ports': {p: {} for p in port_ids}})
        self.dx = dx
        self._clock = clock or dx._clock

    def _state(self):
        if self.dx is None:
            return {'available': False}
        st = self.dx.status()
        now = self._clock()
        cfg = self.dx.cfg()
        return {'available': True, 'active': bool(st['ports']), 'ports': list(st['ports']), 'by': st['by'],
                'since': st.get('since') or 0,
                'left_s': int(st['until'] - now) if st.get('until') else 0,
                'tail_left_s': int(st['tail_until'] - now) if st.get('tail_until') else 0,
                'auto': bool(cfg.get('auto_on_dx_alarm')), 'auto_reasons': list(cfg.get('auto_reasons') or ['dx']),
                'was_active': float(getattr(self.dx, 'was_active', 0) or 0)}

    def call(self, name, /, **args):
        job_id = super().call(name, **args)
        ok, error = True, ''
        if name == 'dx.start':
            ok = self.dx.start(args['ports'] or None, by='hand', max_min=args.get('max_min'))
            error = '' if ok else 'DX mode not started (no radio port)'
        elif name == 'dx.stop':
            ok = self.dx.stop(by='hand')
            error = '' if ok else 'DX mode was not on'
        elif name == 'dx.set_cfg':
            setter = getattr(self.dx, 'set_cfg', None)
            after = setter(args['changes'], by='ui', save=False) if callable(setter) else None
            changes = args['changes']
            ok = after is not None and all(          # gap audit r53: also {'ports': [...]} (the window's choice)
                (bool(after.get(k)) == bool(v)) if k == 'auto_on_dx_alarm' else
                (sorted(after.get(k) or []) == sorted(v)) if k == 'ports' else True
                for k, v in changes.items())
            error = '' if ok else 'not stored'
        elif name == 'dx.ack_hint':
            self.dx.ack_was_active()
        self.finish(ok=ok, error=error, job_id=job_id)
        return job_id
