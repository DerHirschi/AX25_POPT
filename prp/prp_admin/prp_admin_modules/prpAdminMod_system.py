import json
import os
import sys
import platform
import subprocess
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
        exe = sys.executable
        if not exe or not os.access(exe, os.X_OK):
            reason = f"restart not possible: interpreter not executable ({exe!r})"
            logger.error(f"AdminSystem [{self._uid}]: {reason}")
            return json.dumps({"status": "error", "reason": reason}).encode('utf-8')
        self._prp_admin_root.schedule_after_tx('RESTART_POPT', self._do_restart)
        return json.dumps({"status": "ok", "action": "restart"}).encode('utf-8')

    def _handle_reboot(self, req):
        return self._start_power_action('reboot', 'REBOOT', self._do_reboot)

    def _handle_shutdown(self, req):
        return self._start_power_action('shutdown', 'SHUTDOWN', self._do_shutdown)

    def _start_power_action(self, action, name, do_func):
        # Antwort kommt asynchron aus dem Prüf-Thread -> execute_sub_op darf nichts senden
        seq, sub_op_id = self._request_seq, self._sub_op_id
        self._response_sent = True
        import threading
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
    def _do_restart():
        try:
            os.execl(sys.executable, sys.executable, *sys.argv)
        except OSError as e:
            logger.error(f"AdminSystem: Neustart (execl {sys.executable!r}) fehlgeschlagen: {e}")

    @classmethod
    def _do_reboot(cls):
        cls._run_power_command('reboot')

    @classmethod
    def _do_shutdown(cls):
        cls._run_power_command('shutdown')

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
    OPS_LOGIN_REQUIRED  = frozenset({'restart', 'reboot', 'shutdown', 'run'})
    OPS_SIGNED_REQUIRED = frozenset({'run'})

    def _check_access(self, op):
        """ -> None wenn erlaubt, sonst Grund (Klartext für die Antwort) """
        if op in self.OPS_LOGIN_REQUIRED and not self._prp_admin_root.remote_logged_in:
            return "login required"
        if op in self.OPS_SIGNED_REQUIRED and not self._signed:
            return "signed request required (PoPT >= 2.127.15)"
        return None

    # == RUN_COMMAND (S1, N41)
    # Standardmäßig AUS. Freigabe nur lokal in den PRP-Einstellungen (prp_cfg):
    #   admin_run_cmd           = True/False
    #   admin_run_cmd_whitelist = ['uptime', '/usr/bin/df', ...]  (erstes Wort des Befehls)
    # Leere Whitelist = nichts erlaubt; '*' = alles erlaubt (bewusste Entscheidung des Betreibers).
    # Ein Name ohne Pfad gilt nur für einen Aufruf ohne Pfad, ein Eintrag mit Pfad nur für genau diesen Pfad.
    # Nie über eine Shell (keine Pipes/Umleitungen/Verkettung), läuft in eigenem Thread,
    # Ausgabe wird für die Funkstrecke gekürzt.
    RUN_CMD_ALL        = '*'
    # Stehen diese in der Whitelist, ist faktisch jeder Befehl erlaubt (Argumente sind frei)
    RUN_CMD_RISKY      = frozenset({
        'sh', 'bash', 'dash', 'zsh', 'ksh', 'csh', 'tcsh', 'fish', 'busybox', 'cmd', 'cmd.exe',
        'powershell', 'powershell.exe', 'pwsh', 'python', 'python3', 'python2', 'perl', 'ruby', 'php',
        'node', 'lua', 'tclsh', 'wish', 'awk', 'gawk', 'mawk', 'sed', 'env', 'find', 'xargs', 'sudo',
        'su', 'doas', 'nohup', 'timeout', 'nice', 'ionice', 'strace', 'gdb', 'vi', 'vim', 'less',
        'more', 'man', 'git', 'tar', 'zip', 'rsync', 'ssh', 'scp', 'curl', 'wget', 'nc', 'socat',
        'docker', 'systemctl', 'crontab', 'at', 'make', 'cp', 'mv', 'dd', 'tee', 'install', 'chmod',
    })
    RUN_CMD_TIMEOUT    = 30
    RUN_CMD_MAX_OUTPUT = 2000   # Zeichen

    @staticmethod
    def run_command_policy():
        """ -> (enabled: bool, whitelist: list[str]) """
        from cfg.popt_config import POPT_CFG
        cfg = POPT_CFG.prp_cfg or {}
        enabled   = bool(cfg.get('admin_run_cmd', False))
        whitelist = [str(c).strip() for c in cfg.get('admin_run_cmd_whitelist', []) if str(c).strip()]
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
        if cls.RUN_CMD_ALL not in whitelist and not cls.is_whitelisted(args[0], whitelist):
            return None, f"cmd '{os.path.basename(args[0])}' not in whitelist"
        return args, None

    @staticmethod
    def is_whitelisted(prog: str, whitelist) -> bool:
        """ Nur exakte Treffer (früher reichte der Dateiname: 'uptime' erlaubte auch /beliebig/uptime).
        Ein Name ohne Pfad passt so nur auf einen Aufruf ohne Pfad, ein Pfad nur auf genau diesen Pfad. """
        return prog in whitelist

    @classmethod
    def risky_entries(cls, whitelist) -> list:
        """ Einträge, die faktisch alles freigeben ('*', Shells, Interpreter, Werkzeuge mit Befehlsausführung) """
        risky = []
        for w in whitelist:
            name = os.path.basename(str(w).replace('\\', '/')).lower()
            if w == cls.RUN_CMD_ALL or name in cls.RUN_CMD_RISKY or name.startswith('python'):
                risky.append(w)
        return risky

    def _handle_run_command(self, req):
        cmd = str(req.get('cmd', '')).strip()
        args, reason = self.check_run_command(cmd)
        if args is None:
            logger.warning(f"AdminSystem [{self._uid}]: RUN_COMMAND abgelehnt: {reason} ({cmd!r})")
            return json.dumps({"status": "error", "reason": reason}).encode('utf-8')

        logger.warning(f"AdminSystem [{self._uid}]: RUN_COMMAND von {self._prp_admin_root.remote_key}: {args!r}")
        # Antwort kommt asynchron aus dem Thread -> execute_sub_op darf nichts senden
        seq, sub_op_id = self._request_seq, self._sub_op_id
        self._response_sent = True
        import threading
        threading.Thread(target=self._run_command_thread, args=(args, seq, sub_op_id),
                         name='PRP-Admin-RunCmd', daemon=True).start()
        return b''

    def _run_command_thread(self, args, seq, sub_op_id):
        try:
            result = subprocess.run(args, capture_output=True, timeout=self.RUN_CMD_TIMEOUT, shell=False)
            output = result.stdout.decode('utf-8', errors='replace')
            if result.stderr:
                output += '\nSTDERR:\n' + result.stderr.decode('utf-8', errors='replace')
            truncated = len(output) > self.RUN_CMD_MAX_OUTPUT
            resp = {"status": "ok", "output": output[:self.RUN_CMD_MAX_OUTPUT], "rc": result.returncode}
            if truncated:
                resp['truncated'] = True
        except subprocess.TimeoutExpired:
            resp = {"status": "error", "reason": f"Timeout ({self.RUN_CMD_TIMEOUT}s)"}
        except (OSError, ValueError) as e:
            resp = {"status": "error", "reason": str(e)}
        try:
            self._prp_admin_root.send_response(json.dumps(resp).encode('utf-8'), sub_op_id=sub_op_id, seq=seq)
        except (AttributeError, TypeError, OSError) as e:
            logger.error(f"AdminSystem [{self._uid}]: RUN_COMMAND Antwort fehlgeschlagen: {e}")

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
