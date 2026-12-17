from cli.cli_main.cliMain import DefaultCLI


class NetRomCLI(DefaultCLI):
    cli_name = 'NETROM'
    service_cli = True
    prefix = b''
    sw_id = 'NetRom'
    can_sidestop = False
    new_aprs_msg_noty = False

    def init(self):
        self._state_index = 0

    def cli_exec(self, inp=b''):
        data = bytes(inp or b'')
        if not data:
            return ''
        conn = getattr(self, '_connection', None)
        router = None
        try:
            ph = getattr(conn, '_popt_handler', None)
            engine = ph.get_routing_engine() if ph and hasattr(ph, 'get_routing_engine') else None
            router = getattr(engine, 'netrom', None)
        except Exception:
            router = None
        if conn is not None and router is not None and hasattr(router, 'handle_conn_data'):
            try:
                router.handle_conn_data(conn, data)
            except Exception:
                pass
        return ''

    def exec_cmd(self):
        return ''

    def cli_cron(self):
        return

    def _baycom_auto_login(self):
        return False
