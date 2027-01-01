import argparse
import os
import sys

# P4: the frozen exe works in its own folder - before the first cfg import (the data paths are relative)
from core.frozen_workdir import enter_exe_folder, show_and_exit
_WORKDIR_ERROR = enter_exe_folder()
if _WORKDIR_ERROR:
    show_and_exit(_WORKDIR_ERROR)

# CONFIG-86: the log files, handlers and exception hooks - before every other PoPT import (they log while loading)
from cfg.logger_config import setup_logging  # noqa: E402  (after the working folder, P4)
setup_logging('remote' if '--remote' in sys.argv[1:] else 'popt')     # R71: --remote has its own main log

from cfg.cfg_fnc import init_dir_struct  # noqa: E402  (after the working folder, P4)
from cfg.constant import VER, POPT_BANNER_LINES, CONSOLE_LOG
from cfg.logger_config import logger, LOG_BOOK
from cfg.popt_config import POPT_CFG
from fnc.os_fnc import is_windows, is_macos

# Default for PoPT.py: start with GUI. Without GUI: --nogui or environment POPT_NOGUI=1
GUI = True
ENV_NOGUI = 'POPT_NOGUI'


def parse_args(argv=None, nogui_default=None):
    if nogui_default is None:
        nogui_default = os.environ.get(ENV_NOGUI, '').strip().lower() in ('1', 'true', 'yes', 'on')
    parser = argparse.ArgumentParser(prog='PoPT', description=f"PoPT {VER} - AX.25 packet radio terminal/node",
                                     epilog=EXIT_CODES_HELP, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--nogui', action='store_true', default=nogui_default,
                        help=f"run the core without GUI (server). Also: environment {ENV_NOGUI}=1")
    parser.add_argument('--start-blocked', action='store_true',
                        help="without GUI: all ports ignore incoming connections for this run (not saved). "
                             "Release: restart without --start-blocked; then the saved incoming mode of the "
                             "security center applies. A restart of PoPT (menu, PRP, service) keeps it")
    parser.add_argument('--release-ports', action='store_true',
                        help="release the ports of a PoPT started with --start-blocked (runs while PoPT runs; the "
                             "saved incoming mode applies then; asks or --yes when that opens the station). "
                             "Windows: whoever may write data/ can release")
    parser.add_argument('--remote', action='store_true',
                        help="remote GUI: connect this window to a PoPT on another computer (asks host, call and "
                             "password); no core of its own, so it runs next to a local PoPT")
    # N200: the start choice (local or a stored remote session) of a GUI start; --start-local skips it
    parser.add_argument('--start-local', action='store_true',
                        help="GUI start: start this station at once, without the start choice (local or remote "
                             "session; for autostart and shortcuts). A restart of PoPT always starts locally")
    parser.add_argument('--remote-start', action='store_true', help=argparse.SUPPRESS)  # N200: menu switch, internal
    parser.add_argument('--no-prompt', action='store_true',
                        help="without GUI in a terminal: no console prompt ([B] quit, [G] start GUI, [S] status), "
                             "for scripts")
    parser.add_argument('--heartbeat', type=int, default=None, metavar='MIN',
                        help="without GUI: status line in the log every MIN minutes (default 15, 0 = off)")
    setup = parser.add_argument_group('first setup without GUI (with --nogui or a console tool)')
    setup.add_argument('--setup', action='store_true',
                       help="run the console setup (also if done before); with --nogui PoPT starts afterwards, "
                            "with a console tool (e.g. --add-port) it only sets up and runs the tool")
    setup.add_argument('--call', help="sysop call")
    setup.add_argument('--name', help="--setup: sysop name; --add-station: name of the new station")
    setup.add_argument('--locator', help="locator")
    setup.add_argument('--qth', help="QTH")
    setup.add_argument('--lang', help="language, e.g. DE or EN")
    setup.add_argument('--cli', type=str.upper, choices=('SYSOP', 'NODE', 'BOX'), default=None,
                       help="--setup: CLI of the new station (default SYSOP); --add-station: required")
    setup.add_argument('--regio', default=None, metavar='H-ADR',
                       help="--setup/--add-station with --cli BOX: the region of the box, hierarchical address like "
                            "#HH.DEU.EU (the BBS call becomes the station's call)")
    tools = parser.add_argument_group('console tools (run instead of PoPT and exit; stop PoPT first)')
    tools.add_argument('--export-cfg', metavar='FILE', help="export the configuration (JSON, without secrets)")
    tools.add_argument('--import-cfg', metavar='FILE', help="import a configuration export (backup first)")
    tools.add_argument('--sections', metavar='A,B', help="export/import only these sections, e.g. stations,ports")
    tools.add_argument('--replace', action='store_true', help="import: replace the sections instead of merging")
    tools.add_argument('--dry-run', action='store_true',
                       help="--import-cfg, --add-station, --node, --node-link, --telnet-mode, --block, --remote-lock, "
                            "--converse-*, --set-cfg, --set-rights, --default-level, --rights-block: only show what "
                            "would change (the other tools have no trial run and refuse it)")
    tools.add_argument('--local', action='store_true',
                       help="import: also local fields (programs, listeners, protection); terminal only, asks first")
    tools.add_argument('--with-secrets', action='store_true', help="export: include passwords/tokens")
    tools.add_argument('--get-cfg', metavar='PATH', default=None,
                       help="show one setting or a part of the configuration as JSON (secrets masked), "
                            "e.g. port_cfgs.0.parm_T1_hold_total")
    tools.add_argument('--set-cfg', nargs=2, metavar=('PATH', 'VALUE'), default=None,
                       help="change one setting that has no field of its own here, checked like in the settings "
                            "(not: local only sections, secrets, listeners, programs, paths); a list as JSON or "
                            "a,b,c; shows old -> new")
    tools.add_argument('--set-password', metavar='CALL', help="set the login password of CALL (asks, no echo)")
    tools.add_argument('--for', dest='pw_for', choices=('prp', 'sys', 'telnet', 'web'), default=None,
                       help="--set-password: PRP-Admin login (default; stored as a hash), SYS login of the CLI, "
                            "Telnet port login or System-Web login (with --role)")
    tools.add_argument('--role', dest='pw_role', choices=('admin', 'operator', 'viewer'), default=None,
                       help="--set-password --for web: System-Web role of CALL (default: the role it has); "
                            "password 10 to 128 characters, for admin at least 12")
    tools.add_argument('--clear', dest='pw_clear', action='store_true',
                       help="--set-password CALL --for web|prp|sys|telnet --clear: remove the password (web: and the "
                            "role; telnet: access off); asks")
    tools.add_argument('--yes', dest='pw_yes', action='store_true',
                       help="--clear/--extproc and openings (--telnet-mode call, --block off, --remote-lock off, "
                            "--converse-listen/--converse-host with an open bind, new rights, a higher default level, "
                            "--rights-block remove) without asking")
    tools.add_argument('--password-stdin', action='store_true',
                       help="--set-password/--notify-telegram: read the password/token from the first line of stdin")
    tools.add_argument('--add-station', metavar='CALL', default=None,
                       help="add a station with --cli NODE|BOX|SYSOP [--name N] [--port ID[,ID]] [--dry-run]")
    tools.add_argument('--port', dest='station_ports', metavar='ID[,ID]', default='',
                       help="--add-station: the station answers on these existing ports")
    tools.add_argument('--set-level', nargs=2, metavar=('CALL', 'LEVEL'), default=None,
                       help="set the rights level of CALL; factory levels: " + _level_names()
                            + " (own levels of the rights tab too)")
    # L-R1/L-R3 (DEV-Rechte, core/console_rights.py): take back access and lock remote control without GUI
    tools.add_argument('--telnet-mode', nargs=2, metavar=('CALL', 'off|call|password'), default=None,
                       help="Telnet access mode of CALL (password: needs a Telnet password) [--dry-run]")
    tools.add_argument('--block', nargs=2, metavar=('CALL', 'on|off'), default=None,
                       help="block CALL (no remote access, as in the rights tab; never an own call) [--dry-run]")
    tools.add_argument('--set-rights', metavar='CALL', default=None,
                       help="own rights of exactly this call (as 'Custom' in the rights tab) with --no-login and/or "
                            "--with-login; a new right asks first (or --yes)")
    tools.add_argument('--no-login', dest='rights_no_login', metavar='A,B', default=None,
                       help="--set-rights: rights without login (CLI commands, functions; '-' none)")
    tools.add_argument('--with-login', dest='rights_with_login', metavar='A,B', default=None,
                       help="--set-rights: rights only after the SYS/PRP login ('-' none)")
    tools.add_argument('--default-level', metavar='LEVEL', default=None,
                       help="level of every station without own rights; a higher one asks first (or --yes)")
    tools.add_argument('--rights-block', nargs=2, metavar=('CALL[,CALL]', 'add|remove'), default=None,
                       help="rights block list (remote access, PRP, telnet, web); never an own call; remove asks")
    tools.add_argument('--remote-lock', choices=('on', 'off'), default=None,
                       help="lock remote control for all connections (SYS/PRP login, sysop rights) [--dry-run]")
    tools.add_argument('--bbs-partner', metavar='CALL,PORT[,HOST,UDP_PORT]', default=None,
                       help="add or change a BBS forward partner (AXIP: host and UDP port)")
    tools.add_argument('--web', nargs=2, metavar=('sys|bbs|gui', 'on|off'), default=None,
                       help="switch the System-Web, the BBS-Web or the remote GUI listener on or off (with the "
                            "next start; local only)")
    tools.add_argument('--web-port', type=int, metavar='N', default=None, help="--web: listener port (1-65535)")
    tools.add_argument('--web-host', metavar='HOST', default=None,
                       help="--web: bind address, e.g. 0.0.0.0 (System-Web: loopback only; remote GUI: other than "
                            "loopback only with --web-tls); stored only if the listener could start")
    tools.add_argument('--web-tls', metavar='CERT,KEY|off', default=None,
                       help="--web: TLS certificate and key (PEM files), or off (not for the System-Web)")
    tools.add_argument('--web-step-up', choices=('on', 'off'), default=None,
                       help="--web gui: a remote admin enters the password again before secrets are shown "
                            "(10 minutes per login; default off)")
    tools.add_argument('--web-remote-system', choices=('on', 'off'), default=None,
                       help="--web gui: a remote admin may use programs, files and paths of this computer "
                            "(default off; switch it on only when needed)")
    tools.add_argument('--web-secrets-plain', choices=('on', 'off'), default=None,
                       help="--web gui: a remote admin sees secrets also without TLS (default off; passwords and "
                            "tokens then go through the network unencrypted - only in a network you trust)")
    tools.add_argument('--node', metavar='on|off', choices=('on', 'off'), default=None,
                       help="switch the NET/ROM node on or off (with the next start; local only)")
    tools.add_argument('--node-call', metavar='CALL', default=None,
                       help="--node: node call, a station with CLI NODE (default: the only one)")
    tools.add_argument('--node-alias', metavar='ALIAS', default=None, help="--node: node alias, up to 6 characters")
    tools.add_argument('--node-link', nargs=2, metavar=('add|del', 'CALL,PORT[,TYPE[,HOST,UDP_PORT]]'), default=None,
                       help="add or remove a NET/ROM neighbour (TYPE N | N+ | N- | I | F, default N; HOST,UDP_PORT "
                            "on an AXIP port; del: CALL,PORT removes the link of that call on that port, whatever its type)")
    tools.add_argument('--node-qual', metavar='Q', default=None,
                       help="--node-link add with TYPE N-: fixed quality 10-255")
    tools.add_argument('--converse-host', metavar='on|off', choices=('on', 'off'), default=None,
                       help="switch the converse host links on or off (with the next start; local only)")
    tools.add_argument('--converse-link', nargs=2, metavar=('add|del', 'SPEC'), default=None,
                       help="add or remove a converse host link: add NAME,CALL,l2|l4|accept[,PORT], "
                            "NAME,[CALL],accept,[PORT],HOST or NAME,[CALL],tcp,HOST,TCP_PORT[,PORT]; del NAME")
    tools.add_argument('--converse-via', metavar='DIGI[,DIGI]', default=None,
                       help="--converse-link add with mode l2 (or tcp with --converse-fallback l2): digipeaters")
    tools.add_argument('--converse-fallback', metavar='l2|l4', choices=('l2', 'l4'), default=None,
                       help="--converse-link add with mode tcp: dialed when TCP fails")
    tools.add_argument('--converse-to-radio', action='store_true',
                       help="--converse-link add with mode tcp (or accept with HOST): lines of this partner may "
                            "go to radio")
    tools.add_argument('--converse-listen', metavar='on|off', choices=('on', 'off'), default=None,
                       help="switch the converse TCP server for host links on or off (default 127.0.0.1:3600)")
    tools.add_argument('--converse-bind', metavar='IP', default=None, help="--converse-listen: bind address")
    tools.add_argument('--converse-port', type=int, metavar='N', default=None,
                       help="--converse-listen: TCP port (1-65535)")
    tools.add_argument('--add-port', nargs='?', const='', default=None, metavar='TYPE,P1,P2[,NAME]',
                       help="add a port: AXIP,0.0.0.0,10093 | KISSTCP,127.0.0.1,8001 | "
                            "KISSSER,/dev/ttyUSB0,9600 | MESHTASTIC,host|device,4403 | MESHCORE,host|device,5000 | "
                            "TELNET[,HOST,PORT] | AX25KERNEL,ax0[,NAME] | TNC2EMU,RADIO|intern,tcp:PORT|pty:[LINK]|serial:DEV[:BAUD]"
                            "[,NAME[,CALL]] (without value: asks)")
    dw = parser.add_argument_group('Dire Wolf started by PoPT (run instead of PoPT and exit; stop PoPT first)')
    dw.add_argument('--extproc', metavar='PORT', default=None,
                    help="Dire Wolf for this KISSTCP port (asks; local only). Without --dw-conf PoPT writes the conf")
    dw.add_argument('--dw-exe', metavar='PATH', default='', help="--extproc: direwolf program (default: from PATH)")
    dw.add_argument('--dw-conf', metavar='FILE', default='', help="--extproc: own direwolf.conf instead")
    dw.add_argument('--dw-adevice', metavar='DEV', default='',
                    help="--extproc: sound card, e.g. plughw:1,0 (list: --dw-list-devices)")
    dw.add_argument('--dw-list-devices', action='store_true',
                    help="list the sound cards for --dw-adevice ('arecord -l', 'aplay -l'; no instance lock: "
                         "also while PoPT runs)")
    dw.add_argument('--dw-ptt', metavar='SPEC', default='',
                    help="--extproc: none | serial,DEVICE[,RTS|DTR] | gpio,PIN | cm108[,DEVICE]")
    dw.add_argument('--dw-modem', metavar='BAUD', default='',
                    help="--extproc: 300 | 1200 | 2400 | 4800 | 9600 (factory 1200)")
    dw.add_argument('--dw-ptt-invert', action='store_true', help="--extproc: PTT line inverted (serial or gpio PTT)")
    dw.add_argument('--dw-dcd', metavar='PIN|off', default='', help="--extproc: DCD LED on this GPIO pin (Linux only)")
    dw.add_argument('--dw-restart', metavar='on|off', default='',
                    help="--extproc: start it again after a crash (factory on)")
    dw.add_argument('--dw-autostart', action='store_true', help="--extproc: start it with PoPT (without it nothing starts Dire Wolf on its own)")
    notify = parser.add_argument_group('notifications (run instead of PoPT and exit; stop PoPT first)')
    notify.add_argument('--notify-telegram', metavar='CHAT_ID[,ID]',
                        help="set up Telegram for these chats (asks for the bot token, no echo) and switch on")
    notify.add_argument('--notify', choices=('on', 'off'), help="switch notifications on or off")
    notify.add_argument('--notify-test', action='store_true', help="send a test message to every enabled target")
    notify.add_argument('--status-report', action='store_true',
                        help="print the monthly report of the previous month to stdout (sends nothing; the "
                             "port/BBS/NET-ROM figures need the running PoPT: preview in the settings)")
    notify.add_argument('--month', metavar='YYYY-MM', help="--status-report: this month instead")
    args = parser.parse_args(argv)
    if args.local and not args.import_cfg:
        parser.error('--local needs --import-cfg')
    if args.month and not args.status_report:
        parser.error('--month needs --status-report')
    error = tool_option_error(args)
    if error:
        parser.error(error)         # rc 2, before anything starts (audit R42 Z13/Z14)
    if args.pw_for is None:
        args.pw_for = 'prp'
    return args


EXIT_CODES_HELP = """exit codes:
  0  done (PoPT ended normally, or the console tool did its work)
  1  --status-report: wrong --month
  2  error: wrong options, PoPT already running, a console tool failed or was refused
  3  the core could not start (see the log)
  4  restart requested (as a systemd service: the service manager starts PoPT again)"""

# console tools: only one per call (audit R42 Z14). The notification options are one tool together.
TOOLS = (('export_cfg', '--export-cfg'), ('import_cfg', '--import-cfg'), ('set_password', '--set-password'),
         ('add_port', '--add-port'), ('add_station', '--add-station'), ('set_level', '--set-level'),
         ('bbs_partner', '--bbs-partner'), ('web', '--web'), ('extproc', '--extproc'),
         ('dw_list_devices', '--dw-list-devices'), ('release_ports', '--release-ports'), ('node', '--node'),
         ('node_link', '--node-link'),
         ('telnet_mode', '--telnet-mode'), ('block', '--block'), ('remote_lock', '--remote-lock'),
         ('converse_host', '--converse-host'), ('converse_link', '--converse-link'),
         ('converse_listen', '--converse-listen'),
         ('set_rights', '--set-rights'), ('default_level', '--default-level'), ('rights_block', '--rights-block'),
         ('status_report', '--status-report'), ('notify_telegram', '--notify-telegram'), ('notify', '--notify'),
         ('notify_test', '--notify-test'), ('get_cfg', '--get-cfg'), ('set_cfg', '--set-cfg'))
NOTIFY_TOOLS = ('notify_telegram', 'notify', 'notify_test')
# extra options and the tools they go with (audit R42 Z13); alone they started PoPT as if not given
EXTRA_OPTS = (('pw_clear', '--clear', ('set_password',)), ('pw_role', '--role', ('set_password',)),
              ('pw_for', '--for', ('set_password',)),
              ('pw_yes', '--yes', ('set_password', 'extproc', 'telnet_mode', 'block', 'remote_lock',
                                    'converse_host', 'converse_listen', 'set_rights', 'default_level', 'rights_block',
                                    'release_ports')),
              ('rights_no_login', '--no-login', ('set_rights',)),
              ('rights_with_login', '--with-login', ('set_rights',)),
              ('station_ports', '--port', ('add_station',)),
              ('dry_run', '--dry-run', ('import_cfg', 'add_station', 'node', 'node_link', 'telnet_mode', 'block',
                                        'remote_lock', 'converse_host', 'converse_link', 'converse_listen',
                                        'set_cfg', 'set_rights', 'default_level', 'rights_block')),
              ('sections', '--sections', ('export_cfg', 'import_cfg')), ('replace', '--replace', ('import_cfg',)),
              ('with_secrets', '--with-secrets', ('export_cfg',)),
              ('password_stdin', '--password-stdin', ('set_password', 'notify_telegram')),
              ('web_port', '--web-port', ('web',)), ('web_host', '--web-host', ('web',)),
              ('web_tls', '--web-tls', ('web',)), ('web_step_up', '--web-step-up', ('web',)),
              ('web_remote_system', '--web-remote-system', ('web',)),
              ('web_secrets_plain', '--web-secrets-plain', ('web',)),
              ('local', '--local', ('import_cfg',)),
              ('node_call', '--node-call', ('node',)), ('node_alias', '--node-alias', ('node',)),
              ('node_qual', '--node-qual', ('node_link',)), ('converse_via', '--converse-via', ('converse_link',)),
              ('converse_fallback', '--converse-fallback', ('converse_link',)),
              ('converse_to_radio', '--converse-to-radio', ('converse_link',)),
              ('converse_bind', '--converse-bind', ('converse_listen',)),
              ('converse_port', '--converse-port', ('converse_listen',)))


def _level_names() -> str:
    try:
        from cfg.default_config import getNew_RightLevelTab
        return ', '.join(level for level in getNew_RightLevelTab() if level != 'telnet_guest')
    except Exception:       # noqa: only the help text
        return 'see the rights tab'


def _given(args, dest) -> bool:
    value = getattr(args, dest, None)
    if dest in ('add_port', 'extproc', 'web_port', 'web_host', 'web_tls', 'web_step_up', 'web_remote_system',
                'web_secrets_plain',
                'node_call', 'node_alias', 'node_qual', 'converse_bind', 'converse_port', 'get_cfg'):
        return value is not None
    return bool(value)


def tool_option_error(args) -> str:
    """ '' or the usage error: more than one console tool, an extra option without its tool, --dry-run with a
        tool that has no trial run, --dw-* without --extproc (audit R42 Z13/Z14) """
    tools = [(dest, opt) for dest, opt in TOOLS if _given(args, dest)]
    distinct = {('notify' if dest in NOTIFY_TOOLS else dest) for dest, _opt in tools}
    if len(distinct) > 1:
        return 'only one console tool per call: ' + ', '.join(opt for _dest, opt in tools)
    tool = tools[0][0] if tools else None
    for dest, opt, owners in EXTRA_OPTS:
        if not _given(args, dest) or tool in owners:
            continue
        if dest == 'dry_run' and tool:
            return f"--dry-run: {dict(TOOLS)[tool]} has no trial run (it would write), leave out --dry-run"
        return f"{opt} only goes with " + ' or '.join(dict(TOOLS)[owner] for owner in owners)
    if getattr(args, 'pw_clear', False) and tool == 'set_password' and getattr(args, 'pw_for', None) is None:
        # CORE>RECHTE-1 MUSS: a removal never depends on the default target (--for prp), name it
        return '--clear needs --for web|prp|sys|telnet'
    if _dw_options(args) and tool != 'extproc':
        return f"--{_dw_options(args)[0].replace('_', '-')} only goes with --extproc PORT"
    return ''


SETUP_OPTS = ('setup', 'call', 'name', 'locator', 'qth', 'lang', 'cli', 'regio')


def setup_opts_lost(args, gui: bool, tool: bool) -> list:
    """ Console setup options that a GUI start would pass over: the GUI start opens the setup wizard,
    which does not read them (PLAN-HEADLESS>CORE-7). [] when they are used (--nogui or a console tool). """
    if not gui or tool:
        return []
    return ['--' + opt for opt in SETUP_OPTS if getattr(args, opt, None)]


def _dw_options(args) -> list:
    """ --dw-* options given (they only go with --extproc) """
    return [opt for opt in ('dw_exe', 'dw_conf', 'dw_adevice', 'dw_ptt', 'dw_autostart', 'dw_modem', 'dw_ptt_invert',
                            'dw_dcd', 'dw_restart') if getattr(args, opt, None)]


def has_console_tool(args):
    return bool(args.export_cfg or args.import_cfg or args.set_password or args.add_port is not None
                or args.bbs_partner or args.add_station or args.web or args.web_port is not None
                or args.web_host is not None or args.web_tls is not None or args.web_step_up is not None
                or args.web_remote_system is not None or args.web_secrets_plain is not None
                or args.extproc is not None or _dw_options(args)
                or args.set_level or args.node or args.node_link or args.telnet_mode or args.block or args.remote_lock
                or args.dw_list_devices or args.release_ports
                or args.converse_host or args.converse_link or args.converse_listen
                or args.get_cfg is not None or args.set_cfg
                or args.set_rights or args.default_level or args.rights_block
                or args.notify_telegram or args.notify or args.notify_test or args.status_report)


def run_console_tools(args):
    """ Console tools instead of the start. Returns the exit code or None (no tool chosen) """
    if args.export_cfg or args.import_cfg:
        from core.console_cfg import export_cfg, import_cfg
        if args.import_cfg:
            return import_cfg(POPT_CFG, args.import_cfg, sections=args.sections, replace=args.replace,
                              dry_run=args.dry_run, local=args.local)
        return export_cfg(POPT_CFG, args.export_cfg, sections=args.sections, with_secrets=args.with_secrets)
    if args.get_cfg is not None or args.set_cfg:
        from core.console_cfg import get_cfg, set_cfg
        if args.set_cfg:
            return set_cfg(POPT_CFG, args.set_cfg[0], args.set_cfg[1], dry_run=args.dry_run)
        return get_cfg(POPT_CFG, args.get_cfg)
    if args.set_password:
        from core.console_access import run_clear_web, run_set_password
        if args.pw_clear:
            if args.pw_for not in ('web', 'prp', 'sys', 'telnet') or args.pw_role is not None:
                print("--clear only goes with --for web|prp|sys|telnet (and without --role)")
                return 2
            if args.pw_for != 'web':
                from core.console_rights import run_clear_password
                return run_clear_password(args.set_password, args.pw_for, yes=args.pw_yes)
            return run_clear_web(args.set_password, yes=args.pw_yes)
        return run_set_password(args.set_password, args.pw_for, from_stdin=args.password_stdin,
                                role=args.pw_role)
    if args.add_port is not None:
        from core.console_port import run_add_port
        return run_add_port(POPT_CFG, args.add_port)
    if args.add_station:
        # H5 (CORE>CLI-10): local only, audit line in the module
        from core.console_station import run_add_station
        return run_add_station(POPT_CFG, args.add_station, cli=args.cli, name=args.name or '',
                               ports=args.station_ports, dry_run=args.dry_run, regio=args.regio or '')
    if args.set_level:
        from core.console_access import run_set_level
        return run_set_level(*args.set_level)
    if args.set_rights or args.default_level or args.rights_block:
        # L-R2/L-R4 (DEV-Rechte, R43): local only, saved at once, the module audits each change
        from core import console_rights
        if args.set_rights:
            return console_rights.run_set_rights(args.set_rights, args.rights_no_login, args.rights_with_login,
                                                 dry_run=args.dry_run, yes=args.pw_yes)
        if args.default_level:
            return console_rights.run_default_level(args.default_level, dry_run=args.dry_run, yes=args.pw_yes)
        return console_rights.run_rights_block(*args.rights_block, dry_run=args.dry_run, yes=args.pw_yes)
    if args.telnet_mode or args.block or args.remote_lock:
        # L-R1/L-R3 (DEV-Rechte): local only, saved at once, the module audits each change
        from core import console_rights
        if args.telnet_mode:
            return console_rights.run_telnet_mode(*args.telnet_mode, dry_run=args.dry_run, yes=args.pw_yes)
        if args.block:
            return console_rights.run_block(*args.block, dry_run=args.dry_run, yes=args.pw_yes)
        return console_rights.run_remote_lock(args.remote_lock, dry_run=args.dry_run, yes=args.pw_yes)
    if args.bbs_partner:
        # H4 (DEV-BBS af05449a): local only, the module audits each change
        try:
            from bbs.bbs_console_partner import run_bbs_partner
        except ImportError:
            print("--bbs-partner is not available in this build")
            return 2
        return run_bbs_partner(POPT_CFG, args.bbs_partner)
    if args.web:
        from core.console_web import run_web
        return run_web(POPT_CFG, args.web[0], args.web[1], port=args.web_port, host=args.web_host,
                       tls=args.web_tls, step_up=args.web_step_up, remote_system=args.web_remote_system,
                       secrets_plain=args.web_secrets_plain)
    if args.web_port is not None or args.web_host is not None or args.web_tls is not None \
            or args.web_step_up is not None or args.web_remote_system is not None \
            or args.web_secrets_plain is not None:
        print("--web-port/--web-host/--web-tls/--web-step-up/--web-remote-system/--web-secrets-plain only go with "
              "--web sys|bbs|gui on|off")
        return 2
    if args.node:
        # K1 (Pi node audit): local only, the module checks like the GUI and audits
        from core.console_node import run_node
        return run_node(POPT_CFG, args.node, call=args.node_call, alias=args.node_alias, dry_run=args.dry_run)
    if args.node_link:
        from core.console_node import run_node_link
        return run_node_link(POPT_CFG, args.node_link[0], args.node_link[1], qual=args.node_qual,
                             dry_run=args.dry_run)
    if args.converse_host or args.converse_link or args.converse_listen:
        # K2 (Pi node audit, R43): local only, the module checks and audits
        from core import console_converse as cc
        if args.converse_host:
            return cc.run_host(POPT_CFG, args.converse_host, dry_run=args.dry_run, yes=args.pw_yes)
        if args.converse_link:
            return cc.run_link(POPT_CFG, args.converse_link[0], args.converse_link[1], via=args.converse_via,
                               fallback=args.converse_fallback, to_radio=args.converse_to_radio,
                               dry_run=args.dry_run)
        return cc.run_listen(POPT_CFG, args.converse_listen, bind=args.converse_bind, port=args.converse_port,
                             dry_run=args.dry_run, yes=args.pw_yes)
    if args.extproc is not None:
        from core.console_extproc import run_extproc
        return run_extproc(POPT_CFG, args.extproc, exe=args.dw_exe, conf=args.dw_conf, adevice=args.dw_adevice,
                           ptt=args.dw_ptt, autostart=args.dw_autostart, yes=args.pw_yes, modem=args.dw_modem,
                           restart=args.dw_restart, ptt_invert=args.dw_ptt_invert, dcd=args.dw_dcd)
    if _dw_options(args):
        print(f"--{_dw_options(args)[0].replace('_', '-')} only goes with --extproc PORT")
        return 2
    if args.status_report:
        from core import console_notify
        return console_notify.run_status_report(POPT_CFG, args.month)
    if args.notify_telegram or args.notify or args.notify_test:
        from core import console_notify
        rc = 0
        if args.notify_telegram:
            rc = console_notify.run_notify_telegram(POPT_CFG, args.notify_telegram, from_stdin=args.password_stdin)
        if not rc and args.notify:
            rc = console_notify.run_notify_switch(POPT_CFG, args.notify)
        if not rc and args.notify_test:
            rc = console_notify.run_notify_test(POPT_CFG)
        return rc
    return None


def _log_start():
    # Banner: console here, the main log file gets it from cfg/logger_config.write_log_banner()
    if CONSOLE_LOG:
        print('\n'.join(POPT_BANNER_LINES))
    if is_macos():
        os_name = 'MacOS'
    elif is_windows():
        os_name = 'Windows'
    else:
        os_name = 'Linux'
    logger.info(f"PoPT {VER}: starting ({os_name})")


def _mark_old_install(new_dirs: bool) -> bool:
    """
    Installations from before the 'first_setup' flag (afbfe37d) have stations or ports but no flag.
    They are set up already: set the flag quietly instead of showing the setup on every start
    (the old setup window set it on cancel; review R17b M1). True if the flag was set here.
    """
    if new_dirs or POPT_CFG.get_first_setup():
        return False
    if not (POPT_CFG.get_stat_CFG_keys() or POPT_CFG.get_port_CFGs()):
        return False
    POPT_CFG.set_first_setup(True)
    POPT_CFG.save_MAIN_CFG_to_file()
    logger.info("PoPT: existing stations/ports found, first setup marked as done (no setup wizard)")
    return True


def _first_start_wizard(stop_request=None):
    """ New first start wizard; if it fails to open, the old one keeps PoPT usable. """
    try:
        from gui.wizard.first_start_app import run_first_start
        if run_first_start(stop_request):
            logger.info("PoPT: first setup saved")
        else:
            logger.info("PoPT: first setup not saved (cancelled or failed), asked again on the next start")
    except Exception as ex:
        logger.error(f"First start wizard failed ({ex!r}), using the old setup window", exc_info=True)
        from setup_wizard.wguiSetup_app import SetupWizardAPP
        SetupWizardAPP()


def main(argv=None, nogui=None):
    """ Returns the exit code """
    args = parse_args(argv, nogui_default=nogui)
    gui  = GUI and not args.nogui
    _log_start()
    if gui:
        # R53: before the first Tk window (wizard, message box, main window): an old libXft ends the process on
        # a colour emoji glyph
        from gui.xft_emoji_guard import apply as xft_guard
        xft_guard()
    if not gui:
        logger.info("PoPT: no GUI (--nogui)")

    tool = has_console_tool(args)
    lost = setup_opts_lost(args, gui, tool)
    if lost:
        # stop before anything is set up: the values would be dropped without a word
        text = (f"PoPT: {' '.join(lost)} only work for the setup without GUI: add --nogui "
                f"(or a console tool such as --add-port). Nothing started.")
        print(text, file=sys.stderr)
        logger.error(text)
        return 2

    if args.remote:
        # R71 (N183): only the window, on a network client - no core, no instance lock (next to a local PoPT)
        return _run_remote(gui, tool)

    if args.dw_list_devices:
        # K14: reads 'arecord -l', no setup and no instance lock (also while PoPT runs; the log line is written)
        from core.console_extproc import run_list_devices
        return run_list_devices()

    if args.release_ports:
        # R44: works NEXT to the running PoPT (it takes the request), so no setup and no instance lock
        from core.console_release import run_release_ports
        return run_release_ports(yes=args.pw_yes)

    # ========================================
    # Checking/Init Directory's
    first_setup = init_dir_struct()  # Setting up Directory's
    # N200: the start choice (local or remote session) before the lock, the wizard and the core: no port is opened
    rc = _start_choice(args, gui, tool, first_setup)
    if rc == CHOICE_NOGUI:
        # PRIO 160 / GUI-247: "start without GUI" in the start choice - the rest of main() as with --nogui, in
        # this process (no port was opened before the choice, its Tk root is gone)
        gui = False
        _drop_tk_rests()
        logger.info("PoPT: no GUI (start choice)")
    elif rc is not None:
        return rc
    from core.instance_lock import InstanceLock, START_WAIT_S
    instance_lock = InstanceLock()
    # One PoPT per data directory (N49): console tools never run next to a PoPT (it would
    # write back), a second start stops before setup/core. The start waits a moment: a
    # restart may overlap the old process shortly (Windows: the new process starts before the old one ends).
    if not instance_lock.acquire(wait=0.0 if tool else START_WAIT_S):
        _refuse_second_start(instance_lock.holder_pid(), tool=tool, gui=gui)
        return 2
    try:
        return _run_locked(args, gui, tool, first_setup)
    finally:
        instance_lock.release()


def _run_remote(gui, tool) -> int:
    """ --remote: the connect dialog, then the main window on the network client; never with a console tool """
    if not gui or tool:
        text = "PoPT: --remote is the remote GUI: not with --nogui or a console tool. Nothing started."
        print(text, file=sys.stderr)
        logger.error(text)
        return 2
    init_dir_struct()
    from gui.remote_connect import remote_start
    remote_start.LOCAL_CHECK[:] = [_local_holder]       # N200: the remote window's way back to a local start
    return remote_start.run_remote()


def _local_holder() -> str:
    """ N200: '' when no local PoPT runs on this data directory, else its PID text ('?' unknown). The lock is taken
        and given back at once: the real start takes it again (a race only ends in the refusal of a second start) """
    from core.instance_lock import InstanceLock
    lock = InstanceLock()
    if lock.acquire(wait=0.0):
        lock.release()
        return ''
    return lock.holder_pid() or '?'


CHOICE_NOGUI = 'nogui'      # PRIO 160: _start_choice -> start without GUI


def _drop_tk_rests():
    """ PRIO 160: the Tk objects of the start choice (its variables, window cycles) are freed here in the main
        thread - the core's threads must never be the ones that drop them (Tcl: wrong thread) """
    import gc
    gc.collect()


def _gui_area_stored():
    """ PRIO 160: the stored remote GUI listener area (web.gui, normalised) and its start problem as the listener
        would see it (start_problem with the security system taken as running, the TLS key check) """
    from cfg.popt_config import POPT_CFG
    from cfg.web_cfg import GUI_AREA, clean_area_cfg
    from web.web_cfg import start_problem, uses_tls
    raw = (POPT_CFG.get_web_cfg() or {}).get(GUI_AREA)
    area = clean_area_cfg(GUI_AREA, raw if isinstance(raw, dict) else {})
    problem = start_problem(GUI_AREA, area, False, True, True)
    if not problem and uses_tls(area):
        from web.server import key_open_to_others
        if key_open_to_others(area['tls_key']):
            problem = 'TLS key file is readable for group/others (chmod 600)'
    return area, problem, uses_tls(area)


def _gui_runtime():
    """ PRIO 160: DEV-Core's layer "remote GUI on for this start" (SECURITY>KOORDINATION-719 MUSS 1-5), None
        while this build has none (then the start choice offers no switch on) """
    try:
        from web import gui_runtime
    except ImportError:
        return None
    return gui_runtime


def _nogui_offer(first_setup) -> dict:
    """ PRIO 160: what the start choice needs for "start without GUI" (gui/remote_connect/start_choice run_choice
        nogui=); the GUI side imports neither web nor the core (S2), so the checks are handed in here """
    from cfg.popt_config import POPT_CFG
    from gui.remote_connect import nogui_model as nm
    setup_missing = bool(first_setup) or not POPT_CFG.get_first_setup()
    try:
        area, problem, tls = _gui_area_stored()
        info = nm.info_of(area, problem, tls=tls)
    except Exception as ex:     # noqa: BLE001 - a broken config: no remote GUI, the start choice says why
        logger.warning(f"PoPT: remote GUI config not readable for the start choice ({type(ex).__name__})")
        area, info = {}, nm.info_of({}, unreadable=f'config not readable ({type(ex).__name__})')
    runtime = _gui_runtime()
    offer = {'info': info, 'setup_missing': setup_missing, 'chosen': []}
    offer['ready'] = lambda: _headless_ready(info, runtime)
    if runtime is not None and not setup_missing:
        def choice_problem(variant):
            why = runtime.choice_problem(variant)
            return _nogui_reason(runtime, why, info)

        def choose(variant):
            why = runtime.choose(variant)
            if not why:
                offer['chosen'].append(variant)
            return _nogui_reason(runtime, why, info)

        def effective(variant):
            eff = runtime.effective_area(area, variant)
            return nm.info_of(dict(eff, enabled=True), '', tls=tls)
        offer.update(choice_problem=choice_problem, choose=choose, effective=effective)
    return offer


def _nogui_reason(runtime, why, info) -> str:
    """ the layer's reasons as nogui_model knows them (own texts), others as they are """
    from gui.remote_connect import nogui_model as nm
    if not why:
        return ''
    if why == getattr(runtime, 'NO_ADMIN', None):
        return nm.NO_ADMIN
    if why == getattr(runtime, 'NOT_ON', None):
        return nm.OFF
    busy = str(getattr(runtime, 'PORT_BUSY', '') or '')
    if busy and why == busy.format(port=info.get('port')):
        return nm.PORT_BUSY
    if why == getattr(runtime, 'ALREADY_ON', None):
        return info.get('problem') or why
    return str(why)


def _headless_ready(info, runtime) -> str:
    """ SECURITY>KOORDINATION-719 MUSS 6: '' when a start without GUI has a remote GUI as stored - switched on,
        no start problem, an admin login (MUSS 5), the port free; else why. Never switches anything on. """
    from gui.remote_connect import nogui_model as nm
    if not nm.usable(info):
        return info.get('problem') or nm.OFF
    if runtime is not None and hasattr(runtime, 'headless_ready'):
        return _nogui_reason(runtime, runtime.headless_ready(), info)       # DEV-Core CORE-180: one check
    if runtime is not None and hasattr(runtime, 'admin_login_exists'):
        admin = runtime.admin_login_exists()
    else:
        from UserDB import rights_manager
        admin = bool(rights_manager.gui_admins())
    if not admin:
        return nm.NO_ADMIN
    from core.console_web import port_in_use
    host = info.get('host')
    if port_in_use('127.0.0.1' if host in nm.ANY_HOSTS else host, info.get('port')):
        return nm.PORT_BUSY
    return ''


def _start_choice(args, gui, tool, first_setup=False):
    """ N200: None = start locally (as before); else the exit code of the choice (closed: 0) or of the remote
        session (its menu "start locally": RESTART_RC, the new start is local). PRIO 160: CHOICE_NOGUI = start
        without GUI (args.nogui_remote: a remote GUI is expected to run then - SOLL 2) """
    if not gui or tool:
        return None
    from core import restart
    from gui.remote_connect import start_choice as sc
    from gui.remote_connect.connect_model import ProfileStore
    store = ProfileStore()
    store.load()
    why = sc.wanted(args, gui, tool, store, service=restart.under_service())
    if why:
        logger.debug(f"PoPT: no start choice ({why})")
        return None
    from gui.remote_connect import remote_start as rs
    rs.LOCAL_CHECK[:] = [_local_holder]
    tr, factory = rs.tr_of_config(), rs.net_factory()
    holder = _local_holder()
    offer = _nogui_offer(first_setup) if not holder else None
    picked = sc.run_choice(tr, store, factory, remote_start=args.remote_start, holder=holder, nogui=offer)
    if picked is None:
        logger.info("PoPT: start choice closed, nothing started")
        return 0
    kind, got = picked
    if kind == sc.LOCAL:
        logger.info("PoPT: start choice: this station")
        return None
    if kind == sc.HEADLESS:
        args.nogui_remote = bool(offer['chosen']) or not offer['ready']()
        logger.info(f"PoPT: start choice: this station without GUI"
                    f"{' (remote GUI on for this start: ' + offer['chosen'][-1] + ')' if offer['chosen'] else ''}")
        return CHOICE_NOGUI
    logger.info("PoPT: start choice: remote session")
    return rs.run_remote(factory=factory, tr=tr, store=store, got=got)


def _refuse_second_start(pid, tool=False, gui=False):
    """ Clear message: on the console, in the log and (GUI start) in a message box """
    where = f"PoPT is running on this data directory{f' (PID {pid})' if pid else ''}"
    if tool:
        print(f"{where}: stop it first")
        logger.error("PoPT: console tool refused, PoPT is running on this data directory")
        return
    text = f"{where}: this second start stops. Use the running PoPT or stop it first."
    print(text)
    logger.error(f"PoPT: second start refused, {where}")
    if gui:
        _show_gui_error(text)


def _show_gui_error(text):
    """ Best effort: a GUI start from a desktop icon has no console to show the message """
    try:
        import tkinter
        from tkinter import messagebox
        from gui.xft_emoji_guard import apply as xft_guard
        xft_guard()                                         # R53: no-op after main()
        root = tkinter.Tk()
        root.withdraw()
        messagebox.showerror('PoPT', text, parent=root)
        root.update_idletasks()     # R83 Mac: an event round before destroy (Tk 9 aqua, showRootWindow)
        root.destroy()
    except Exception as ex:     # no display, no Tk: the console/log message stays
        logger.debug(f"PoPT: no message box ({ex})")


def _start_core(core_cls, gui, args):
    """ The core, or None when its database cannot be opened (L1: before, only a CRITICAL line in the log; a
    start from a desktop icon or the exe ended without a word). The message goes to the console, the log and,
    with GUI, into a message box. """
    import sqlite3
    from sql_db.sql_Error import SQLConnectionError, SQLSyntaxError
    try:
        return core_cls(gui_app=gui, start_blocked=args.start_blocked)
    except (SQLConnectionError, SQLSyntaxError, sqlite3.Error) as ex:
        # SQLSyntaxError: also a read-only SQLite file ('attempt to write a readonly database', diag E2)
        # sqlite3.Error: a damaged or locked file fails in the SQLite constructor already
        from core.start_errors import db_start_error_text
        text = db_start_error_text()
        print(text, file=sys.stderr)
        logger.critical(f"PoPT: database cannot be opened ({type(ex).__name__}: {ex}), PoPT does not start")
        if gui:
            _show_gui_error(text)
        return None
    except Exception as ex:
        # any other init error (the core has stopped what it had started): a message instead of a traceback
        # and a process that does not end (diag E2)
        from core.start_errors import start_error_text
        text = start_error_text(ex)
        print(text, file=sys.stderr)
        logger.critical(f"PoPT: the core could not start ({type(ex).__name__}: {ex}), PoPT does not start",
                        exc_info=True)          # the traceback stays in the log: the error is not hidden
        if gui:
            _show_gui_error(text)
        return None


def _run_locked(args, gui, tool, first_setup):
    """ main() with the instance lock held. Returns the exit code """
    if tool:
        # console tools run instead of PoPT
        # with --setup the station is set up first (e.g. before --add-port)
        if args.setup:
            from core.console_setup import run_console_setup
            if not run_console_setup(args):
                logger.error("PoPT: setup not done, stopping")
                return 2
        return run_console_tools(args)
    _mark_old_install(first_setup)
    need_setup  = first_setup or not POPT_CFG.get_first_setup()
    # Signals before the core starts its threads: a stop during the init is seen, too. With GUI as well
    # (KOORDINATION>PLAN-HEADLESS-14): SIGTERM/SIGHUP/SIGINT close PoPT like 'close window', data saved.
    # GUI: already before the first start wizard (R53). Console setup: after it - its input() must keep
    # Python's own Ctrl+C (KeyboardInterrupt).
    from core.headless import ShutdownRequest
    shutdown = ShutdownRequest(tag='GUI' if gui else 'Headless')
    if gui:
        shutdown.install()
        if need_setup:
            # ========================================
            # First start wizard (DEV-Wizard W1). Cancel saves nothing, it is asked again next start.
            # R53: Ctrl+C / SIGTERM in the wizard cancel it and end PoPT (before: only SIGTERM ended it).
            _first_start_wizard(shutdown)
            if shutdown.is_set():
                logger.info(f"PoPT: stop requested in the first start wizard ({shutdown.reason}), not started")
                shutdown.done.set()
                return 0
    elif need_setup or args.setup:
        from core.console_setup import run_console_setup
        if not run_console_setup(args):
            logger.error("PoPT: setup not done, stopping")
            return 2

    # ========================================
    # Popt Core
    from core.popt_core import PoPTCore
    if not gui:
        shutdown.install()
    logger.debug("PoPT: starting core")
    popt_core = _start_core(PoPTCore, gui, args)
    if popt_core is None:
        shutdown.done.set()
        return 3
    popt_core.attach_stop_request(shutdown)     # request_restart() ends PoPT the normal way
    logger.info(f"PoPT {VER}: core started")
    if not gui:
        _remote_gui_lines(shutdown, expect=getattr(args, 'nogui_remote', False))     # PRIO 160
    LOG_BOOK.info(f"PoPT_{VER} erfolgreich gestartet....")

    if gui:
        # ========================================
        # Popt GUI
        if _gui_rounds(popt_core, shutdown, args) == 'closed':
            shutdown.done.set()                 # Windows console close/logoff handler waits for this
    else:
        from core.headless import run_core
        from core.headless_status import Heartbeat, HEARTBEAT_DEFAULT_MIN
        hb_min = HEARTBEAT_DEFAULT_MIN if args.heartbeat is None else args.heartbeat
        run_core(popt_core, shutdown, heartbeat=Heartbeat(hb_min), prompt=_console_prompt(args, popt_core, shutdown))

    # ========================================
    # Popt Ende
    logger.info(f"PoPT {VER}: stopped")
    LOG_BOOK.info(f"PoPT_{VER} beendet.")
    if getattr(popt_core, 'restart_by', ''):
        from core.restart import RESTART_RC
        logger.info(f"PoPT: restart requested by {popt_core.restart_by}")
        return RESTART_RC
    return 0


def _remote_gui_lines(shutdown, expect: bool = False, status=None) -> bool:
    """ PRIO 160 (user F2): without GUI (also --nogui) the console/log lines where the remote GUI connects and how
        PoPT ends. expect (started without GUI from the start choice with a remote GUI): the listener did not start
        -> ERROR and the core ends the normal way, data saved (SECURITY 719 SOLL 2, KOORDINATION>GUI-250 b).
        False when it ends. status: the listener status (tests) """
    try:
        from gui.remote_connect import nogui_model as nm
    except ImportError:     # pragma: no cover - a build without the gui package
        return True
    if status is None:
        try:
            from web.service import get_web_service
            service = get_web_service()
            status = service.status().get('gui') if service is not None else None
        except Exception as ex:     # noqa: BLE001 - only the info lines
            logger.debug(f"PoPT: remote GUI status not readable ({type(ex).__name__})")
            status = None
    info = nm.running_info(status)
    logger.info(nm.log_line(info))
    logger.info(nm.stop_line(os.getpid()))
    if not expect or nm.usable(info):
        return True
    logger.error(f"PoPT: no GUI and the remote GUI listener did not start ({info.get('problem') or 'off'}) - "
                 f"PoPT ends now (data saved). Start it with GUI.")
    shutdown.request('remote GUI not running')
    return False


def gui_only_state(args, stdin=None, stdout=None) -> str:
    """ R81: the menu item "close GUI only" of the local window: 'ok' (a console takes over), otherwise the reason
        it is greyed out: 'no_prompt' (--no-prompt) or 'no_console' (stdin/stdout no terminal: desktop icon,
        pythonw, service) """
    from core.console_prompt import prompt_allowed
    if getattr(args, 'no_prompt', False):
        return 'no_prompt'
    return 'ok' if prompt_allowed(False, stdin, stdout) else 'no_console'


def _gui_rounds(popt_core, shutdown, args, gui_main=None, prompt_factory=None):
    """ R81 "close GUI only": the window, then - when it was closed with "close GUI only" - the core runs on in its
        own tasker thread and the console prompt ([B] quit, [G] start GUI, [S] status) waits; [G] builds the window
        again with the same core. Returns 'closed' (the core is closed, by the window or by run_core). """
    import threading
    from core.headless import run_core
    from core.headless_status import Heartbeat, HEARTBEAT_DEFAULT_MIN
    if gui_main is None:
        from gui.guiMain.guiMain import PoPT_GUI_Main as gui_main
    state = gui_only_state(args)
    rounds = 0
    while True:
        rounds += 1
        logger.info("PoPT: starting GUI" + (f" (again, {rounds}.)" if rounds > 1 else ''))
        try:
            win = gui_main(popt_core, stop_request=shutdown, gui_only=state)
        except Exception as ex:
            if rounds == 1:
                shutdown.done.set()
                raise
            # a new window failed: the core goes on without it, back to the console prompt
            logger.error(f"PoPT: GUI start failed ({ex!r}), the core keeps running", exc_info=True)
            win = None
        if win is not None and not getattr(win, 'gui_only_closed', False):
            return 'closed'                     # the normal end: the window closed the core
        del win
        # KOORDINATION (live v.100, core 15 min still): what is left of the window is freed here in the Tk thread
        # (gui/guiMain/tk_del_guard.py keeps a core thread from calling Tcl for what still comes later)
        _drop_tk_rests()
        logger.info("PoPT: GUI closed, the core keeps running (console prompt)")
        popt_core.gui_detached()
        if shutdown.is_set():                   # a stop came while the window closed
            run_core(popt_core, shutdown)
            return 'closed'
        hb_min = HEARTBEAT_DEFAULT_MIN if args.heartbeat is None else args.heartbeat
        while True:
            wanted = threading.Event()
            prompt = (prompt_factory or _gui_off_prompt)(popt_core, shutdown, wanted.set)
            if run_core(popt_core, shutdown, heartbeat=Heartbeat(hb_min), prompt=prompt,
                        gui_request=wanted) != 'gui':
                return 'closed'
            # CORE>PLAN-HEADLESS-40 (1): the own tasker thread must end first - never two drivers of the core
            if popt_core.gui_attached():
                break
            logger.warning("PoPT: the core is busy, the GUI was not started - please [G] again")
            print("Core busy, GUI not started - please [G] again.", flush=True)


def _gui_off_prompt(popt_core, shutdown, gui_start):
    """ R81: the console prompt after "close GUI only" - [G] is always offered (the GUI ran a moment ago) """
    import time
    from core.console_prompt import ConsolePrompt, HEAD_GUI_OFF
    from core.headless_status import status_line
    t_start = time.monotonic()
    return ConsolePrompt(shutdown, status=lambda: status_line(popt_core, time.monotonic() - t_start),
                         gui_start=gui_start, desktop=True, head=HEAD_GUI_OFF)


def _console_prompt(args, popt_core, shutdown):
    """ PRIO 138 (B7): the console prompt of a core without GUI, only in a terminal and without --no-prompt """
    from core.console_prompt import ConsolePrompt, prompt_allowed
    if not prompt_allowed(getattr(args, 'no_prompt', False)):
        return None
    import time
    from core.headless_status import status_line
    t_start = time.monotonic()
    # [G]: the local GUI over localhost comes with B8; until then no GUI start is offered
    return ConsolePrompt(shutdown, status=lambda: status_line(popt_core, time.monotonic() - t_start),
                         gui_start=None)


EXIT_GRACE_S = 15.0     # s: threads that still run after the end get this long, then the process ends anyway


def exit_guard(rc, grace: float = EXIT_GRACE_S, final=None):
    """ After main(): threads that are not daemons and still run would keep the process alive for ever (a part
        that did not stop, diag D/E2 of the storage bug hunt). They get `grace` seconds; then they are named in
        the log and the process ends with rc. Returns rc when every thread ended (normal case).
        final(rc) -> rc runs last in both cases (the restart: it must not be lost to a hanging thread). """
    import threading
    import time
    end = time.monotonic() + grace
    for th in threading.enumerate():
        if th is threading.current_thread() or th.daemon:
            continue
        th.join(max(0.0, end - time.monotonic()))
    left = [th.name for th in threading.enumerate()
            if th is not threading.current_thread() and not th.daemon and th.is_alive()]
    if not left:
        return final(rc) if final else rc
    try:
        logger.error(f"PoPT: {len(left)} thread(s) did not end within {grace:.0f} s: {', '.join(left)} - "
                     f"ending the process")
    except Exception:       # noqa: a full disk must not stop the end
        pass
    if final:
        rc = final(rc)
    try:
        import logging
        logging.shutdown()
    except Exception:       # noqa: a full disk must not stop the end
        pass
    try:
        sys.stdout.flush()
        sys.stderr.flush()
    except Exception:       # noqa
        pass
    os._exit(rc if isinstance(rc, int) else 2)


def safe_console_streams(streams=None):
    """ Windows: stdout redirected into a file or pipe uses the ANSI code page (cp1252, cp1250 ...) with
    errors='strict'; a path or call the code page cannot hold (user name 'Łukasz' on a German Windows) ended a
    console tool with UnicodeEncodeError. Unencodable characters are written as escapes instead. A missing
    stream (windowed exe) or one without reconfigure (Python < 3.7, test stand-ins) is left alone. """
    for stream in (sys.stdout, sys.stderr) if streams is None else streams:
        if stream is None or getattr(stream, 'errors', None) != 'strict':
            continue
        try:
            stream.reconfigure(errors='backslashreplace')
        except (AttributeError, ValueError, OSError):
            pass


def restart_if_requested(rc, service=None, argv=None, relaunch=None):
    """ rc RESTART_RC: start PoPT again (core/restart.py). As a systemd service rc stays and the service manager
        restarts. POSIX: os.execv does not return. Windows: the new process runs, this one ends with 0.
        A failed start: CRITICAL line, rc RESTART_RC. Every other rc is returned as it is. """
    from core import restart
    if rc != restart.RESTART_RC:
        return rc
    if restart.under_service() if service is None else service:
        logger.info(f"PoPT: ending with rc {rc}, the service manager starts PoPT again")
        return rc
    # N200: the new start never asks for the start choice (--start-local), or asks for the remote login
    if argv is None:
        new_argv = restart.restart_argv()
        new_argv += restart.next_args(new_argv)
    else:
        new_argv = argv
    try:
        logger.info(f"PoPT: restarting: {new_argv!r}")
        import logging
        logging.shutdown()          # flush and close the log files: execv keeps no Python buffers
        sys.stdout.flush()
        sys.stderr.flush()
    except Exception:       # noqa: the restart goes on
        pass
    try:
        (relaunch or restart.relaunch)(new_argv)
    except (OSError, ValueError) as ex:
        logger.critical(f"PoPT: restart failed ({type(ex).__name__}: {ex}) - start PoPT by hand")
        try:
            print(f"PoPT: restart failed ({type(ex).__name__}: {ex}) - start PoPT by hand", file=sys.stderr)
        except Exception:       # noqa
            pass
        return rc
    return 0


def main_guarded(argv=None, nogui=None):
    """ main() for the start as program (PoPT.py, PoPT_core.py): every end ends the process, also an uncaught
        error; a requested restart starts PoPT again """
    safe_console_streams()
    try:
        rc = main(argv, nogui=nogui)
    except SystemExit as ex:
        rc = ex.code if isinstance(ex.code, int) else (0 if ex.code is None else 2)
    except BaseException:
        logger.critical("PoPT: uncaught error, ending", exc_info=True)
        rc = 3
    return exit_guard(rc, final=restart_if_requested)


#############################################
if __name__ == '__main__':
    sys.exit(main_guarded())
