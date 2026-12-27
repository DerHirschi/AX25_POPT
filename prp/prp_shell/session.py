"""
PRIO 104 K3: one line shell process (plan §2/§3/§8, SECURITY>PRP-29 SOLL-2). Tk-free, no PRP inside.

- /bin/sh without a terminal: stdin/stdout/stderr are pipes only, close_fds (no sockets or files of PoPT),
  own process group (start_new_session), umask 077 and no core files (set by the shell itself before it
  becomes the user's shell - no preexec_fn in a threaded program), small environment, home of the PoPT user.
- Input one line at a time: at most LINE_MAX characters, no control characters except tab; su/passwd and sudo
  without -n are refused (they would ask for a password, which would go over the air - a help against
  mistakes, not a protection).
- Output collected by a reader thread, at most out_kb per command line, the rest dropped and counted.
- interrupt(): SIGINT to the processes of the group except the shell itself (the shell keeps running).
- close(): SIGKILL to the whole group. timeouts(): idle, session length, shell gone.
"""
import logging
import os
import re
import signal
import subprocess
import threading
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

SHELL = '/bin/sh'
# the shell sets its own limits, then becomes the interactive one (exec): nothing runs before them
SHELL_ARGS = (SHELL, '-c', 'umask 077; ulimit -c 0 2>/dev/null; exec /bin/sh')
LINE_MAX = 256
READ_CHUNK = 4096
REAP_NOW_S, REAP_WAIT_S = 0.2, 5.0     # close(): wait in the caller's thread at most REAP_NOW_S, the rest in a thread
ENV_KEEP = ('LANG',)
_PW_ASKING = re.compile(r'(^|[;&|(`]|\$\()\s*(su|passwd)(\s|$)')
_SUDO = re.compile(r'(^|[;&|(`]|\$\()\s*sudo(\s|$)')

END_CLOSE, END_IDLE, END_TIME, END_EXIT, END_LOGOUT, END_SIG, END_ERROR = (
    'close', 'idle', 'time', 'exit', 'logout', 'signature', 'error')
END_REVOKED, END_LOCAL, END_QUIT = 'revoked', 'local', 'quit'     # spec D.10 (PRIO 104)


def check_line(line) -> str:
    """ '' if the line may go to the shell, else the reason (English) """
    if not isinstance(line, str):
        return 'no text'
    if len(line) > LINE_MAX:
        return f'line longer than {LINE_MAX} characters'
    if any((ord(c) < 32 and c != '\t') or ord(c) == 127 for c in line):
        return 'control characters'
    if _PW_ASKING.search(line):
        return 'su/passwd would ask for a password over the air'
    for match in _SUDO.finditer(line):
        rest = line[match.end():].split()
        if '-n' not in rest[:3]:
            return 'sudo only with -n (a password would go over the air)'
    return ''


def shell_env() -> dict:
    env = {'PATH': '/usr/local/bin:/usr/bin:/bin', 'HOME': os.path.expanduser('~'), 'TERM': 'dumb',
           'USER': os.environ.get('USER', '') or os.environ.get('LOGNAME', '')}
    for key in ENV_KEEP:
        if os.environ.get(key):
            env[key] = os.environ[key]
    return env


def group_members(pgid: int, exclude: int) -> list:
    """ pids of the processes in process group pgid (Linux /proc; elsewhere ps, A6), without exclude """
    try:
        names = os.listdir('/proc')
    except OSError:                     # no /proc (macOS, BSD): ps lists the groups
        return _group_members_ps(pgid, exclude)
    out = []
    for name in names:
        if not name.isdigit() or int(name) == exclude:
            continue
        try:
            with open(f'/proc/{name}/stat', 'rb') as f:
                stat = f.read()
            # pid (comm) state ppid pgrp ... - comm may contain spaces and ')'
            fields = stat[stat.rindex(b')') + 2:].split()
            if int(fields[2]) == pgid:
                out.append(int(name))
        except (OSError, ValueError, IndexError):     # process gone meanwhile: not a member any more
            continue
    return out


def _group_members_ps(pgid: int, exclude: int) -> list:
    """ A6 (R72 bug hunt): the members of pgid from 'ps -A -o pid=,pgid=' (POSIX); an error: none (nothing is
    signalled, the shell is never hit by mistake) """
    try:
        listing = subprocess.run(['ps', '-A', '-o', 'pid=,pgid='], capture_output=True, timeout=5,
                                 check=False).stdout.decode('ascii', 'replace')
    except (OSError, subprocess.SubprocessError) as ex:
        log_throttled(logger, logging.WARNING, ('prp_shell_ps', type(ex).__name__),
                      f"PRP shell: processes not listed ({type(ex).__name__}), nothing interrupted")
        return []
    out = []
    for row in listing.splitlines():
        parts = row.split()
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            pid, grp = int(parts[0]), int(parts[1])
            if grp == pgid and pid != exclude:
                out.append(pid)
    return out


PIPE_BUF_MIN = 512                  # POSIX minimum (macOS, BSD); Linux has 4096


def pipe_buf(fd) -> int:
    """ SECURITY>PRP-79 SOLL 1: the bytes one write to the pipe fd puts in whole or not at all; unknown: the
    POSIX minimum """
    try:
        n = int(os.fpathconf(fd, 'PC_PIPE_BUF'))
    except (OSError, ValueError, TypeError, AttributeError):    # no pathconf there: the safe minimum
        return PIPE_BUF_MIN
    return n if n >= PIPE_BUF_MIN else PIPE_BUF_MIN


class ShellSession:
    def __init__(self, owner: str, idle_s: float, session_s: float, out_max: int, clock=time.monotonic):
        self.owner = owner
        self._idle_s = float(idle_s)
        self._session_s = float(session_s)
        self._out_max = int(out_max)
        self._clock = clock
        self._lock = threading.Lock()
        self._buf = bytearray()
        self._line_out = 0              # bytes of the current command line taken into the buffer
        self.dropped = 0                # bytes dropped for the current command line
        self._drop_told = 0             # A2: of these, already reported in an answer
        self.started = self.last_input = clock()
        self.ended = ''                 # reason once the shell ended
        self.proc = None
        self._reader = None

    # ------------------------------------------------------------------ start / end
    def start(self):
        """ OSError when the shell cannot start """
        self.proc = subprocess.Popen(SHELL_ARGS, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, cwd=os.path.expanduser('~'), env=shell_env(),
                                     start_new_session=True, close_fds=True, bufsize=0)
        # A7 (R72 bug hunt): a command that never reads its input must not block the receive thread (the server
        # writes under its lock): input does not wait; a line goes whole or not at all (write_line: at most PIPE_BUF)
        os.set_blocking(self.proc.stdin.fileno(), False)
        self._reader = threading.Thread(target=self._read, name='PRP-Shell-Read', daemon=True)
        self._reader.start()
        return self

    def _read(self):
        out = self.proc.stdout
        while True:
            try:
                chunk = os.read(out.fileno(), READ_CHUNK)
            except OSError as ex:
                log_throttled(logger, logging.INFO, ('prp_shell_read', type(ex).__name__),
                              f"PRP shell: output not readable ({type(ex).__name__}), reading ends")
                return
            if not chunk:
                return
            with self._lock:
                room = max(0, self._out_max - self._line_out)
                take = chunk[:room]
                self._buf += take
                self._line_out += len(take)
                self.dropped += len(chunk) - len(take)

    def close(self, reason=END_CLOSE):
        """ SIGKILL to the whole process group; idempotent """
        with self._lock:
            if self.ended:
                return
            self.ended = reason
        proc = self.proc
        if proc is None:
            return
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:      # group already gone
            pass
        except OSError as ex:
            log_throttled(logger, logging.WARNING, ('prp_shell_kill', type(ex).__name__),
                          f"PRP shell: process group not killed ({type(ex).__name__}), killing the shell")
            proc.kill()
        try:
            proc.wait(timeout=REAP_NOW_S)
        except subprocess.TimeoutExpired:
            # SECURITY>PRP-91 KANN: close() also runs in the connection's cron (B1) - a process that SIGKILL does not
            # reap at once (D state, hanging NFS) must not hold that loop; a daemon thread waits for the rest
            threading.Thread(target=_reap, args=(proc,), name='PRP-Shell-Reap', daemon=True).start()
            return
        _close_pipes(proc)

    # ------------------------------------------------------------------ input
    def write_line(self, line: str) -> str:
        """ '' when sent to the shell, else the reason """
        reason = check_line(line)
        if reason:
            return reason
        if self.ended:
            return 'shell ended'
        data = line.encode('utf-8') + b'\n'
        try:
            fd = self.proc.stdin.fileno()
        except (OSError, ValueError, AttributeError):
            return 'shell not reachable'
        # SECURITY>PRP-79 SOLL 1: only up to PIPE_BUF a non-blocking write is whole or nothing (macOS: 512 bytes,
        # 256 characters of UTF-8 may be 1025): a longer line is refused, never half of it written
        if len(data) > pipe_buf(fd):
            return 'line too long'
        with self._lock:
            self._line_out = 0
            self.dropped = self._drop_told = 0
        try:
            n = os.write(fd, data)
        except BlockingIOError:
            return 'input not read'          # A7: the running command does not read its input; ctrl-C helps
        except (OSError, ValueError) as ex:
            log_throttled(logger, logging.INFO, ('prp_shell_write', type(ex).__name__),
                          f"PRP shell: input not written ({type(ex).__name__})")
            return 'shell not reachable'
        if n != len(data):
            # cannot happen below PIPE_BUF; if it does, half a line is in the shell and the next input would
            # complete it to another command: the shell ends (fail closed)
            log_throttled(logger, logging.WARNING, 'prp_shell_part_write',
                          f"PRP shell: input written in part ({n} of {len(data)} bytes), shell ends")
            self.close(END_ERROR)
            return 'shell ended'
        self.last_input = self._clock()
        return ''

    def interrupt(self) -> int:
        """ SIGINT to the running commands (group members except the shell); -> number signalled """
        if self.ended or self.proc is None:
            return 0
        with self._lock:                # A4: what the interrupted command wrote and is not sent yet is dropped
            self.dropped += len(self._buf)
            self._buf.clear()
        n = 0
        for pid in group_members(self.proc.pid, exclude=self.proc.pid):
            try:
                os.kill(pid, signal.SIGINT)
                n += 1
            except OSError:  # ended meanwhile: nothing to interrupt
                continue
        self.last_input = self._clock()
        return n

    # ------------------------------------------------------------------ output
    def peek(self, max_bytes: int) -> bytes:
        with self._lock:
            return bytes(self._buf[:max(0, int(max_bytes))])

    def buffered(self) -> int:
        with self._lock:
            return len(self._buf)

    def take(self, max_bytes: int) -> tuple:
        """ -> (output bytes up to max_bytes, more waiting, bytes dropped since the last answer (A2: each drop is
        reported once, D.7)); output taken counts as activity for the idle time (A3, D.10) """
        with self._lock:
            data = bytes(self._buf[:max(0, int(max_bytes))])
            del self._buf[:len(data)]
            new_drop, self._drop_told = self.dropped - self._drop_told, self.dropped
            if data:
                self.last_input = self._clock()
            return data, bool(self._buf), new_drop

    # ------------------------------------------------------------------ limits
    def timeouts(self) -> str:
        """ the reason to end now, or '' """
        now = self._clock()
        if self.proc is not None and self.proc.poll() is not None:
            return END_EXIT
        if now - self.last_input >= self._idle_s:
            return END_IDLE
        if now - self.started >= self._session_s:
            return END_TIME
        return ''


def _close_pipes(proc):
    for pipe in (proc.stdin, proc.stdout):
        try:
            if pipe is not None:
                pipe.close()
        except OSError:  # pipe already broken: nothing left to close
            pass


def _reap(proc):
    """ the rest of close() for a process that did not end within REAP_NOW_S; never raises """
    try:
        proc.wait(timeout=REAP_WAIT_S)
    except subprocess.TimeoutExpired:
        log_throttled(logger, logging.WARNING, 'prp_shell_wait',
                      f"PRP shell: shell did not end in {REAP_NOW_S + REAP_WAIT_S:g} s")
    except Exception as ex:     # a reaper thread must never die loudly; the process group was killed already
        log_throttled(logger, logging.WARNING, ('prp_shell_reap', type(ex).__name__),
                      f"PRP shell: waiting for the shell failed ({type(ex).__name__})")
    _close_pipes(proc)
