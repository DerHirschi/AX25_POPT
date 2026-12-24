"""S1 U8b: test helpers for the Tk window's own UI event collector (gui/guiMain/ui_events_tk.TkUiCollector),
which replaced the core's Tk adapter. Tk-free: the collector only calls methods of the (fake) window."""
from core.ui_port.events import UiEvents
from gui.guiMain.ui_events_tk import TkUiCollector


def tk_subscribe(events, gui, name='tk'):
    """ the fake window hears the bus like the real one (subscribed in the calling thread) """
    return TkUiCollector(gui, events, name=name).sub


def tk_handler(gui):
    """ the collector's handler alone: handler(kind, fields) calls the window methods """
    col = TkUiCollector(gui, UiEvents())
    col.close()
    return col.handle


def attach_window(core, gui):
    """ like PoPT_GUI_Main: the window subscribes itself, then the core keeps that subscription """
    sub = tk_subscribe(core.ui_events, gui)
    try:
        gui.ui_event_sub = sub
    except AttributeError:
        pass
    core._keep_tk_sub(sub)
    return sub
