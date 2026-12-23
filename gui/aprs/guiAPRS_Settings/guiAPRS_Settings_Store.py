"""
    PoPT - APRS settings, page "Retention" (gap audit R43, KOORDINATION>APRS-40): keys that could only be set by
    import.

    - repeats of own messages without an ack: 'aprs_msg_retry_first' (s), '_cap' (longest wait, s), '_max' (tries)
    - kept messages / bulletins: 'aprs_msg_keep_days', 'aprs_msg_max', 'aprs_bln_keep_days' (0 = no limit)
    - beacon tracer: 'be_tracer_runs_max', 'be_tracer_keep_days', 'be_tracer_ways_max'

    Factory values stay as they are: a key is only written when the value differs from what is used now, so the
    sending behaviour only changes when the sysop changes a repeat field. Messages read their keys at every try
    and prune; the tracer gets its new limits at once (APRSmain.set_tracer_limits), no reinit (that would also
    restart the beacon timer). Invalid input: warning, the old value stays.
"""
import tkinter as tk
from tkinter import messagebox, ttk

from ax25aprs.aprs_msg_store import (BLN_KEEP_DAYS_DEFAULT, MSG_KEEP_DAYS_DEFAULT, MSG_MAX_DEFAULT,
                                     RETRY_CAP_DEFAULT, RETRY_FIRST_DEFAULT, RETRY_MAX_DEFAULT,
                                     retry_params, store_limits)
from ax25aprs.aprs_tracer_model import (DAYS_RANGE, RUNS_RANGE, TRACER_DAYS, TRACER_RUNS_MAX, TRACER_WAYS_MAX,
                                        WAYS_RANGE, tracer_limits)
from cfg.logger_config import logger
from fnc.str_fnc import get_strTab
from cfg.popt_config import POPT_CFG
from gui.gui_classes.guiCL_tooltip import Tooltip

RETRY_FIRST_RANGE = (5, 600)
RETRY_CAP_RANGE = (5, 3600)
RETRY_MAX_RANGE = (1, 20)
MSG_KEEP_DAYS_RANGE = (0, 3650)
MSG_MAX_RANGE = (0, 100000)
BLN_KEEP_DAYS_RANGE = (0, 365)

# key, string key, range, factory value, spinbox step
RETRY_FIELDS = (
    ('aprs_msg_retry_first', 'aprs_st_retry_first', RETRY_FIRST_RANGE, RETRY_FIRST_DEFAULT, 5),
    ('aprs_msg_retry_cap', 'aprs_st_retry_cap', RETRY_CAP_RANGE, RETRY_CAP_DEFAULT, 30),
    ('aprs_msg_retry_max', 'aprs_st_retry_max', RETRY_MAX_RANGE, RETRY_MAX_DEFAULT, 1),
)
KEEP_FIELDS = (
    ('aprs_msg_keep_days', 'aprs_st_msg_days', MSG_KEEP_DAYS_RANGE, MSG_KEEP_DAYS_DEFAULT, 1),
    ('aprs_msg_max', 'aprs_st_msg_max', MSG_MAX_RANGE, MSG_MAX_DEFAULT, 100),
    ('aprs_bln_keep_days', 'aprs_st_bln_days', BLN_KEEP_DAYS_RANGE, BLN_KEEP_DAYS_DEFAULT, 1),
)
TRACER_FIELDS = (
    ('be_tracer_runs_max', 'aprs_st_tr_runs', RUNS_RANGE, TRACER_RUNS_MAX, 10),
    ('be_tracer_keep_days', 'aprs_st_tr_days', DAYS_RANGE, TRACER_DAYS, 1),
    ('be_tracer_ways_max', 'aprs_st_tr_ways', WAYS_RANGE, TRACER_WAYS_MAX, 10),
)
ALL_FIELDS = RETRY_FIELDS + KEEP_FIELDS + TRACER_FIELDS


def used_values(aprs_cfg: dict) -> dict:
    """ the values in use now (as the APRS code reads them), factory value for a missing key """
    first, cap, tries = retry_params(aprs_cfg)
    days, max_n, bln = store_limits(aprs_cfg)
    runs, tr_days, ways = tracer_limits(aprs_cfg)
    return {'aprs_msg_retry_first': first, 'aprs_msg_retry_cap': cap, 'aprs_msg_retry_max': tries,
            'aprs_msg_keep_days': days, 'aprs_msg_max': max_n, 'aprs_bln_keep_days': bln,
            'be_tracer_runs_max': runs, 'be_tracer_keep_days': tr_days, 'be_tracer_ways_max': ways}


class APRSstoreSettings(ttk.Frame):
    def __init__(self, tabctl, root_win):
        ttk.Frame.__init__(self, tabctl)
        self._root_win = root_win
        self._lang = POPT_CFG.get_guiCFG_language()
        used = used_values(self._root_win.get_aprs_cfg())
        self.vars = {key: tk.StringVar(self, value=str(used[key])) for key, *_rest in ALL_FIELDS}

        for title, tip, fields, pady in (('aprs_st_retry', 'aprs_st_retry_tip', RETRY_FIELDS, (10, 5)),
                                         ('aprs_st_keep', 'aprs_st_zero_tip', KEEP_FIELDS, 5),
                                         ('aprs_st_tracer', '', TRACER_FIELDS, (5, 10))):
            frame = ttk.LabelFrame(self, text=self._s(title))
            frame.pack(fill='x', padx=10, pady=pady)
            for row, (key, label_key, rng, _default, step) in enumerate(fields):
                label = ttk.Label(frame, text=self._s(label_key))
                label.grid(row=row, column=0, sticky='w', padx=5, pady=3)
                spin = ttk.Spinbox(frame, from_=rng[0], to=rng[1], increment=step, width=8,
                                   textvariable=self.vars[key])
                spin.grid(row=row, column=1, sticky='w', padx=5, pady=3)
                ttk.Label(frame, text=f'{rng[0]} - {rng[1]}').grid(row=row, column=2, sticky='w', padx=5)
                if tip:
                    for widget in (label, spin):
                        Tooltip(widget, text=self._s(tip))

    def _s(self, key: str) -> str:
        return get_strTab(key, self._lang)

    def _warn(self, key: str, value):
        logger.warning(f"APRS settings retention: {key}: {value!r}")
        messagebox.showwarning(get_strTab('aprs_set_err_title', self._lang), self._s(key).format(value), parent=self)

    def save_config(self) -> bool:
        """ always False: no reinit (see above); the main window writes the config when it changed """
        aprs_cfg = self._root_win.get_aprs_cfg()
        used = used_values(aprs_cfg)
        new = {}
        for key, _label, rng, _default, _step in ALL_FIELDS:
            text = self.vars[key].get().strip()
            if text.isdigit() and rng[0] <= int(text) <= rng[1]:
                new[key] = int(text)
            else:
                self._warn('aprs_ms_err_number', text)
                new[key] = used[key]
                self.vars[key].set(str(used[key]))
        if new['aprs_msg_retry_cap'] < new['aprs_msg_retry_first']:
            self._warn('aprs_st_err_cap', new['aprs_msg_retry_cap'])
            for key in ('aprs_msg_retry_first', 'aprs_msg_retry_cap'):
                new[key] = used[key]
                self.vars[key].set(str(used[key]))
        for key, value in new.items():
            if used.get(key) != value:
                aprs_cfg[key] = value
        limits = tuple(new[key] for key, *_rest in TRACER_FIELDS)
        if limits != tuple(used[key] for key, *_rest in TRACER_FIELDS):
            self._apply_tracer(limits)
        return False

    def _apply_tracer(self, limits):
        try:
            aprs_main = self._root_win.get_AIS_mainGUI()
        except Exception as ex:     # noqa: BLE001 - APRS not built: the limits come with the next start
            logger.warning(f"APRS settings retention: tracer limits not applied now: {ex!r}")
            return
        setter = getattr(aprs_main, 'set_tracer_limits', None)
        if callable(setter):
            setter(*limits)
