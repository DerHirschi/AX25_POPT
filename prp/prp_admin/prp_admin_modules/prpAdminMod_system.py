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

    def _handle_restart(self, req):
        resp = json.dumps({"status": "ok", "action": "restart"}).encode('utf-8')
        self.send_response(resp, sub_op_id=9)
        time.sleep(0.5)
        os.execl(sys.executable, sys.executable, *sys.argv)
        return b''

    def _handle_reboot(self, req):
        resp = json.dumps({"status": "ok", "action": "reboot"}).encode('utf-8')
        self.send_response(resp, sub_op_id=10)
        time.sleep(0.5)
        if sys.platform == 'win32':
            subprocess.run(['shutdown', '/r', '/t', '1'], check=False)
        elif sys.platform == 'darwin':
            subprocess.run(['sudo', 'shutdown', '-r', 'now'], check=False)
        else:
            subprocess.run(['sudo', 'reboot'], check=False)
        return b''

    def _handle_shutdown(self, req):
        resp = json.dumps({"status": "ok", "action": "shutdown"}).encode('utf-8')
        self.send_response(resp, sub_op_id=11)
        time.sleep(0.5)
        if sys.platform == 'win32':
            subprocess.run(['shutdown', '/s', '/t', '1'], check=False)
        elif sys.platform == 'darwin':
            subprocess.run(['sudo', 'shutdown', '-h', 'now'], check=False)
        else:
            subprocess.run(['sudo', 'poweroff'], check=False)
        return b''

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

    @staticmethod
    def _handle_run_command(req):
        cmd = req.get('cmd', '')
        if not cmd:
            return json.dumps({"status": "error", "reason": "cmd fehlt"}).encode('utf-8')

        try:
            import shlex
            if sys.platform == 'win32':
                args = cmd
            else:
                args = shlex.split(cmd)
            result = subprocess.run(args, capture_output=True, timeout=30, shell=isinstance(args, str))
            output = result.stdout.decode('utf-8', errors='replace')
            if result.stderr:
                output += '\nSTDERR:\n' + result.stderr.decode('utf-8', errors='replace')
            return json.dumps({"status": "ok", "output": output, "rc": result.returncode}).encode('utf-8')
        except subprocess.TimeoutExpired:
            return json.dumps({"status": "error", "reason": "Timeout (30s)"}).encode('utf-8')
        except (OSError, ValueError) as e:
            return json.dumps({"status": "error", "reason": str(e)}).encode('utf-8')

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
