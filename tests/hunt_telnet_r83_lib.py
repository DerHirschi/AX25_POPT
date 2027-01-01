"""
Helpers for the R83 Telnet port hunt (KOORDINATION>TESTWACHE-234, written blind against the fix of DEV-Core):
throw-away headless PoPT instances with a real Telnet port, and a raw socket Telnet client that plays the
option sequences of different clients and records everything the server sends.

Expectation (RFC 854/857/858, doc/protokolle/telnet_login.md, doc/protokolle/zeilenende.md):
    - after the login the server has ECHO off and has taken SGA back (unless the client asks for it again);
    - line ends CR, CR LF, LF CR, LF and CR NUL are one end each, CR CR is an empty line, also across segments;
    - BS/DEL (and IAC EC/EL) edit the line; no control character reaches a command; nothing comes back as echo;
    - every option change is answered once (no loop), unknown options are refused.

Only loopback, ports from 10093+300 (a block of 40 per module), calls MD<n>xxx, passwords made up for the test.
"""
import unittest
import glob
import os
import pickle
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time

from tests.e2e_pi_node import _install, _free_ports, MAIN, REPO

IAC, DONT, DO, WONT, WILL, SB, SE = 255, 254, 253, 252, 251, 250, 240
EC, EL = 247, 248
ECHO, SGA, TTYPE, NAWS, TSPEED, LINEMODE, NEW_ENVIRON = 1, 3, 24, 31, 32, 34, 39
NAMES = {WILL: 'WILL', WONT: 'WONT', DO: 'DO', DONT: 'DONT'}

PORT_LOW = 10093 + 300
START_WAIT_S = 90
STOP_WAIT_S = 60
WAIT_S = 15                 # one answer of the node; longer = the session hangs
QUIET_S = 1.5
TOOL_TIMEOUT_S = 120
# control bytes that must never come back to the client after the login (echo of ^M/^?/^H/ESC/^C/^D/NUL)
BAD_OUT = {0x00, 0x03, 0x04, 0x08, 0x1b, 0x7f}
PROMPT = rb'%s \(\d\d:\d\d:\d\d\)>'
CMD_RE = re.compile(r'>(\S+): (\S+) cmd=(\S*)')


def free_ports(count, block=0):
    """ loopback ports free for TCP+UDP. Each module has its own block of 40 from PORT_LOW, spread by pid:
    the modules run side by side on one test host (suite.sh), and the free check comes ~20 s before PoPT binds """
    return _free_ports(count, low=PORT_LOW + 40 * block + 5 * (os.getpid() % 8))


def iac(*codes) -> bytes:
    return bytes([IAC] + list(codes))


# ------------------------------------------------------------------------------------------------ instances
class Instance:
    """ one headless PoPT in its own temp folder, set up only with console tools """

    def __init__(self, call):
        self.call = call
        self.dir = tempfile.mkdtemp(prefix='popt_tnhunt_%s_' % call.lower())
        _install(self.dir)
        self.env = dict(os.environ, PYTHONPATH=REPO, PYTHONDONTWRITEBYTECODE='1', DISPLAY='')
        self.env.pop('POPT_NOGUI', None)
        self.proc = None
        self.log = None
        self.result = None

    def tool(self, *argv, stdin=None) -> str:
        res = subprocess.run([sys.executable, '-c', MAIN] + list(argv), cwd=self.dir, env=self.env, input=stdin,
                             stdin=None if stdin is not None else subprocess.DEVNULL, capture_output=True,
                             text=True, timeout=TOOL_TIMEOUT_S)
        if res.returncode != 0:
            raise AssertionError('%s %s: rc %s\n%s\n%s' % (self.call, argv[:2], res.returncode, res.stdout[-2000:],
                                                           res.stderr[-2000:]))
        return res.stdout

    def setup_node(self, axip_port, alias=None):
        self.tool('--setup', '--call', self.call, '--name', 'Test', '--locator', 'JO40AA', '--qth', 'Test',
                  '--lang', 'EN', '--cli', 'NODE', '--add-port', 'AXIP,127.0.0.1,%d,AXIP' % axip_port)
        if alias:
            self.tool('--node', 'on', '--node-alias', alias)

    def link(self, peer, peer_axip):
        self.tool('--node-link', 'add', '%s,0,I,127.0.0.1,%d' % (peer, peer_axip))

    def add_telnet(self, tcp_port, echo_off=True, guest_login=True):
        self.tool('--add-port', 'TELNET,127.0.0.1,%d' % tcp_port)
        # echo_off and guest_login have no console tool (--set-cfg refuses: "no settings field (schema)");
        # the port file is changed directly while PoPT is not running
        for name in glob.glob(os.path.join(self.dir, 'data', 'port*.popt')):
            with open(name, 'rb') as inp:
                cfg = pickle.load(inp)
            if cfg.get('parm_PortTyp') != 'TELNET':
                continue
            cfg['parm_telnet']['echo_off'] = bool(echo_off)
            cfg['parm_telnet']['guest_login'] = bool(guest_login)
            with open(name, 'wb') as out:
                pickle.dump(cfg, out)
            return
        raise AssertionError('no TELNET port file')

    def add_box(self, call, regio):
        """ box station (--cli BOX) with its region. Older PoPT (v.101) knows no --regio: then the BBS call and the
        region go straight into bbs_main of data/popt_cfg.popt (pickle), while PoPT is not running """
        try:
            self.tool('--add-station', call, '--cli', 'BOX', '--regio', regio, '--port', '0')
            return
        except AssertionError as ex:
            if '--regio' not in str(ex):
                raise
        self.tool('--add-station', call, '--cli', 'BOX', '--port', '0')
        name = os.path.join(self.dir, 'data', 'popt_cfg.popt')
        with open(name, 'rb') as inp:
            cfg = pickle.load(inp)
        bbs = dict(cfg.get('bbs_main') or {})
        if str(bbs.get('user', '') or '').strip().upper() in ('', 'NOCALL'):
            bbs['user'] = call
        bbs['regio'] = regio
        cfg['bbs_main'] = bbs
        with open(name, 'wb') as out:
            pickle.dump(cfg, out)

    def set_password(self, call, password):
        self.tool('--set-password', call, '--for', 'telnet', '--password-stdin', stdin=password + '\n')

    def start(self):
        self.log = open(os.path.join(self.dir, 'run.txt'), 'w+')
        self.proc = subprocess.Popen([sys.executable, '-c', MAIN, '--nogui'], cwd=self.dir, env=self.env,
                                     stdin=subprocess.DEVNULL, stdout=self.log, stderr=subprocess.STDOUT)

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def stop(self):
        """ SIGTERM, wait; -> (rc, output); only once """
        if self.result is None and self.proc is not None:
            if self.proc.poll() is None:
                self.proc.send_signal(signal.SIGTERM)
                try:
                    self.proc.wait(STOP_WAIT_S)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                    self.proc.wait(10)
            self.log.seek(0)
            self.result = (self.proc.returncode, self.log.read())
        return self.result

    def cleanup(self):
        if self.proc is not None and self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait(10)
        if self.log is not None:
            self.log.close()
        shutil.rmtree(self.dir, ignore_errors=True)

    def cmds(self, peer=None) -> list:
        """ commands of the command log (data/logs/cmd*.log): [cmd, ...] of peer (all if None), oldest first.
        The log masks every non-printable character as '?' """
        rows = []
        for name in sorted(glob.glob(os.path.join(self.dir, 'data', 'logs', 'cmd*.log'))):
            with open(name, encoding='utf-8', errors='replace') as inp:
                for line in inp:
                    m = CMD_RE.search(line)
                    if m and (peer is None or m.group(1) == peer):
                        rows.append(m.group(3))
        return rows

    def log_problems(self, text) -> list:
        """ lines of the run output (and of the PoPT log files) that must not be there """
        bad = []
        texts = [text]
        for name in glob.glob(os.path.join(self.dir, 'data', 'logs', 'popt*.log')):
            with open(name, encoding='utf-8', errors='replace') as inp:
                texts.append(inp.read())
        for part in texts:
            for line in part.splitlines():
                if 'Traceback' in line or ' ERROR ' in line or ' CRITICAL ' in line or \
                        (' WARNING ' in line and 'elnet' in line):
                    bad.append(line.strip()[:300])
        return sorted(set(bad))


def wait_port(tcp_port, instances):
    end = time.monotonic() + START_WAIT_S
    while True:
        for inst in instances:
            if not inst.alive():
                raise AssertionError('%s ended by itself:\n%s' % (inst.call, inst.stop()[1][-3000:]))
        try:
            socket.create_connection(('127.0.0.1', tcp_port), timeout=2).close()
            return
        except OSError:
            if time.monotonic() > end:
                raise AssertionError('Telnet port %d not open after %d s' % (tcp_port, START_WAIT_S))
            time.sleep(0.5)


# ------------------------------------------------------------------------------------------------ client
class Profile:
    """ how a client answers options and types. Each answer follows the loop rule unless 'repeat' is set. """
    name = 'plain'
    hello = b''             # bytes right after the TCP connect
    enter = b'\r\n'
    backspace = b'\x7f'
    bytewise = False        # one byte per segment (character mode)
    accept_his = (ECHO, SGA)    # server options the client agrees to (DO)
    accept_mine = ()        # own options the client agrees to (WILL)
    answer = True           # False: never answers (netcat)
    ack_wont = (ECHO, SGA)  # server WONT on these is acknowledged with DONT
    repeat = 1              # each answer sent this often (a client that repeats)

    def reply(self, client, cmd, opt) -> bytes:
        if not self.answer:
            return b''
        out = b''
        if cmd == WILL:
            if opt in self.accept_his:
                if not client.his.get(opt):
                    client.his[opt] = True
                    out = iac(DO, opt)
            elif client.his.get(opt) is not False:
                client.his[opt] = False
                out = iac(DONT, opt)
        elif cmd == WONT:
            if client.his.get(opt):
                client.his[opt] = False
                if opt in self.ack_wont:
                    out = iac(DONT, opt)
        elif cmd == DO:
            if opt in self.accept_mine:
                if not client.mine.get(opt):
                    client.mine[opt] = True
                    out = iac(WILL, opt)
                    if opt == NAWS:
                        out += iac(SB, NAWS) + b'\x00\x50\x00\x18' + iac(SE)
            elif client.mine.get(opt) is not False:
                client.mine[opt] = False
                out = iac(WONT, opt)
        elif cmd == DONT:
            if client.mine.get(opt):
                client.mine[opt] = False
                out = iac(WONT, opt)
        return out * self.repeat


class LinuxChar(Profile):
    """ netkit/inetutils telnet to a port: no own offer, agrees to ECHO+SGA -> character mode, Enter CR NUL """
    name = 'linux-char'
    enter = b'\r\x00'
    bytewise = True


class LinuxLine(Profile):
    """ telnet in 'mode line': offers LINEMODE, agrees to ECHO but refuses SGA, whole lines CR LF """
    name = 'linux-line'
    hello = iac(WILL, LINEMODE)
    accept_his = (ECHO,)


class Netcat(Profile):
    """ nc: no option answers at all, lines with LF """
    name = 'netcat'
    enter = b'\n'
    answer = False


class SgaKeep(Profile):
    """ agrees to ECHO+SGA, acknowledges WONT ECHO, but never takes SGA back (no DONT SGA), types byte-wise """
    name = 'sga-keep'
    enter = b'\r\x00'
    bytewise = True
    ack_wont = (ECHO,)


class Cross(Profile):
    """ repeats every answer and crosses DO/DONT before the server asked """
    name = 'cross'
    hello = iac(DO, ECHO) + iac(DO, ECHO) + iac(DONT, ECHO) + iac(DO, SGA) + iac(DO, SGA) + iac(WILL, ECHO)
    repeat = 2


class Windows(Profile):
    """ Windows telnet like: DO SGA, WILL TTYPE, WILL NAWS at connect, byte-wise, Enter CR NUL, Backspace BS """
    name = 'windows'
    hello = iac(DO, SGA) + iac(WILL, TTYPE) + iac(WILL, NAWS)
    enter = b'\r\x00'
    backspace = b'\x08'
    bytewise = True
    accept_mine = (TTYPE, NAWS)


class Putty(Profile):
    """ PuTTY like: WILL NAWS/TSPEED/TTYPE/NEW-ENVIRON, DO ECHO, WILL SGA, DO SGA; Enter CR LF, DEL; byte-wise """
    name = 'putty'
    hello = (iac(WILL, NAWS) + iac(WILL, TSPEED) + iac(WILL, TTYPE) + iac(WILL, NEW_ENVIRON) + iac(DO, ECHO)
             + iac(WILL, SGA) + iac(DO, SGA))
    bytewise = True
    accept_mine = (NAWS, TSPEED, TTYPE, NEW_ENVIRON, SGA)


PROFILES = (LinuxChar, LinuxLine, Netcat, SgaKeep, Cross, Windows, Putty)


class Client:
    """ raw Telnet client; .data = server text without Telnet commands, .neg = [(offset in data, cmd, opt)] """

    def __init__(self, tcp_port, profile=None):
        self.profile = profile or Profile()
        self.his, self.mine = {}, {}
        self.raw = bytearray()
        self.data = bytearray()
        self.neg = []
        self.cmds = []              # other IAC commands from the server
        self._buf = bytearray()
        self._in_sb = False
        self.closed = False
        self.sock = socket.create_connection(('127.0.0.1', tcp_port), timeout=10)
        if self.profile.hello:
            self._send_neg(self.profile.hello)

    def _send_neg(self, data):
        self.sock.sendall(data)

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass

    # -- reading
    def _feed(self, chunk):
        self.raw += chunk
        buf = self._buf + chunk
        i = 0
        while i < len(buf):
            b = buf[i]
            if self._in_sb:
                if b == IAC:
                    if i + 1 >= len(buf):
                        break
                    if buf[i + 1] == SE:
                        self._in_sb = False
                    i += 2
                    continue
                i += 1
                continue
            if b != IAC:
                self.data.append(b)
                i += 1
                continue
            if i + 1 >= len(buf):
                break
            c = buf[i + 1]
            if c == IAC:
                self.data.append(IAC)
                i += 2
            elif c in NAMES:
                if i + 2 >= len(buf):
                    break
                opt = buf[i + 2]
                self.neg.append((len(self.data), c, opt))
                answer = self.profile.reply(self, c, opt)
                if answer:
                    self._send_neg(answer)
                i += 3
            elif c == SB:
                self._in_sb = True
                i += 2
            else:
                self.cmds.append(c)
                i += 2
        self._buf = bytearray(buf[i:])

    def pump(self, wait_s) -> bool:
        """ read what comes within wait_s; False when the server closed """
        end = time.monotonic() + wait_s
        while not self.closed:
            left = end - time.monotonic()
            if left <= 0:
                return True
            self.sock.settimeout(max(0.05, min(left, 0.5)))
            try:
                chunk = self.sock.recv(4096)
            except socket.timeout:
                continue
            except OSError:
                chunk = b''
            if not chunk:
                self.closed = True
                return False
            self._feed(chunk)
        return False

    def read_until(self, pattern, start=0, wait_s=WAIT_S, count=1):
        """ wait until pattern (bytes regex) is in data[start:] count times; -> data[start:] """
        end = time.monotonic() + wait_s
        rx = re.compile(pattern)
        while len(rx.findall(bytes(self.data[start:]))) < count:
            if time.monotonic() > end:
                raise AssertionError('%s: %r (x%d) not seen in %d s - session hangs? got: %r'
                                     % (self.profile.name, pattern, count, wait_s, bytes(self.data[start:])[-600:]))
            if not self.pump(0.3) and len(rx.findall(bytes(self.data[start:]))) < count:
                raise AssertionError('%s: closed while waiting for %r: %r'
                                     % (self.profile.name, pattern, bytes(self.data[start:])[-600:]))
        return bytes(self.data[start:])

    # -- writing
    def type(self, data, gap=0.02):
        """ bytes as typed: byte-wise in character mode, else in one segment """
        if self.profile.bytewise:
            for b in data:
                self.sock.sendall(bytes([b]))
                time.sleep(gap)
        else:
            self.sock.sendall(data)

    def line(self, text):
        self.type(text + self.profile.enter)

    # -- option state
    def server_state(self, opt) -> bool:
        """ option of the server in effect: its last word was WILL and the client said DO """
        last = None
        for _pos, cmd, o in self.neg:
            if o == opt and cmd in (WILL, WONT):
                last = cmd
        return last == WILL and bool(self.his.get(opt))

    def neg_from(self, start, opt=None) -> list:
        return [(NAMES[c], o) for pos, c, o in self.neg if pos >= start and (opt is None or o == opt)]

    def out_problems(self, start) -> list:
        """ bytes that must not come back after the login: control echo, CR without LF """
        data = bytes(self.data[start:])
        bad = sorted({'0x%02x' % b for b in data if b in BAD_OUT})
        for m in re.finditer(rb'\r(?!\n)', data):
            if m.start() == len(data) - 1:
                break               # the last byte: its LF may still come
            bad.append('CR without LF at %d: %r' % (m.start(), data[max(0, m.start() - 20):m.start() + 20]))
            break
        return bad


def login(client, call, password=None, node='MD1NOD', call_line=None, password_line=None):
    """ Call:/Password: dialog; -> offset in client.data where the session starts (after the first prompt).
    client.pw_at: offset when the password line was sent (option words after it belong to the login end) """
    client.read_until(rb'Call: ')
    client.line(call_line if call_line is not None else call.encode())
    client.pw_at = len(client.data)
    if password is not None or password_line is not None:
        client.read_until(rb'Password: ')
        client.pw_at = len(client.data)
        client.line(password_line if password_line is not None else password.encode())
    client.read_until(PROMPT % node.encode())
    client.pump(QUIET_S)            # late option words (WONT ECHO, WONT SGA, answers)
    return len(client.data)


# ------------------------------------------------------------------------------------------------ input cases
def exact(*cmds):
    return ('exact', list(cmds))


def clean(count, pattern=None):
    """ count commands, none with a masked control byte ('?'), optionally matching pattern """
    return ('clean', count, pattern)


# name, chunks (bytes or (bytes, pause after)), expected commands, prompts (one per line end, +1 for an empty line)
CASES = (
    ('crlf', [b'QZCA\r\n'], exact('QZCA'), 1),
    ('cr', [b'QZCB\r'], exact('QZCB'), 1),
    ('lf', [b'QZCC\n'], exact('QZCC'), 1),
    ('crnul', [b'QZCD\r\x00'], exact('QZCD'), 1),
    ('lfcr', [b'QZCE\n\r'], exact('QZCE'), 1),
    ('crcr_empty_line', [b'QZCF\r\r'], exact('QZCF'), 2),
    ('crlf_split', [(b'QZCG\r', 0.5), b'\n'], exact('QZCG'), 1),
    ('crnul_split', [(b'QZCH\r', 0.5), b'\x00'], exact('QZCH'), 1),
    ('half_line_waits', [(b'QZC', 1.2), b'I\r\n'], exact('QZCI'), 1),
    ('del_mid', [b'QZDAK\x7f\r\n'], exact('QZDA'), 1),
    ('bs_mid', [b'QZDBK\x08\r\n'], exact('QZDB'), 1),
    ('del_start', [b'\x7fQZDC\r\n'], exact('QZDC'), 1),
    ('bs_start', [b'\x08\x08QZDD\r\n'], exact('QZDD'), 1),
    ('del_split', [(b'QZDEK', 0.3), (b'\x7f', 0.3), b'\r\n'], exact('QZDE'), 1),
    ('del_twice', [b'QZDFXY\x7f\x7f\r\n'], exact('QZDF'), 1),
    ('del_more_than_typed', [b'AB\x7f\x7f\x7f\x08QZDG\r\n'], exact('QZDG'), 1),
    ('del_whole_line', [b'K\x7f\r\n'], exact(), 1),
    ('bs_del_mixed', [b'QZDHXY\x08\x7fZ\x08\r\n'], exact('QZDH'), 1),
    ('iac_ec', [b'QZEAK\xff\xf7\r\n'], exact('QZEA'), 1),
    ('iac_el', [b'KKK\xff\xf8QZEB\r\n'], exact('QZEB'), 1),
    ('ctrl_u', [b'KKK\x15QZEC\r\n'], exact('QZEC'), 1),
    ('tab', [b'QZTA\tXX\r\n'], clean(1, r'QZTA'), 1),
    ('esc_arrow_mid', [b'QZ\x1b[AFA\r\n'], clean(1), 1),
    ('esc_arrows_start', [b'\x1b[A\x1b[B\x1b[C\x1b[DQZFB\r\n'], clean(1), 1),
    ('esc_ss3_arrow', [b'QZ\x1bOAFC\r\n'], clean(1), 1),
    ('ctrl_c_mid', [b'QZ\x03FD\r\n'], clean(1), 1),
    ('ctrl_d_mid', [b'QZ\x04FE\r\n'], clean(1), 1),
    ('ctrl_c_alone', [b'\x03\r\n'], clean(0), 1),
    ('nul_mid', [b'QZ\x00GA\r\n'], exact('QZGA'), 1),
    ('iac_iac_ff', [b'QZ\xff\xffGB\r\n'], ('re', r'QZ.GB'), 1),
    ('utf8', ['QZÄGC\r\n'.encode('utf-8')], clean(1, 'QZ(Ä|├ä)GC'), 1),
    ('cp437', [b'QZ\x8eGD\r\n'], clean(1, 'QZÄGD'), 1),
)
TAGS = sorted({m.group(0) for _n, chunks, _e, _p in CASES
               for m in re.finditer(rb'QZ[A-Z]{2}', b''.join(c if isinstance(c, bytes) else c[0] for c in chunks))})


class LineClient(Profile):
    name = 'line'


class ByteClient(LinuxChar):
    name = 'byte'


def run_cases(cmd_inst, tcp, profile_cls, pool, password, login_node, prompt_node, enter_fn=None):
    """ all CASES in one session; after a hang a new session with the next call of pool.
    cmd_inst: instance whose command log shows what arrived; enter_fn(client): after the login (e.g. C to B).
    -> {case: result dict} """
    pool = list(pool)
    results, client, call = {}, None, None
    prompt = PROMPT % prompt_node.encode()
    for name, chunks, _expect, prompts in CASES:
        res = results[name] = {}
        try:
            if client is None:
                if not pool:
                    res['error'] = 'no session left (earlier cases hung)'
                    continue
                call = pool.pop(0)
                client = Client(tcp, profile_cls())
                login(client, call, password(call), login_node)
                if enter_fn is not None:
                    enter_fn(client)
            before = len(cmd_inst.cmds(call))
            p0 = len(client.data)
            for chunk in chunks:
                data, pause = (chunk, 0) if isinstance(chunk, bytes) else chunk
                client.type(data)
                if pause:
                    client.pump(pause)
                    if name == 'half_line_waits' and re.search(prompt, bytes(client.data[p0:])):
                        res['early'] = 'prompt before the rest of the line'
            client.read_until(prompt, p0, count=prompts)
            client.pump(1.0)            # a late extra prompt (one line end too many) or echo
            res['prompts'] = len(re.findall(prompt, bytes(client.data[p0:])))
            res['cmds'] = cmd_inst.cmds(call)[before:]
            res['out'] = client.out_problems(p0)
            res['text'] = bytes(client.data[p0:])
        except (AssertionError, OSError) as ex:
            res['error'] = str(ex)[:1500]
            if client is not None:
                client.close()
            client = None
    if client is not None:
        client.close()
    return results


class CaseChecks:
    """ mixin for unittest.TestCase: self.case_result(name) -> result dict of run_cases """
    mode = ''

    def check_case(self, name, expect, prompts):
        res = self.case_result(name)
        if 'error' in res:
            self.fail('%s/%s: %s' % (self.mode, name, res['error']))
        cmds = res['cmds']
        where = '%s/%s: commands %r, answer %r' % (self.mode, name, cmds, res['text'][-300:])
        if expect[0] == 'exact':
            self.assertEqual(cmds, expect[1], where)
        elif expect[0] == 're':
            self.assertEqual(len(cmds), 1, where)
            self.assertRegex(cmds[0], '^%s$' % expect[1], where)
        else:
            _k, count, pattern = expect
            self.assertEqual([c for c in cmds if '?' in c], [], 'control byte reached the command: ' + where)
            self.assertEqual(len(cmds), count, where)
            if pattern:
                self.assertRegex(cmds[0], '^%s$' % pattern, where)
        self.assertNotIn('early', res, where)
        self.assertEqual(res['prompts'], prompts, 'line ends: ' + where)
        self.assertEqual(res['out'], [], 'came back: ' + where)
        for tag in TAGS:
            self.assertNotIn(tag, res['text'], 'typed text echoed: ' + where)


# KNOWN TN83-3 (coordination 01.01., R84): ESC sequences and C0 characters except TAB reach PoPT's own command line
# raw; R84 drops them there (at A and, after the transparent relay, at B's command line). Unexpected success = R84.
KNOWN_TN83_3 = ('esc_arrow_mid', 'esc_arrows_start', 'esc_ss3_arrow', 'ctrl_c_alone', 'ctrl_c_mid', 'ctrl_d_mid')


def add_case_tests(*classes):
    """ one test_<case> per CASES entry in each class """
    def make(name, expect, prompts):
        def test(self):
            self.check_case(name, expect, prompts)
        test.__name__ = 'test_%s' % name
        test.__doc__ = '%s: %s' % (name, expect)
        return test
    for name, _chunks, expect, prompts in CASES:
        for cls in classes:
            fn = make(name, expect, prompts)
            if name in KNOWN_TN83_3:
                fn = unittest.expectedFailure(fn)
            setattr(cls, 'test_%s' % name, fn)
