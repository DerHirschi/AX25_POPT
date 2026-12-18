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

    # == Restart/Reboot/Shutdown (B4)
    # Die Antwort wird normal gesendet; die Aktion läuft erst, wenn die Antwort raus und von
    # der Gegenstelle bestätigt ist (bzw. nach Timeout). Kein sleep im Port-Thread.
    def _handle_restart(self, req):
        self._prp_admin_root.schedule_after_tx('RESTART_POPT', self._do_restart)
        return json.dumps({"status": "ok", "action": "restart"}).encode('utf-8')

    def _handle_reboot(self, req):
        self._prp_admin_root.schedule_after_tx('REBOOT', self._do_reboot)
        return json.dumps({"status": "ok", "action": "reboot"}).encode('utf-8')

    def _handle_shutdown(self, req):
        self._prp_admin_root.schedule_after_tx('SHUTDOWN', self._do_shutdown)
        return json.dumps({"status": "ok", "action": "shutdown"}).encode('utf-8')

    @staticmethod
    def _do_restart():
        os.execl(sys.executable, sys.executable, *sys.argv)

    @staticmethod
    def _do_reboot():
        if sys.platform == 'win32':
            subprocess.run(['shutdown', '/r', '/t', '1'], check=False)
        elif sys.platform == 'darwin':
            subprocess.run(['sudo', 'shutdown', '-r', 'now'], check=False)
        else:
            subprocess.run(['sudo', 'reboot'], check=False)

    @staticmethod
    def _do_shutdown():
        if sys.platform == 'win32':
            subprocess.run(['shutdown', '/s', '/t', '1'], check=False)
        elif sys.platform == 'darwin':
            subprocess.run(['sudo', 'shutdown', '-h', 'now'], check=False)
        else:
            subprocess.run(['sudo', 'poweroff'], check=False)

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

    # == RUN_COMMAND (S1)
    # Standardmäßig AUS. Freigabe nur lokal in den PRP-Einstellungen (prp_cfg):
    #   admin_run_cmd           = True/False
    #   admin_run_cmd_whitelist = ['uptime', 'df', ...]  (erstes Wort des Befehls)
    # Leere Whitelist bei aktivierter Option = alle Befehle erlaubt (bewusste Entscheidung des Betreibers).
    # Nie über eine Shell (keine Pipes/Umleitungen/Verkettung), läuft in eigenem Thread,
    # Ausgabe wird für die Funkstrecke gekürzt.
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
        prog = os.path.basename(args[0])
        if whitelist and args[0] not in whitelist and prog not in whitelist:
            return None, f"cmd '{prog}' not in whitelist"
        return args, None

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
