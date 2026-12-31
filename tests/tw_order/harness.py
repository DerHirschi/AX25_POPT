"""
TESTWACHE-206 (order matrix, black box): two or three headless PoPT instances (tests/tw_order/agent.py) over AXIP
on 127.0.0.1, every line through a UDP relay (tests/tw_order/relay.py: delay, jitter, dead line). Calls MD<n>xxx,
ports 0 (free ports), test logins only.

    U  MD1USR  the user (no CLI) and MD1TGT (node CLI: the L2 target behind Z); GUI listener for the remote reader
    N  MD2NOD  node NOD2 (C-, bye-, unknown-command text), routing, N+ link to Z
    Z  MD3ZZZ  node ZZZ3 + MD3BOX (BOX CLI), routing, N+ link to N, MD1TGT as an L link (downlink target)

The three places of the order:
    stream     what U's connection received, in order (agent 'rx': copy at AX25Conn._process_recv_data)
    QSO local  the ui_port query 'qso' of U's channel (LocalClient, what the Tk window reads)
    QSO remote the same query over the network (NetClient of this test process, admin test login)
and the raw line (relay.i_payloads) as the control of the stream.
"""
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
AGENT = os.path.join(HERE, 'agent.py')
LOG_DIR = os.environ.get('TW_ORDER_LOGS') or ''

USER, TGT = 'MD1USR', 'MD1TGT'
NODE, NODE_ALIAS = 'MD2NOD', 'NOD2'
ZNODE, ZNODE_ALIAS, ZBOX, ZBOX_ALIAS = 'MD3ZZZ', 'ZZZ3', 'MD3BOX', 'BOX3'
ZPLAIN = 'MD3USX'           # a station of Z that is no node (not announced): 'C MD3USX' at N is a plain L2 connect
TGT_ALIAS = 'TGT1'
CTEXT = {NODE: 'CTX-N line one\rCTX-N line two', ZNODE: 'CTX-Z hello from ZZZ3', TGT: 'CTX-T target here',
         ZBOX: 'CTX-B box greeting', ZPLAIN: 'CTX-X plain station'}
BTEXT = {NODE: 'BYE-N 73', ZNODE: 'BYE-Z 73', TGT: 'BYE-T 73', ZBOX: 'BYE-B 73', ZPLAIN: 'BYE-X 73'}
REGIO = '#TST.DEU.EU'

from tests.tw_order.forms import FORMS, form_port  # noqa: E402,F401  (the forms of the line)
UTEXT = ''          # no .utx: the node answers an unknown command with ' # <invalid command>' (TNN)


def free_udp() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(('127.0.0.1', 0))
    port = s.getsockname()[1]
    s.close()
    return port


class Inst:
    """ one agent process; work folder below base (removed with it) """

    def __init__(self, base, name, spec):
        self.name, self.spec = name, spec
        self.work = os.path.join(base, name)
        os.makedirs(os.path.join(self.work, 'data'), exist_ok=True)
        for sub in ('help', 'image'):           # only the versioned data/ folders
            src = os.path.join(ROOT, 'data', sub)
            if os.path.isdir(src):
                shutil.copytree(src, os.path.join(self.work, 'data', sub))
        self.log_path = os.path.join(self.work, 'agent.log')
        self.proc = None

    def start(self, budget=60.0):
        with open(os.path.join(self.work, 'tw_spec.json'), 'w') as fh:
            json.dump(self.spec, fh)
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
        log = open(self.log_path, 'a')
        r = subprocess.run([sys.executable, AGENT, ROOT, 'setup', 'tw_spec.json'], cwd=self.work, env=env,
                           stdout=log, stderr=subprocess.STDOUT, timeout=120)
        if r.returncode:
            raise RuntimeError(f'{self.name}: setup rc {r.returncode}\n{self.log()[-3000:]}')
        self.proc = subprocess.Popen([sys.executable, AGENT, ROOT, 'run', 'tw_spec.json'], cwd=self.work, env=env,
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, text=True,
                                     bufsize=1)
        got = self._read(budget)
        if not got.get('ready'):
            raise RuntimeError(f'{self.name}: not ready {got}\n{self.log()[-3000:]}')

    def _read(self, budget):
        import select
        end = time.monotonic() + budget
        while time.monotonic() < end:
            if self.proc.poll() is not None:
                return {'err': f'ended rc {self.proc.returncode}'}
            ready, _w, _x = select.select([self.proc.stdout], [], [], 0.2)
            if ready:
                line = self.proc.stdout.readline()
                if line.strip():
                    try:
                        return json.loads(line)
                    except ValueError:
                        return {'err': f'said {line[:200]!r}'}
        return {'err': 'no answer'}

    def cmd(self, op, budget=30.0, **args):
        self.proc.stdin.write(json.dumps(dict(args, op=op)) + '\n')
        self.proc.stdin.flush()
        return self._read(budget)

    def stop(self):
        if self.proc is None:
            return
        if self.proc.poll() is None:
            try:
                self.cmd('quit', budget=20)
                self.proc.wait(20)
            except Exception:       # noqa: BLE001
                pass
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait(10)

    def log(self):
        try:
            with open(self.log_path, errors='replace') as fh:
                return fh.read()
        except OSError:
            return ''


class Net:
    """ the three instances and the relay; with_z False: U and N only """

    def __init__(self, form='mock', with_z=True, users=(USER,), n2=5, node_auto=None, gui=True, gui_line_s=0.0,
                 ctext_mul=1, port_extra=None):
        from tests.tw_order.relay import Relay
        self.form = form
        f = FORMS[form]
        port = dict(f['port'])
        port.update(port_extra or {})          # e.g. the T2 trap: a fast baud rate, T1 short enough to run out
        self.base = tempfile.mkdtemp(prefix='tw_order_')
        # load form: C-texts ctext_mul times as long (numbered copies; the last line stays the marked one)
        CT = {c: '\r'.join([f'{t} copy {i:02d}' for i in range(ctext_mul - 1)] + [t]) for c, t in CTEXT.items()}
        self.relay = Relay(f['delay'], f['jitter'])
        self.with_z = with_z
        udp = {k: free_udp() for k in ('U', 'N', 'Z')}
        self.udp = udp
        u_n, n_u = self.relay.pair('U', udp['U'], 'N', udp['N'])     # U's address of N, N's address of U
        self.u_n, self.n_u = u_n, n_u
        peers_u = {NODE: u_n}
        peers_n = {c: n_u for c in users}            # not MD1TGT: N reaches it only through Z (downlink)
        peers_z = {}
        n_routing = dict(node_call=NODE, alias=NODE_ALIAS, links=[], local=[])
        if node_auto:
            n_routing['auto'] = node_auto
        if with_z:
            u_z, z_u = self.relay.pair('U', udp['U'], 'Z', udp['Z'])
            n_z, z_n = self.relay.pair('N', udp['N'], 'Z', udp['Z'])
            self.u_z, self.z_u, self.n_z, self.z_n = u_z, z_u, n_z, z_n
            peers_u.update({ZNODE: u_z, ZBOX: u_z})
            peers_n.update({ZNODE: n_z, ZBOX: n_z, ZPLAIN: n_z})
            peers_z.update({NODE: z_n, TGT: z_u})
            peers_z.update({c: z_u for c in users})
            n_routing['links'].append(dict(call=ZNODE, alias=ZNODE_ALIAS, typ='N+', udp=n_z))
        stations_u = [dict(call=c, cli='NO-CLI') for c in users]
        stations_u.append(dict(call=TGT, cli='NODE', texts={'ctx': CT[TGT], 'btx': BTEXT[TGT]}))
        self.u = Inst(self.base, 'U', dict(stations=stations_u, udp=udp['U'], peers=peers_u, gui=gui, n2=n2,
                                           port=port))
        self.n = Inst(self.base, 'N', dict(stations=[dict(call=NODE, cli='NODE', texts={'ctx': CT[NODE],
                                                                                         'btx': BTEXT[NODE]})],
                                           udp=udp['N'], peers=peers_n, routing=n_routing, n2=n2, port=port))
        self.insts = [self.u, self.n]
        if with_z:
            self.z = Inst(self.base, 'Z', dict(
                stations=[dict(call=ZNODE, cli='NODE', texts={'ctx': CT[ZNODE], 'btx': BTEXT[ZNODE]}),
                          dict(call=ZBOX, cli='BOX', texts={'ctx': CT[ZBOX], 'btx': BTEXT[ZBOX]}),
                          dict(call=ZPLAIN, cli='NODE', texts={'ctx': CT[ZPLAIN], 'btx': BTEXT[ZPLAIN]})],
                udp=udp['Z'], peers=peers_z, n2=n2, port=port, known=list(users),
                bbs=dict(user=ZBOX, regio=REGIO, sysop=ZNODE, enable_fwd=False, auto_conn=False),
                routing=dict(node_call=ZNODE, alias=ZNODE_ALIAS,
                             links=[dict(call=NODE, alias=NODE_ALIAS, typ='N+', udp=z_n),
                                    dict(call=TGT, alias=TGT_ALIAS, typ='L', udp=z_u)],
                             local=[(ZBOX, ZBOX_ALIAS)])))
            self.insts.append(self.z)
        self.gui_line_s = gui_line_s
        if gui_line_s:
            os.environ['TW_GUI_LINE_S'] = str(gui_line_s)
        self.remote = None

    def start(self):
        for i in self.insts:
            i.start()
        os.environ.pop('TW_GUI_LINE_S', None)

    def wait_routes(self, budget=90.0):
        """ N knows ZZZ3 and BOX3 (and TGT behind them) and Z knows NOD2: the N+ link stands """
        end = time.monotonic() + budget
        n = z = {}
        while time.monotonic() < end:
            n = self.n.cmd('routing')
            z = self.z.cmd('routing')
            nodes = n.get('nodes') or []
            # the box behind Z too (its own NET/ROM entry, a later broadcast): a way to BOX3 may run first
            if ZNODE in nodes and (not self.with_z or ZBOX in nodes) and NODE in (z.get('nodes') or []) and \
                    ZNODE in (n.get('links_up') or []):
                return n, z
            time.sleep(1.0)
        raise AssertionError(f'routes not up: N {n} Z {z}')

    def remote_client(self):
        """ NetClient of this process to U's GUI listener (admin test login) """
        if self.remote is None:
            from core.ui_port.net.client import NetClient
            from tests.tw_order.accounts import ADMIN, PW
            port = self.u.cmd('gui_port')['port']
            client = NetClient('127.0.0.1', int(port), tls=False)
            got = []
            client.login_async(ADMIN, PW, lambda ok, error, info: got.append((ok, error, info)))
            end = time.monotonic() + 30
            while time.monotonic() < end and not (got and client.state == 'connected'):
                client.poll()
                time.sleep(0.02)
            assert got and got[0][0], f'remote login failed: {got}'
            self.remote = client
        return self.remote

    def close(self, keep_logs_as=''):
        if self.remote is not None:
            try:
                self.remote.close()
            except Exception:       # noqa: BLE001
                pass
        for i in self.insts:
            i.stop()
        self.relay.close()
        if keep_logs_as and LOG_DIR:
            os.makedirs(LOG_DIR, exist_ok=True)
            for i in self.insts:
                shutil.copy(i.log_path, os.path.join(LOG_DIR, f'{keep_logs_as}_{i.name}.log'))
        shutil.rmtree(self.base, ignore_errors=True)

    # ---------------------------------------------------------------- the three places
    def stream(self, uid, since=0):
        got = self.u.cmd('rx', since=since)
        return b''.join(bytes.fromhex(item[5]) for item in got.get('rx', []) if item[2] == uid)

    def qso_local(self, ch):
        return qso_text(self.u.cmd('qso', ch=ch, since=0)['qso'])

    def qso_remote(self, ch):
        res = self.remote_client().query('qso', ch_id=int(ch), since=0)
        return qso_text(res)

    def conn(self, inst, peer, own=None, budget=30.0, state=5):
        end = time.monotonic() + budget
        last = None
        while time.monotonic() < end:
            last = inst.cmd('conns')['conns']
            for c in last:
                if c['dest'] == peer and (own is None or c['own'] == own) and (state is None or c['state'] == state):
                    return c
            time.sleep(0.1)
        return None


def qso_text(res):
    """ [(dir, text)] of a qso answer (RX/TX decoded as the window does, SYS as text) """
    out = []
    for e in (res or {}).get('entries', []):
        if 'raw' in e:
            out.append((e.get('dir'), bytes.fromhex(e['raw']).decode(e.get('enc') or 'UTF-8', 'ignore')))
        else:
            out.append((e.get('dir'), str(e.get('text', ''))))
    return out


def qso_flat(entries, dirs=('RX', 'SYS')):
    """ one string of the QSO (RX text as is, a SYS entry as its own line '\\x01SYS:<text>\\r') """
    s = ''
    for d, t in entries:
        if d not in dirs:
            continue
        if d == 'SYS':
            s += '\x01SYS:' + t.strip('\r\n') + '\r'
        else:
            s += t
    return s


def wait_for(fn, budget=30.0, step=0.2):
    end = time.monotonic() + budget
    last = None
    while time.monotonic() < end:
        last = fn()
        if last:
            return last
        time.sleep(step)
    return last


PROMPT_RE = re.compile(r'[A-Z0-9:-]+ \(\d\d:\d\d:\d\d\)>')


def order_check(text: str, marks, forbid_twice=()):
    """ the marks (plain substrings or compiled regexes) in this order, each found once in turn; returns
    (ok, positions, why) """
    pos, at = [], 0
    for m in marks:
        if hasattr(m, 'search'):
            hit = m.search(text, at)
            if not hit:
                return False, pos, f'missing after {at}: {m.pattern!r}'
            pos.append(hit.start())
            at = hit.end()
        else:
            i = text.find(m, at)
            if i < 0:
                before = text.find(m)
                why = f'missing after {at}: {m!r}' + (f' (found earlier at {before})' if before >= 0 else '')
                return False, pos, why
            pos.append(i)
            at = i + len(m)
    for m in forbid_twice:
        if text.count(m) > 1:
            return False, pos, f'twice: {m!r} ({text.count(m)}x)'
    return True, pos, ''
