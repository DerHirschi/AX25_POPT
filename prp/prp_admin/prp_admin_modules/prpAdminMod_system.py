import json
import os
import sys
import platform
import signal
import subprocess
import threading
import time
from cfg.logger_config import PRP_ADMIN_LOG
from cfg.constant import VER
from .prpAdminMod_Base import PRPAdminModuleBase

logger = PRP_ADMIN_LOG


class AdminSystemModule(PRPAdminModuleBase):
    SUB_OP_ID = 8  # DISCONNECT_ALL

    SUB_OP_NAMES = {
        8: 'DISCONNECT_ALL',
        9: 'RESTART_POPT',
        10: 'REBOOT',
        11: 'SHUTDOWN',
        14: 'SYS_INFO',
        15: 'PING',
        16: 'RUN_COMMAND',
    }

    def __init__(self, admin_handler):
        super().__init__(admin_handler)
        self._run_lock = threading.Lock()       # P-S3: one RUN_COMMAND per connection

    def get_sub_op_id(self):
        return self.SUB_OP_ID

    def _op_name(self, sub_op_id):
        return self.SUB_OP_NAMES.get(sub_op_id, f'OP_{sub_op_id}')

    def handle(self, payload: bytes):
        if not self.has_admin_rights:
            self.send_nack()
            return b""
        try:
            req = json.loads(payload.decode('utf-8'))
            op = req.get('op', '')
            return self._dispatch(op, req)
        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as e:
            logger.error(f"AdminSystem: Fehler: {e}")
            self.send_nack()
            return b""

    def _dispatch(self, op, req):
        handler_map = {
            'disconnect_all': self._handle_disconnect_all,
            'restart': self._handle_restart,
            'reboot': self._handle_reboot,
            'shutdown': self._handle_shutdown,
            'sysinfo': self._handle_sysinfo,
            'ping': self._handle_ping,
            'run': self._handle_run_command,
            'extproc_list': self._handle_extproc_list,
            'extproc_start': self._handle_extproc_control,
            'extproc_stop': self._handle_extproc_control,
            'extproc_restart': self._handle_extproc_control,
        }
        handler = handler_map.get(op)
        if handler:
            refused = self._check_access(op)
            if refused:
                logger.warning(f"AdminSystem [{self._uid}]: {op} abgelehnt: {refused}")
                return json.dumps({"status": "error", "reason": refused}).encode('utf-8')
            return handler(req)
        return json.dumps({"status": "error", "reason": f"unbekannte op: {op}"}).encode('utf-8')

    def _handle_disconnect_all(self, req):
        conn_mgr = self._prp_root.port_handler.connection_manager
        all_conns = conn_mgr.get_all_connections()
        count = 0
        for ch_idx, conn in all_conns.items():
            try:
                conn.conn_disco()
                count += 1
            except (OSError, AttributeError) as e:
                logger.warning(f"AdminSystem: disconnect CH{ch_idx}: {e}")
        return json.dumps({"status": "ok", "disconnected": count}).encode('utf-8')

    # == Restart/Reboot/Shutdown (B4, O17)
    # Erst prüfen, dann antworten: Reboot/Shutdown prüfen vorab (eigener Thread, nicht im
    # Port-Thread), ob der Befehl ohne Passwort ausführbar ist (sudo -n -l). Nur dann "ok";
    # sonst Fehler mit Grund. Die Aktion selbst läuft erst, wenn die Antwort raus und von der
    # Gegenstelle bestätigt ist (bzw. nach Timeout). Fehler beim Ausführen werden als ERROR geloggt
    # (die "ok"-Antwort ist dann schon raus - eine Antwort nach dem Reboot gibt es nicht).
    POWER_CHECK_TIMEOUT = 10    # s, für sudo -n -l
    POWER_EXEC_TIMEOUT  = 15    # s, für reboot/poweroff selbst

    def _handle_restart(self, req):
        """ CORE>PRP-6/-7: the restart goes through the core (core.request_restart): normal end with saving and
        DISC, then PoPT.py starts again (exe/script argv, Windows Popen, systemd rc 4). No own exec: without
        the core way the answer is an error and nothing restarts (fail-closed). """
        core = getattr(self._prp_root, 'port_handler', None)
        if not callable(getattr(core, 'request_restart', None)) or getattr(core, 'can_restart', False) is not True:
            reason = "restart not possible: this PoPT cannot restart itself (no core restart)"
            logger.error(f"AdminSystem [{self._uid}]: {reason}")
            return json.dumps({"status": "error", "reason": reason}).encode('utf-8')
        call = str(getattr(self._prp_admin_root, 'remote_key', '') or '')
        self._prp_admin_root.schedule_after_tx('RESTART_POPT', lambda c=core, a=call: self._do_restart(c, a))
        return json.dumps({"status": "ok", "action": "restart"}).encode('utf-8')

    def _handle_reboot(self, req):
        return self._start_power_action('reboot', 'REBOOT', self._do_reboot)

    def _handle_shutdown(self, req):
        return self._start_power_action('shutdown', 'SHUTDOWN', self._do_shutdown)

    def _start_power_action(self, action, name, do_func):
        # Antwort kommt asynchron aus dem Prüf-Thread -> execute_sub_op darf nichts senden
        seq, sub_op_id = self._request_seq, self._sub_op_id
        self._response_sent = True
        threading.Thread(target=self._power_check_thread, args=(action, name, do_func, seq, sub_op_id),
                         name='PRP-Admin-PowerCheck', daemon=True).start()
        return b''

    def _power_check_thread(self, action, name, do_func, seq, sub_op_id):
        reason = self.check_power_command(self.power_command(action))
        if reason:
            logger.error(f"AdminSystem [{self._uid}]: {action} abgelehnt: {reason}")
            resp = {"status": "error", "reason": reason}
        else:
            resp = {"status": "ok", "action": action}
        try:
            self._prp_admin_root.send_response(json.dumps(resp).encode('utf-8'), sub_op_id=sub_op_id, seq=seq)
        except (AttributeError, TypeError, OSError) as e:
            logger.error(f"AdminSystem [{self._uid}]: {action} Antwort fehlgeschlagen: {e}")
            return
        # Erst nach dem Einreihen der Antwort planen, sonst könnte task() vorher "TX fertig" sehen
        if not reason:
            self._prp_admin_root.schedule_after_tx(name, do_func)

    @staticmethod
    def _needs_sudo():
        if sys.platform == 'win32':
            return False
        geteuid = getattr(os, 'geteuid', None)
        return not (geteuid and geteuid() == 0)

    @classmethod
    def power_command(cls, action):
        """ -> argv für reboot/shutdown dieser Plattform (mit 'sudo -n' wenn nötig) """
        if sys.platform == 'win32':
            return ['shutdown', '/r' if action == 'reboot' else '/s', '/t', '1']
        if sys.platform == 'darwin':
            argv = ['shutdown', '-r' if action == 'reboot' else '-h', 'now']
        else:
            argv = ['reboot'] if action == 'reboot' else ['poweroff']
        if cls._needs_sudo():
            return ['sudo', '-n'] + argv
        return argv

    @classmethod
    def check_power_command(cls, argv):
        """ -> None wenn ausführbar, sonst Grund (Klartext für die Antwort). Blockiert (Thread!) """
        import shutil
        if argv[:2] != ['sudo', '-n']:
            if shutil.which(argv[0]) is None:
                return f"command not found: {argv[0]}"
            return None
        if shutil.which('sudo') is None:
            return "sudo not found"
        try:
            res = subprocess.run(['sudo', '-n', '-l'] + argv[2:], capture_output=True,
                                 timeout=cls.POWER_CHECK_TIMEOUT, shell=False)
        except subprocess.TimeoutExpired:
            return f"sudo check timeout ({cls.POWER_CHECK_TIMEOUT}s)"
        except (OSError, ValueError) as e:
            return f"sudo check failed: {e}"
        # P-N5: rc 0 bedeutet nicht sicher "ohne Passwort": bei sudo-Default listpw=any genügt irgendein
        # NOPASSWD-Eintrag. Dann ist die Antwort "ok" und erst 'sudo -n reboot' scheitert (ERROR im Log).
        # Unter popt.service mit NoNewPrivileges=yes scheitert sudo immer -> Fehlerantwort.
        if res.returncode != 0:
            err = res.stderr.decode('utf-8', errors='replace').strip().splitlines()
            detail = f" ({err[0][:120]})" if err else ''
            return f"'{' '.join(argv[2:])}' not permitted without password (sudoers NOPASSWD needed){detail}"
        return None

    @classmethod
    def _run_power_command(cls, action):
        argv = cls.power_command(action)
        try:
            res = subprocess.run(argv, capture_output=True, timeout=cls.POWER_EXEC_TIMEOUT, shell=False)
        except subprocess.TimeoutExpired:
            # reboot/poweroff kehren oft nicht zurück, weil das System schon herunterfährt
            logger.warning(f"AdminSystem: {action}: {argv!r} nach {cls.POWER_EXEC_TIMEOUT}s ohne Rückkehr")
            return False
        except (OSError, ValueError) as e:
            logger.error(f"AdminSystem: {action} fehlgeschlagen: {argv!r}: {e}")
            return False
        if res.returncode != 0:
            err = res.stderr.decode('utf-8', errors='replace').strip()
            logger.error(f"AdminSystem: {action} fehlgeschlagen: {argv!r} rc={res.returncode} {err[:300]}")
            return False
        logger.warning(f"AdminSystem: {action} ausgelöst: {argv!r}")
        return True

    @staticmethod
    def _do_restart(core, call):
        """ after the answer went out (schedule_after_tx); request_restart never raises """
        if not core.request_restart(by='prp', call=call):
            logger.error(f"AdminSystem: restart for {call or '?'} not started (core refused, see log)")

    @classmethod
    def _start_power_thread(cls, action):
        # P-S5: reboot/poweroff können hängen (sudo) - nicht im Port-Thread warten
        threading.Thread(target=cls._run_power_command, args=(action,),
                         name='PRP-Admin-Power', daemon=True).start()

    @classmethod
    def _do_reboot(cls):
        cls._start_power_thread('reboot')

    @classmethod
    def _do_shutdown(cls):
        cls._start_power_thread('shutdown')

    def _handle_sysinfo(self, req):
        info = {
            'platform': platform.platform(),
            'python': platform.python_version(),
            'popt_version': VER,
            'hostname': platform.node(),
            'uptime': self._get_uptime(),
            'memory': self._get_memory(),
            'disk': self._get_disk(),
        }
        return json.dumps({"status": "ok", "sysinfo": info}).encode('utf-8')

    @staticmethod
    def _handle_ping(req):
        ts_client = req.get('ts', 0)
        return json.dumps({
            "status": "ok",
            "ts_client": ts_client,
            "ts_server": time.time()
        }).encode('utf-8')

    # == Zugang (N41): eingreifende Aktionen nur nach Login, RUN_COMMAND zusätzlich nur signiert.
    # Unabhängig von der Rechtestufe: auch wenn ein Betreiber prp_admin in eine no_login-Stufe setzt.
    # R17b P3-M1: disconnect_all too (the handler also refuses every op outside NO_LOGIN_OPS)
    OPS_LOGIN_REQUIRED  = frozenset({'restart', 'reboot', 'shutdown', 'run', 'disconnect_all',
                                     'extproc_list', 'extproc_start', 'extproc_stop', 'extproc_restart'})
    OPS_SIGNED_REQUIRED = frozenset({'run'})

    def _check_access(self, op):
        """ -> None wenn erlaubt, sonst Grund (Klartext für die Antwort) """
        if op in self.OPS_LOGIN_REQUIRED and not self._prp_admin_root.remote_logged_in:
            return "login required"
        if op in self.OPS_SIGNED_REQUIRED and not self._signed:
            return "signed request required (PoPT >= 2.127.15)"
        return None

    # == Managed external programs (DEV-Direwolf S5, plan P-11)
    # Only list/status and start/stop/restart by name. Paths, arguments, conf and autostart are never
    # settable from remote (ext_cfg is local only). "End a leftover instance" is local only, no op.
    # Status comes through core/ext_process/remote.py: fixed fields, no paths, texts shortened.
    # Actions run in a worker thread of the facade, the answer is at once ('started'); the result
    # shows in the next extproc_list. Rights: has_admin_rights (handle) + login (OPS_LOGIN_REQUIRED).
    EXTPROC_ACTIONS = {
        'extproc_start':   'start',
        'extproc_stop':    'stop',
        'extproc_restart': 'restart',
    }

    def _ext_remote(self):
        """ -> the shared ExtProcessRemote of the core's manager, or None if PoPT has no remote facade """
        try:
            from core.ext_process.remote import get_remote
        except ImportError:
            return None
        core = getattr(self._prp_root, 'port_handler', None)
        get_mgr = getattr(core, 'get_ext_process', None)
        try:
            mgr = get_mgr() if callable(get_mgr) else None
        except Exception as ex:
            logger.error(f"AdminSystem [{self._uid}]: ext_process manager: {ex!r}")
            mgr = None
        return get_remote(mgr)

    def _handle_extproc_list(self, req):
        rem = self._ext_remote()
        if rem is None or not rem.available:
            return json.dumps({"status": "ok", "available": False, "extproc": []}).encode('utf-8')
        return json.dumps({"status": "ok", "available": True, "extproc": rem.list_status()}).encode('utf-8')

    def _handle_extproc_control(self, req):
        op = req.get('op')
        action = self.EXTPROC_ACTIONS[op]
        text = req.get('name')
        rem = self._ext_remote()
        if rem is None or not rem.available:
            return json.dumps({"status": "error", "reason": "unavailable"}).encode('utf-8')
        name = rem.resolve_name(text)
        if name is None:
            logger.warning(f"AdminSystem [{self._uid}]: {op} from {self._prp_admin_root.remote_key}: "
                           f"unknown program {str(text)[:64]!r}")
            return json.dumps({"status": "error", "reason": "unknown"}).encode('utf-8')
        try:
            result = rem.control(action, name)
        except (RuntimeError, ValueError) as ex:
            logger.error(f"AdminSystem [{self._uid}]: {op} {name!r} failed: {ex}")
            return json.dumps({"status": "error", "reason": "failed", "name": name}).encode('utf-8')
        logger.warning(f"AdminSystem [{self._uid}]: {op} {name!r} from {self._prp_admin_root.remote_key}"
                       f" -> {result}")
        if result != 'started':
            return json.dumps({"status": "error", "reason": result, "name": name}).encode('utf-8')
        return json.dumps({"status": "ok", "action": action, "name": name, "result": result}).encode('utf-8')

    # == RUN_COMMAND (S1, N41)
    # Standardmäßig AUS. Freigabe nur lokal in den PRP-Einstellungen (prp_cfg):
    #   admin_run_cmd           = True/False
    #   admin_run_cmd_whitelist = ['uptime', '/usr/bin/df', 'df -h', ...]
    # Leere Whitelist = nichts erlaubt; '*' = alles erlaubt (bewusste Entscheidung des Betreibers).
    # Eintrag ohne Leerzeichen = Programm, Argumente frei. Ein Name ohne Pfad gilt nur für einen Aufruf
    # ohne Pfad, ein Eintrag mit Pfad nur für genau diesen Pfad.
    # Eintrag mit Leerzeichen ('df -h') = genau diese Befehlszeile, keine anderen Argumente (P-S4).
    # Die Freigabe ist nur lokal änderbar: SET_CONFIG lehnt admin_run_cmd* ab (P-M1).
    # Nie über eine Shell (keine Pipes/Umleitungen/Verkettung), .bat/.cmd abgelehnt (cmd.exe, P-N2).
    # Eigener Thread, höchstens ein Befehl je Verbindung, Ausgabe beim Lesen begrenzt, beim Timeout wird
    # die ganze Prozessgruppe beendet; Hintergrundprozesse, die die Ausgabe offen halten, ebenso.
    RUN_CMD_ALL        = '*'
    # Stehen diese in der Whitelist, ist faktisch jeder Befehl erlaubt (Argumente sind frei).
    # Nur ein Warnhinweis für die Einstellungen, nicht vollständig.
    RUN_CMD_RISKY      = frozenset({
        'sh', 'bash', 'dash', 'zsh', 'ksh', 'csh', 'tcsh', 'fish', 'busybox', 'cmd', 'cmd.exe',
        'powershell', 'powershell.exe', 'pwsh', 'python', 'python3', 'python2', 'perl', 'ruby', 'php',
        'node', 'lua', 'tclsh', 'wish', 'awk', 'gawk', 'mawk', 'sed', 'env', 'find', 'xargs', 'sudo',
        'su', 'doas', 'nohup', 'timeout', 'nice', 'ionice', 'strace', 'gdb', 'vi', 'vim', 'less',
        'more', 'man', 'git', 'tar', 'zip', 'rsync', 'ssh', 'scp', 'curl', 'wget', 'nc', 'socat',
        'docker', 'systemctl', 'crontab', 'at', 'make', 'cp', 'mv', 'dd', 'tee', 'install', 'chmod',
        'ld.so', 'setsid', 'stdbuf', 'chroot', 'nsenter', 'unshare', 'script', 'expect', 'watch',
        'pkexec', 'runuser', 'openssl', 'rm', 'ln', 'kill', 'pkill', 'killall',
    })
    RUN_CMD_REFUSED_EXT = ('.bat', '.cmd')      # Windows runs them via cmd.exe: arguments injectable
    RUN_CMD_TIMEOUT    = 30
    RUN_CMD_MAX_OUTPUT = 2000   # Zeichen in der Antwort
    RUN_CMD_READ_LIMIT = 64 * 1024              # Bytes, die höchstens gelesen werden (P-S1)
    RUN_CMD_DRAIN_WAIT = 2                      # s: Ausgabe nach Prozessende noch offen -> Gruppe beenden

    @staticmethod
    def run_command_policy():
        """ -> (enabled: bool, whitelist: list[str]) """
        from cfg.popt_config import POPT_CFG
        cfg = POPT_CFG.prp_cfg or {}
        enabled   = bool(cfg.get('admin_run_cmd', False))
        raw = cfg.get('admin_run_cmd_whitelist', [])
        if not isinstance(raw, (list, tuple)):
            # P-S6: a string would be iterated char by char
            logger.warning(f"AdminSystem: admin_run_cmd_whitelist is not a list ({type(raw).__name__}), ignored")
            raw = []
        whitelist = [str(c).strip() for c in raw if str(c).strip()]
        return enabled, whitelist

    @staticmethod
    def split_command(cmd: str):
        import shlex
        return shlex.split(cmd, posix=(sys.platform != 'win32'))

    @classmethod
    def check_run_command(cls, cmd: str):
        """ -> (args, None) wenn erlaubt, sonst (None, reason) """
        enabled, whitelist = cls.run_command_policy()
        if not enabled:
            return None, "RUN_COMMAND disabled on remote station"
        if not cmd:
            return None, "cmd missing"
        try:
            args = cls.split_command(cmd)
        except ValueError as e:
            return None, f"cmd invalid: {e}"
        if not args:
            return None, "cmd missing"
        if not whitelist:
            # Leer = nichts (N41). 'disabled' im Grund: der Client zeigt RUN_COMMAND als gesperrt an
            return None, "RUN_COMMAND disabled on remote station (empty whitelist)"
        if str(args[0]).lower().endswith(cls.RUN_CMD_REFUSED_EXT):
            return None, f"cmd '{os.path.basename(args[0])}' refused (.bat/.cmd)"
        if cls.RUN_CMD_ALL not in whitelist and not cls.is_whitelisted(args, whitelist):
            return None, f"cmd '{os.path.basename(args[0])}' not in whitelist"
        return args, None

    @staticmethod
    def parse_whitelist_text(text: str) -> list:
        """ Settings field -> list. Separated by spaces, "df -h" in double quotes = one entry
        (exact command line). Backslashes stay (Windows paths). """
        entries, cur, quoted, has = [], [], False, False
        for c in str(text or ''):
            if c == '"':
                quoted, has = not quoted, True
            elif c.isspace() and not quoted:
                if has and ''.join(cur).strip():
                    entries.append(' '.join(''.join(cur).split()))
                cur, has = [], False
            else:
                cur.append(c)
                has = True
        if ''.join(cur).strip():
            entries.append(' '.join(''.join(cur).split()))
        return entries

    @staticmethod
    def format_whitelist_text(entries) -> str:
        """ list -> settings field (entries with spaces in double quotes) """
        return ' '.join(f'"{e}"' if any(c.isspace() for c in str(e)) else str(e) for e in entries or [])

    @classmethod
    def is_whitelisted(cls, args, whitelist) -> bool:
        """ Nur exakte Treffer (früher reichte der Dateiname: 'uptime' erlaubte auch /beliebig/uptime).
        Ein Name ohne Pfad passt so nur auf einen Aufruf ohne Pfad, ein Pfad nur auf genau diesen Pfad.
        Ein Eintrag mit Leerzeichen passt nur auf genau diese Befehlszeile. args: Liste oder Programmname. """
        if isinstance(args, str):
            args = [args]
        args = list(args)
        for entry in whitelist:
            if any(c.isspace() for c in entry):
                try:
                    if cls.split_command(entry) == args:
                        return True
                except ValueError:
                    continue
            elif args and entry == args[0]:
                return True
        return False

    @classmethod
    def risky_entries(cls, whitelist) -> list:
        """ Einträge, die faktisch alles freigeben ('*', Shells, Interpreter, Werkzeuge mit Befehlsausführung) """
        risky = []
        for w in whitelist:
            if any(c.isspace() for c in str(w)):
                continue        # exakte Befehlszeile: gibt keine anderen Argumente frei
            prog = os.path.basename(str(w).replace('\\', '/')).lower()
            if w == cls.RUN_CMD_ALL or prog in cls.RUN_CMD_RISKY or prog.startswith(('python', 'ld-linux')) \
                    or prog.endswith(cls.RUN_CMD_REFUSED_EXT):
                risky.append(w)
        return risky

    def _handle_run_command(self, req):
        cmd = str(req.get('cmd', '')).strip()
        args, reason = self.check_run_command(cmd)
        if args is None:
            logger.warning(f"AdminSystem [{self._uid}]: RUN_COMMAND abgelehnt: {reason} ({cmd!r})")
            return json.dumps({"status": "error", "reason": reason}).encode('utf-8')
        # P-S3: höchstens ein laufender Befehl je Verbindung
        if not self._run_lock.acquire(blocking=False):
            logger.warning(f"AdminSystem [{self._uid}]: RUN_COMMAND abgelehnt: busy ({cmd!r})")
            return json.dumps({"status": "error", "reason": "busy (a command is still running)"}).encode('utf-8')

        # P-N1: kein fester PATH (Betreiber-Skripte), aber der aufgelöste Pfad steht im Log
        import shutil
        resolved = shutil.which(args[0]) or '?'
        logger.warning(f"AdminSystem [{self._uid}]: RUN_COMMAND von {self._prp_admin_root.remote_key}: {args!r} "
                       f"-> {resolved}")
        # Antwort kommt asynchron aus dem Thread -> execute_sub_op darf nichts senden
        seq, sub_op_id = self._request_seq, self._sub_op_id
        self._response_sent = True
        try:
            threading.Thread(target=self._run_command_thread, args=(args, seq, sub_op_id),
                             name='PRP-Admin-RunCmd', daemon=True).start()
        except RuntimeError as e:
            self._run_lock.release()
            self._response_sent = False
            return json.dumps({"status": "error", "reason": str(e)}).encode('utf-8')
        return b''

    @staticmethod
    def _kill_group(proc):
        """ P-S2: Prozess samt Kindern beenden (POSIX: ganze Prozessgruppe) """
        try:
            if hasattr(os, 'killpg'):
                os.killpg(proc.pid, signal.SIGKILL)
            else:
                proc.kill()
        except (ProcessLookupError, PermissionError, OSError):
            pass

    @classmethod
    def execute_limited(cls, args):
        """ -> (rc, output_bytes, truncated, timed_out). Liest stdout+stderr höchstens
        RUN_CMD_READ_LIMIT Bytes (P-S1); Timeout und Rest-Prozesse: Gruppe beenden (P-S2). """
        kw = {'start_new_session': True} if hasattr(os, 'killpg') else {}
        proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, shell=False, **kw)
        buf = bytearray()
        state = {'truncated': False}

        def _reader():
            try:
                while True:
                    chunk = proc.stdout.read1(4096) if hasattr(proc.stdout, 'read1') else proc.stdout.read(4096)
                    if not chunk:
                        return
                    room = cls.RUN_CMD_READ_LIMIT - len(buf)
                    buf.extend(chunk[:room])
                    if len(chunk) >= room:
                        state['truncated'] = True
                        cls._kill_group(proc)
                        return
            except (OSError, ValueError):
                return

        reader = threading.Thread(target=_reader, name='PRP-Admin-RunCmd-Read', daemon=True)
        reader.start()
        timed_out = False
        try:
            proc.wait(timeout=cls.RUN_CMD_TIMEOUT)
        except subprocess.TimeoutExpired:
            timed_out = True
            cls._kill_group(proc)
            proc.wait()
        reader.join(cls.RUN_CMD_DRAIN_WAIT)
        if reader.is_alive():
            # ein Hintergrundprozess hält die Ausgabe offen: Gruppe beenden
            cls._kill_group(proc)
            reader.join(cls.RUN_CMD_DRAIN_WAIT)
        try:
            proc.stdout.close()
        except OSError:
            pass
        return proc.returncode, bytes(buf), state['truncated'], timed_out

    def _run_command_thread(self, args, seq, sub_op_id):
        try:
            try:
                rc, out, truncated, timed_out = self.execute_limited(args)
            except (OSError, ValueError) as e:
                logger.warning(f"AdminSystem [{self._uid}]: RUN_COMMAND {args[0]!r} fehlgeschlagen: {e}")
                resp = {"status": "error", "reason": str(e)}
            else:
                if timed_out:
                    logger.warning(f"AdminSystem [{self._uid}]: RUN_COMMAND {args[0]!r} Timeout "
                                   f"({self.RUN_CMD_TIMEOUT}s), Prozessgruppe beendet")
                    resp = {"status": "error", "reason": f"Timeout ({self.RUN_CMD_TIMEOUT}s)"}
                else:
                    output = out.decode('utf-8', errors='replace')
                    truncated = truncated or len(output) > self.RUN_CMD_MAX_OUTPUT
                    resp = {"status": "ok", "output": output[:self.RUN_CMD_MAX_OUTPUT], "rc": rc}
                    if truncated:
                        resp['truncated'] = True
                    # P-N4: Ergebnis nachvollziehbar loggen
                    logger.warning(f"AdminSystem [{self._uid}]: RUN_COMMAND {args[0]!r} rc={rc}, "
                                   f"{len(out)} B gelesen{' (gekürzt)' if truncated else ''}")
            try:
                self._prp_admin_root.send_response(json.dumps(resp).encode('utf-8'), sub_op_id=sub_op_id, seq=seq)
            except (AttributeError, TypeError, OSError) as e:
                logger.error(f"AdminSystem [{self._uid}]: RUN_COMMAND Antwort fehlgeschlagen: {e}")
        finally:
            self._run_lock.release()

    @staticmethod
    def _get_uptime():
        try:
            if sys.platform == 'win32':
                import ctypes
                lib = ctypes.windll.kernel32
                tick = lib.GetTickCount64()
                days = tick // 86400000
                hours = (tick % 86400000) // 3600000
                mins = (tick % 3600000) // 60000
                return f"{days} days, {hours}:{mins:02d}"
            with open('/proc/uptime') as f:
                uptime_sec = float(f.read().split()[0])
                days = int(uptime_sec // 86400)
                hours = int((uptime_sec % 86400) // 3600)
                mins = int((uptime_sec % 3600) // 60)
                return f"{days} days, {hours}:{mins:02d}"
        except (OSError, ValueError):
            return "unknown"

    @staticmethod
    def _get_memory():
        try:
            if sys.platform == 'linux':
                with open('/proc/meminfo') as f:
                    lines = f.readlines()
                total = int([l for l in lines if l.startswith('MemTotal:')][0].split()[1])
                available = int([l for l in lines if l.startswith('MemAvailable:')][0].split()[1])
                return {"total_kb": total, "available_kb": available, "used_kb": total - available}
            return {}
        except OSError:
            return {}

    @staticmethod
    def _get_disk():
        try:
            if sys.platform == 'win32':
                import ctypes
                free = ctypes.c_ulonglong(0)
                total = ctypes.c_ulonglong(0)
                ctypes.windll.kernel32.GetDiskFreeSpaceExW(
                    ctypes.c_wchar_p('/'), None, ctypes.pointer(total), ctypes.pointer(free))
                return [{"mount": "C:", "total_bytes": total.value, "free_bytes": free.value}]
            result = []
            for part in ['/']:
                st = os.statvfs(part)
                total = st.f_frsize * st.f_blocks
                free = st.f_frsize * st.f_bavail
                result.append({
                    "mount": part,
                    "total_bytes": total,
                    "free_bytes": free,
                    "used_bytes": total - free
                })
            return result
        except (OSError, AttributeError):
            return []
