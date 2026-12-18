"""Right-click menu of a destination (Betrieb › Ziele, Netz › Netzübersicht): check the route
(one NRR), follow it in the route trace, connect to it (L4) from one of the own stations."""
import tkinter as tk


class NodeMenu:
    def __init__(self, master, window, get):
        self._win = window
        self._call = ''
        self.menu = tk.Menu(master, tearoff=0)
        self.menu.add_command(label=get('rt_btn_check_route'), command=lambda: self._win.check_route(self._call))
        self.menu.add_command(label=get('rt_btn_trace'),
                              command=lambda: self._win.show('network', 'trace', select=self._call))
        own = list(window.own_station_calls())
        if len(own) > 1:
            sub = tk.Menu(self.menu, tearoff=0)
            for station in own:
                sub.add_command(label=station, command=lambda c=station: self._win.l4_connect(c, self._call))
            self.menu.add_cascade(label=get('rt_btn_l4_connect'), menu=sub)
        else:
            self.menu.add_command(label=get('rt_btn_l4_connect'), state=tk.NORMAL if own else tk.DISABLED,
                                  command=lambda: self._win.l4_connect(own[0], self._call) if own else None)

    def popup(self, event, call: str):
        if not call:
            return
        self._call = call
        try:
            self.menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.menu.grab_release()
