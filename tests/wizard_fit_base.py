"""
Helper of the wizard fit tests (KOORDINATION R42, fit hunt DEV-GUI-2 22.12.): every step of every wizard in its
window (820x580, the size _center gives; it fits 1280x720), in every language, in the ttk themes every test host
has, with normal and 10 % wider fonts. A step fits when gui_classes.guiCL_fit.overflow finds nothing cut.

Step variants: every wizard is walked once with its defaults and once per value of each tile choice (the kind of
port, the way of the first start ...), so every step that a choice can show is measured. Example values only:
calls MD..., addresses RFC 5737.
"""
import sys
import importlib

from fit_themes import THEMES  # noqa: E402  built in + awdark/awlight where the host has awthemes (GUI-2-101)
from tests.display_ok import display_ok
SCALES = (1.0, 1.1)


def all_langs() -> tuple:
    from cfg.constant import LANG_IND
    return tuple(sorted(set(LANG_IND.values())))


def _t(name):
    return importlib.import_module(f'tests.test_wizard_{name}')


def _first_start():
    from core.wizard import first_start
    return first_start.build(themes=list(THEMES), cur_theme='clam', cur_lang=0)


def _access():
    import types
    from core.wizard import access_wizard

    class _DB:
        def __init__(self):
            self.db = {}

        def get_entry(self, call, add_new=True, with_ssid=False):
            call = str(call).upper()
            if call not in self.db and add_new:
                self.db[call] = types.SimpleNamespace(call_str=call)
            return self.db.get(call)

        def save_data(self):
            pass
    return access_wizard.build({'MD1ABC': {'stat_parm_Call': 'MD1ABC', 'stat_parm_cli': 'USER'}}, _DB())


def _port():
    from core.wizard import port_wizard
    return port_wizard.build({0: {'parm_PortName': 'AXIP', 'parm_PortTyp': 'AXIP'}},
                             {'MD1ABC': 'USER', 'MD2NOD': 'NODE'}, devices=lambda: ['/dev/ttyUSB0'],
                             find_exe=lambda: '/usr/bin/direwolf', audio=lambda: [('plughw:1,0', 'USB Audio')])


# wizard id -> (builder, values that let the walk pass the required fields)
WIZARDS = {
    'first_start': (_first_start, {'call': 'MD1ABC', 'locator': 'JO62QM', 'serial_dev': '/dev/ttyUSB0',
                                   'modem_host': '192.0.2.1', 'modem_port': '8001'}),
    'port': (_port, {'serial_dev': '/dev/ttyUSB0', 'modem_host': '192.0.2.1', 'modem_port': '10093',
                     'axip_port': '10094', 'tn_port': '10095', 'kernel_iface': 'ax0', 'emu_calls': 'MD3ABC',
                     'emu_tcp_port': '10096'}),
    'access': (_access, {}),
    'aprs': (lambda: _t('aprs')._build(), {'aprs_call': 'MD1ABC', 'locator': 'JO62QM', 'is_call': 'MD1ABC'}),
    'beacon': (lambda: _t('beacon')._build(), {}),
    'bbs': (lambda: _t('bbs')._build(), {}),
    'fwd': (lambda: _t('fwd')._build(), {'dest_call': 'MD2BBS-8', 'regio': '#NRW.DEU.EU', 'axip_host': '192.0.2.10'}),
    'converse': (lambda: _t('converse')._build(), {}),
    'netrom': (lambda: _t('netrom')._build(), {'call': 'MD3NOD', 'axip_ip': '192.0.2.11'}),
    'node': (lambda: _t('node')._build(), {}),
    'tnn': (lambda: _t('tnn')._build(), {'tnb': 'node.tnb'}),
}


def _tile_choices(wizard):
    """ [(key, [values])] of the choice fields shown as tiles (they decide which steps follow) """
    from core.wizard.model import KIND_CHOICE
    out = []
    for step in wizard.steps:
        for field in step.fields:
            if field.kind != KIND_CHOICE or field.sends:
                continue
            try:
                choices = field.get_choices({})
            except Exception:
                continue
            if choices and any(c.icon for c in choices):
                out.append((field.key, [c.value for c in choices]))
    return out


def variants(wizard_id):
    """ [(variant name, state, number of next() to each step)] - each distinct page once.
    A page is the step plus its visible fields (a choice can change the fields of a step). """
    from core.wizard.model import WizardRun
    build, base = WIZARDS[wizard_id]
    wizard = build()
    states = [('default', dict(base))]
    tiles = _tile_choices(wizard)
    for key, values in tiles:
        for value in values:
            states.append((f'{key}={value}', dict(base, **{key: value})))
    # pairs: a choice on a later step is only reached after another choice (port: emulator ▸ radio side)
    for i, (key, values) in enumerate(tiles):
        for key2, values2 in tiles[i + 1:]:
            for value in values:
                for value2 in values2:
                    states.append((f'{key}={value},{key2}={value2}', dict(base, **{key: value, key2: value2})))
    seen = set()
    out = []
    for name, state in states:
        run = WizardRun(build(), state=dict(state))
        for n in range(40):
            step = run.current_step()
            page = (step.id, tuple(f.key for f in step.fields if f.is_visible(run.state)))
            if page not in seen:
                seen.add(page)
                out.append((name, state, n, step.id))
            if run.is_preview() or not run.next():
                break
    return out


def open_run(wizard_id, state, steps):
    from core.wizard.model import WizardRun
    build, _base = WIZARDS[wizard_id]
    run = WizardRun(build(), state=dict(state))
    for _ in range(steps):
        run.next()
    return run


def measure(theme: str, scale: float, wizard_ids=None) -> list:
    """ ['wizard step (variant) lang: where dx dy'] of every page that does not fit; [] = all fit. Probes are not
    started (they would go to the network); everything else is the real window. """
    import tkinter as tk
    from tkinter import ttk
    from unittest import mock
    from gui.gui_classes.guiCL_fit import overflow, scale_fonts
    from gui.wizard.tk_wizard import WIN_H, WIN_W, WizardWindow
    out = []
    pages = {wid: variants(wid) for wid in (wizard_ids or WIZARDS)}
    with mock.patch.object(WizardWindow, '_start_probe', lambda self, probe: None):
        root = tk.Tk()
        try:
            root.withdraw()
            _style = ttk.Style(root)
            __import__('fit_themes').ready(_style)          # GUI-2-101: awdark/awlight loaded
            _style.theme_use(theme)
            scale_fonts(root, scale)
            for wid, plist in pages.items():
                win = None
                for name, state, steps, step_id in plist:
                    run = open_run(wid, state, steps)
                    if win is None:
                        win = WizardWindow(run, master=root, lang_key='', lang=0)
                        win.win.geometry(f'{WIN_W}x{WIN_H}+0+0')
                    win.run = run
                    # POPT_FUNK_FIT_PART='i.n': every n-th language (slow host, Mac: one theme > 90 min)
                    for lang in __import__('fit_parts').env_slice(all_langs(), 'langs'):
                        win._lang = lang
                        win.render()
                        for where, dx, dy in overflow(win.win):
                            out.append(f'{wid} {step_id} ({name}) lang {lang}: {where.split(".!")[-1]} {dx} {dy}')
                            # at once on stderr: a slow host that runs into its time limit still shows what it found
                            print(f'[wizard-fit] {theme} {scale}: {out[-1]}', file=sys.stderr, flush=True)
                if win is not None:
                    win.close()
        finally:
            root.destroy()
    return out


class FitMixin:
    """ subclass with unittest.TestCase and THEME: every page of every wizard fits in THEME with 10 % wider fonts
    (and normal fonts where SCALES says so) """
    THEME = 'default'
    SCALES = (1.1,)

    def test_every_page_fits(self):
        import os
        import unittest
        if not display_ok():
            raise unittest.SkipTest('no display (use xvfb-run)')
        for scale in self.SCALES:
            rows = measure(self.THEME, scale)
            self.assertEqual(rows, [], f'{self.THEME} x{scale}: {len(rows)} pages do not fit:\n' + '\n'.join(rows[:40]))
