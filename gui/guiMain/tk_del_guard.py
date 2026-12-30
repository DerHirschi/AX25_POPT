"""KOORDINATION (user, live v.100 30.12.): the core stood still for 15 minutes after "close GUI only".

After "close GUI only" (R81) the core runs on without a Tk main loop; tk_gc.release() switches the automatic GC on
again. Tk objects of the closed window that a core structure still held (callbacks, subscriptions) were let go
later in a core thread - by the cyclic GC or by reference counting. Their __del__ (tkinter.Variable, Image, Font)
calls Tcl: from a thread that is not the Tk thread, Tkinter waits about 1 s for a main loop each time and then
raises - hundreds of variables of a main window, minutes of a core standing still (stack ui_snapshots.refresh ->
plain(), any allocation there). With a main loop running and the Tk thread waiting for the core: a deadlock.

install(tkapp) (in the Tk thread, by MainThreadGC.install) wraps those __del__ once: the original runs only in the
Tk thread; in any other thread nothing is called (the Tcl variable / image / font stays: the interpreter is gone
with the window anyway, or it is freed by the Tk thread's next collection). The interpreter objects of every GUI
start are kept for the process: one freed last in a core thread would delete the Tcl interpreter there ('Tcl_
AsyncDelete: async handler deleted by the wrong thread' aborts the process). A GUI opened again in the same
process ([G] at the console prompt) installs its thread again. DEV-Core's wish (CORE>GUI-57): while the GUI runs,
what another thread left out is done by the Tk thread in its next tasker round (drain(), from tk_gc.tick) - the
Tcl variables of a long run do not grow; after the GUI ended (stop(), from tk_gc.release) it is dropped.
Python >= 3.8.
"""
import collections
import threading
import tkinter
import tkinter.font

_TK_THREAD = [None]          # the thread of the running (or last) Tk GUI
_APP = [None]                # its interpreter: drain() runs only what belongs to it (CORE>GUI-59 SOLL)
_KEPT = []                   # the tkapp objects of every GUI start: never deleted in another thread
_WRAPPED = {}                # class -> the original __del__
SKIPPED = [0]                # __del__ calls left out in another thread (tests, diagnosis)
_LIVE = [False]              # a Tk GUI runs: what was left out waits for drain() in the Tk thread
LATER_MAX = 10000            # left out at most this many (a thread freeing Tk objects without end)
_LATER = collections.deque(maxlen=LATER_MAX)


def _variable_later(var):
    return 'var', var._tk, var._name, tuple(var._tclCommands or ())


def _image_later(img):
    return 'image', img.tk, img.name, ()


def _font_later(font):
    return 'font', font._tk, font.name if font.delete_font else '', ()


def _guard(original, later):
    def __del__(self):
        try:
            other = threading.current_thread() is not _TK_THREAD[0]
        except Exception:   # noqa: BLE001 - the interpreter is ending (threading gone): nothing to do
            return
        if other:
            SKIPPED[0] += 1
            if _LIVE[0]:
                try:
                    _LATER.append(later(self))      # plain names and the interpreter, never self
                except Exception:   # noqa: BLE001 - a half-built object: nothing to delete in Tcl
                    pass
            return                      # never Tcl from a core / port thread
        original(self)
    __del__.__wrapped__ = original
    return __del__


def drain() -> int:
    """ in the Tk thread (tk_gc.tick): what other threads left out, deleted in Tcl now; -> how many """
    if threading.current_thread() is not _TK_THREAD[0]:
        return 0
    done = 0
    while _LATER:
        kind, app, name, cmds = _LATER.popleft()
        if app is not _APP[0]:
            continue                    # an earlier interpreter (maybe of another thread): a call would wait 1 s
        try:
            if kind == 'var':
                if app.getboolean(app.call('info', 'exists', name)):
                    app.globalunsetvar(name)
                for cmd in cmds:
                    app.deletecommand(cmd)
            elif kind == 'image' and name:
                app.call('image', 'delete', name)
            elif kind == 'font' and name:
                app.call('font', 'delete', name)
        except Exception:   # noqa: BLE001 - deleted meanwhile, or the interpreter is gone: nothing left to do
            pass
        done += 1
    return done


def stop():
    """ the GUI ended (tk_gc.release, in the Tk thread): its interpreter goes - nothing waits for it any more.
        Not called (release() outside the Tk thread): _LATER stays bounded by LATER_MAX """
    if threading.current_thread() is _TK_THREAD[0]:
        drain()
    _LIVE[0] = False
    _LATER.clear()


def classes() -> tuple:
    """ the tkinter classes whose __del__ calls Tcl (PhotoImage, BitmapImage and the Variable kinds inherit) """
    return tkinter.Variable, tkinter.Image, tkinter.font.Font


def install(tkapp=None, thread=None) -> bool:
    """ in the Tk thread: that thread runs the __del__ of Tk objects from now on; tkapp (root.tk) is kept.
        False if the classes were wrapped already (the thread is updated all the same) """
    _TK_THREAD[0] = thread or threading.current_thread()
    _LIVE[0] = True
    _APP[0] = tkapp
    if tkapp is not None and not any(kept is tkapp for kept in _KEPT):
        _KEPT.append(tkapp)
    if _WRAPPED:
        return False
    for cls, later in zip(classes(), (_variable_later, _image_later, _font_later)):
        original = cls.__dict__['__del__']
        _WRAPPED[cls] = original
        cls.__del__ = _guard(original, later)
    return True


def installed() -> bool:
    return bool(_WRAPPED)
