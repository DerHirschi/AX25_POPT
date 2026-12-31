"""
TESTWACHE-206 F (DEV-GUI, KOORDINATION>GUI-334): the QSO window as a Tk picture - the instance U of the order matrix
with its real local main window, and a real remote GUI on U's GUI listener. Both speak the JSON lines of
tests/tw_order/agent.py (one command a line, one answer a line); the harness starts this file in place of agent.py
for U (harness.AGENT), the remote GUI is a process of its own (test_tw_order_qso_tk.RemoteTk).

    python3 agent_tk.py SRC setup SPEC.json     as agent.py (fresh data/ from the spec)
    python3 agent_tk.py SRC run SPEC.json       the core with its local main window (PoPTCore(gui_app=True))
    python3 agent_tk.py SRC remote PORT         the remote GUI (remote_start.run_remote), admin test login

Every command runs in the Tk thread (a queue the window empties every QUEUE_MS) - as a click or a typed line of the
user would. Besides the commands of agent.py ('run' only):
    {"op": "tk_show", "ch"}     the window shows channel ch (switch_channel, as a click on its button)
    {"op": "tk_qso", "ch"}      the picture of the QSO window: {"ch", "lines": [[text, [tags]]], "colours", "btn"}
'remote' knows tk_show, tk_qso and quit only. AXIP on 127.0.0.1 only, invented MD calls, test logins only.
"""
import json
import os
import queue
import sys
import threading
import time

QUEUE_MS = 20
SKIP_TAGS = ('sel',)


def _reply_channel():
    """ the answers go to the original stdout; everything PoPT prints goes to stderr """
    fd = os.dup(1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr

    def reply(obj):
        os.write(fd, (json.dumps(obj, default=str) + '\n').encode())
    return reply


def qso_image(gui, ch=None) -> dict:
    """ what the QSO window shows: every line with the tags on it (TX-<call>, RX-<call>, SYS-MSG, ANSI ...), the
    colours of the TX / RX / SYS tags and the text of the channel's button """
    txt = gui.qso_frame._qso_txt
    last = int(str(txt.index('end-1c')).split('.')[0])
    per = [set() for _ in range(last + 1)]
    names = [str(n) for n in txt.tag_names() if str(n) not in SKIP_TAGS]
    for name in names:
        ranges = txt.tag_ranges(name)
        for a, b in zip(ranges[0::2], ranges[1::2]):
            la, _ca = (int(x) for x in str(a).split('.'))
            lb, cb = (int(x) for x in str(b).split('.'))
            if cb == 0 and lb > la:
                lb -= 1                 # a range up to the start of a line does not touch that line
            for line in range(la, min(lb, last) + 1):
                per[line].add(name)
    lines = [[txt.get(f'{i}.0', f'{i}.end'), sorted(per[i])] for i in range(1, last + 1)]
    colours = {n: [str(txt.tag_cget(n, 'foreground')), str(txt.tag_cget(n, 'background'))]
               for n in names if n.startswith(('TX-', 'RX-', 'SYS-'))}
    ch = int(gui.channel_index if ch is None else ch)
    frame = getattr(gui, 'chBtn_frame', None)
    btn = full = tip = ''
    try:
        btn = str(frame._con_btn_dict[ch][1].get())        # what the button shows (a long call cut with '…')
        full = str(frame._full_text.get(ch, ''))            # the whole text (the tooltip names it when cut)
        tip = str(frame._tip_text(ch))
    except (AttributeError, KeyError, IndexError):
        pass
    row = None
    try:
        from gui.guiMain.ui_access import snapshot
        rows = {int(k): v for k, v in (snapshot(gui, 'channels') or {}).items()}
        row = (rows.get(ch) or {}).get('to_call')          # what the window's snapshot says (not compared)
    except Exception as ex:     # noqa: BLE001 - a hint only
        row = 'snapshot: %r' % ex
    return {'ch': int(gui.channel_index), 'lines': lines, 'colours': colours, 'btn': btn, 'btn_full': full,
            'btn_tip': tip, 'snap_to_call': row}


class TkBridge:
    """ commands from stdin (a reader thread) into the Tk thread; handle(cmd) -> answer runs there """

    def __init__(self, gui, handle, reply):
        self.gui, self.handle, self.reply = gui, handle, reply
        self.inbox = queue.Queue()

    def start(self):
        threading.Thread(target=self._read, daemon=True).start()
        self._poll()

    def _read(self):
        for line in sys.stdin:
            line = line.strip()
            if line:
                self.inbox.put(line)
        self.inbox.put(json.dumps({'op': 'quit'}))

    def _poll(self):
        while True:
            try:
                line = self.inbox.get_nowait()
            except queue.Empty:
                break
            try:
                ans = self.handle(json.loads(line))
            except Exception as ex:     # noqa: BLE001 - into the answer
                ans = {'err': '%s: %s' % (type(ex).__name__, ex)}
            if ans.get('quit'):
                self.reply({'quit': True})
                os._exit(0)
            self.reply(ans)
        self.gui.main_win.after(QUEUE_MS, self._poll)


def _tk_ops(gui_box):
    def show(_agent, cmd):
        gui = gui_box[0]
        ch = int(cmd['ch'])
        if gui.channel_index != ch:
            gui.switch_channel(ch)
        return {'ok': True, 'ch': int(gui.channel_index)}

    def picture(_agent, cmd):
        gui = gui_box[0]
        gui.main_win.update_idletasks()
        return qso_image(gui, cmd.get('ch'))
    def onward(agent, cmd):
        """ the onward connect detection of a connection (fwd_connect state): to tell a test of the window from one
        of the core """
        c = agent.find(cmd)
        st = getattr(c, '_fwd_connect', None)
        return {'dest': str(c.to_call_str), 'incoming': bool(c.is_incoming_conn),
                'unproven': bool(getattr(c, 'call_unproven', False)),
                'pipe': getattr(c, 'pipe', None) is not None, 'app_bind': c.__dict__.get('app_bind') is not None,
                'fwd': None if st is None else {'expect': st.expect, 'hops': st.hops, 'tx_tail': st.tx_tail,
                                                'tx_broken': st.tx_broken, 'rx_buf': st.rx_buf,
                                                'rx_broken': st.rx_broken, 'mon_carry': st.rx_mon_carry}}
    return {'tk_show': show, 'tk_qso': picture, 'tk_onward': onward}


def _on_first_mainloop(gui_box, then):
    """ then() once, when the window's mainloop runs (the window is built, the core tasker turns) """
    import tkinter as tk
    orig = tk.Tk.mainloop

    def mainloop(self, n=0):
        if gui_box and not getattr(self, '_tw_tk_started', False):
            self._tw_tk_started = True
            gui_box[0].main_win.after(200, then)
        orig(self, n)
    tk.Tk.mainloop = mainloop


def run_local(spec):
    """ U with its local main window: the agent's commands plus tk_show / tk_qso, all in the Tk thread """
    from tw_order import agent as A
    reply = _reply_channel()
    import cli  # noqa: F401  (import order)
    from cfg.cfg_fnc import init_dir_struct
    init_dir_struct()
    A._guard_loopback()
    rx = A.Rx()
    rx.install()
    from core.popt_core import PoPTCore
    core = PoPTCore(gui_app=True)
    agent = A.Agent(spec, rx)
    gui_box = []
    agent.extra.update(_tk_ops(gui_box))

    def started():
        # agent.start waits for the ports (the GUI's tasker opens them): not in the Tk thread
        def boot():
            try:
                agent.start(core)
            except Exception as ex:     # noqa: BLE001 - said to the test
                reply({'err': 'start: %s: %s' % (type(ex).__name__, ex)})
                return
            gui_box[0].main_win.after(0, lambda: (TkBridge(gui_box[0], agent.handle, reply).start(),
                                                  reply({'ready': True})))
        threading.Thread(target=boot, daemon=True).start()
    _on_first_mainloop(gui_box, started)
    from gui.guiMain.guiMain import PoPT_GUI_Main

    class Probe(PoPT_GUI_Main):
        def __init__(self, *a, **kw):
            gui_box.append(self)
            super().__init__(*a, **kw)
    try:
        Probe(core)
    finally:
        reply({'quit': True})
        os._exit(0)


def run_remote(port: int):
    """ the real remote GUI on U's GUI listener (admin test login) - tk_show / tk_qso / quit """
    from tw_order.accounts import ADMIN, PW
    reply = _reply_channel()
    from cfg.logger_config import setup_logging
    setup_logging('remote')
    from cfg.cfg_fnc import init_dir_struct
    init_dir_struct()
    from gui.remote_connect import remote_start as rs
    client = rs.net_factory()('127.0.0.1', int(port), tls=False)
    got = []
    client.login_async(ADMIN, PW, lambda ok, error, info: got.append((ok, error, info)))
    end = time.monotonic() + 30
    while time.monotonic() < end and not (got and client.state == 'connected'):
        client.poll()
        time.sleep(0.02)
    if not (got and got[0][0]):
        reply({'err': 'remote login failed: %s' % (got,)})
        os._exit(1)
    profile = {'host': '127.0.0.1', 'port': int(port), 'tls': False, 'call': ADMIN}
    gui_box = []
    ops = _tk_ops(gui_box)

    def handle(cmd):
        op = cmd.get('op')
        if op == 'quit':
            return {'quit': True}
        if op in ops:
            return ops[op](None, cmd)
        return {'err': 'unknown op %s' % op}

    def started():
        TkBridge(gui_box[0], handle, reply).start()
        reply({'ready': True})
    _on_first_mainloop(gui_box, started)
    from gui.guiMain.guiMain import PoPT_GUI_Main

    class Probe(PoPT_GUI_Main):
        def __init__(self, *a, **kw):
            gui_box.append(self)
            super().__init__(*a, **kw)
    try:
        rs.run_remote(got=(client, got[0][2], profile), window=Probe)
    finally:
        reply({'quit': True})
        os._exit(0)


if __name__ == '__main__':
    _src = os.path.abspath(sys.argv[1])
    for _path in (os.path.join(_src, 'tests'), _src):
        if _path not in sys.path:
            sys.path.insert(0, _path)
    if sys.argv[2] == 'remote':
        run_remote(int(sys.argv[3]))
    else:
        with open(sys.argv[3] if len(sys.argv) > 3 else 'tw_spec.json') as _fh:
            _spec = json.load(_fh)
        if sys.argv[2] == 'setup':
            from tw_order import agent as _A
            _A.setup(_spec)
        else:
            run_local(_spec)
