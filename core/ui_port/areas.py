"""
S2: query and command modules of other areas (BBS, Converse, routing ...), registered by their owners themselves
(core/ui_port/REGISTRIEREN.md). The core imports them once at its start (PoPTCore._init_parts -> load()); a module
that fails to import is logged and left out - the rest of the facade works on.

    AREA_MODULES   the modules, one line each, added by the owner of the area in his commit (DEV-Core reviews)

Tk-free (Python >= 3.8).
"""
import importlib
import logging

from cfg.logger_config import logger

AREA_MODULES = (
    'bbs.bbs_ui_port',          # DEV-BBS: 7plus attachments (PRIO 88 stage 4)
    'bbs.bbs_ui_port_msg',      # DEV-BBS: compose window (Fern-GUI S2 order 6)
    'bbs.bbs_ui_port_center',   # DEV-BBS: message center (KOORDINATION>BBS-104)
    'bbs.bbs_ui_port_paths',    # DEV-BBS: forward path plot (KOORDINATION>BBS-116)
    'bbs.bbs_ui_port_settings', # DEV-BBS: BBS settings window (KOORDINATION>BBS-116)
    'bbs.bbs_ui_port_mailsrv',  # DEV-BBS: mail servers POP3 (KOORDINATION>BBS-126)
    'core.netrep.ui_port',      # DEV-BBS: netrep.* report store (NETX S2, KOORDINATION>BBS-195)
    'automation.automation_ui_port',         # DEV-Core for the automation (G16): automation.reload
    'core.ext_process.ext_ui_port',          # DEV-AX25 (Fern-S2 B): Dire Wolf instances
    'schedule.beacon_ui_port',               # DEV-AX25 (Fern-S2 C): beacons
    'schedule.sched_ui_port',                # DEV-AX25 (Fern-S2 C, GUI Q12): next planned run
    'ax25.ax25_ports.mcast_ui_port',         # DEV-AX25 (Fern-S2 F): MCast server
    'ax25.ax25_ports.dama_ui_port',          # DEV-AX25 (Fern-S2, GUI-2 g): DAMA window, MH window
    'core.ui_port.history',                 # DEV-Core (A12 / PRIO 169): qso/mon history, pre.get / pre.set
    'core.security.security_ui_port',       # DEV-Security: security.lines (system schema, SECURITY-117)
    'core.security.security_ui_window',     # DEV-Security (R63): the security window (window, cfg, archive ...)
    'core.security.security_ui_cmd',        # DEV-Security (R63 C): the security window's commands (ban, cfg_set ...)
    'ax25.ax25_util.mh_ui_port',             # DEV-Statistik, Fern-S2 order 8: mh.* (MH list, plots, DX alarm)
    'core.statistics.stats_ui_port',         # DEV-Statistik, Fern-S2 order 8: stats.* (statistics hub)
    'core.route_audit.ui_port',              # DEV-Statistik, PRIO 89: routeaudit.report_* (sysop reports)
    'ax25aprs.aprs_ui_port',            # APRS state (DEV-APRS, GUI-294 Q7)
    'UserDB.userdb_ui_port',        # DEV-UserDB: userdb.stations, userdb.state (GUI-294 Q8)
    'UserDB.addressbook_ui_port',            # DEV-UserDB (R62b): addressbook.* (message center address book)
    'UserDB.userdb_sync_ui_port',            # DEV-UserDB (PRIO 91): udbsync.* (UDS1 partners, keys, previews)
    'UserDB.rights_ui_port',                 # DEV-Rechte: rights levels (rights.level_*, rights.report)
    'mqtt_client.mqtt_ui_port',              # DEV-Web (R83 MQTT install): mqtt.paho (paho-mqtt there? pip line)
    'core.wizard.wizard_ui_port',       # DEV-Plan-Wizard: wizard.apply, wizard.apply_result (Fern-S2)
    'prp.prp_ui_port',                       # DEV-PRP (PRP-57): prp.chan, prp.stations
    'prp.prp_ui_port_admin',                 # DEV-PRP (R56 2a): admin jobs, cache, live log
    'prp.prp_ui_port_files',                 # DEV-PRP (R56 2a): prp.file_save
    'prp.prp_ui_port_keys',                  # DEV-PRP (R61): prp.ui_keys, prp.ui_key_set/_remove
    'prp.prp_shell.ui_port',                 # DEV-PRP (PRIO 104 K1b): prp.shell_* (console switch, shell keys)
    'prp.prp_gpio.ui_port',                  # DEV-PRP (PRIO 106): prp.gpio_client* (remote GPIO window)
    'core.printer.printer_ui_port',          # DEV-Config (R58): printer.test_page (printer settings page)
    'core.onewire_ui_port',                  # DEV-Config (R58): onewire.available / onewire.sensors
    'core.station_text_ui_port',             # DEV-Config (R58): stat.texts / stat.texts_save
    'core.tnc_emu_ui_port',                  # DEV-Config (R58): port.tnc_env (TNC2 emulator settings)
    'core.tnc_term_ui_port',                 # DEV-TNC (R62b): tncterm.* (TNC terminal window)
    'core.telnet_ui_port',                   # DEV-Config (R59, CONFIG-95 F3): telnet.access_log
    'core.cmdlog_ui_port',                   # DEV-GUI (PRIO 184 rest c): cmdlog.page, event cmd_log
    'core.text_variant_ui_port',             # DEV-GUI (PRIO 184 rest b1): text.variants, text.variant_set
    'core.notify.notify_ui_port',            # DEV-Config (R59, CONFIG-95 F4): notify.report_preview; R61 status, test; R62b popup_take
    'core.map.map_ui_port',                  # DEV-Config (R59, CONFIG-95 F5): map.tile_source
    'core.mesh_ui_port',                     # DEV-Config (R59, CONFIG-93): mesh.library
    'core.mesh_chat_ui_port',                # DEV-TNC (R63): meshchat.* (mesh chat window)
    'converse.converse_ui_port',        # D converse.state, converse.reload (DEV-GUI-2, Fern-S2)
    'core.net_inventory.ui_port',       # E netinv.running, netinv.reload (DEV-GUI-2, Fern-S2)
    'core.pipe_ui_port',                # I pipe.cfgs/remove/detach/save/attach (DEV-GUI-2, Fern-S2)
    'core.routing.routing_ui_port',     # routing.status (DEV-NetRom, GUI-294 Q10)
    'core.link_probe_ui_port',          # DEV-Core (PRIO 112): linkprobe.* (link requests, known measurers)
    'cfg.settings_ui_port',             # settings.* what the settings pages read from running parts (DEV-Config, R56)
    'poptGPIO.gpio_ui_port',            # gpio.* GPIO settings page and pin setup window (DEV-Config, R56)
    'ax25.ax25_ft.ft_ui_port',          # ft.* FT manager and accept bar (DEV-FileTransfer, R58)
    'ax25.ax25_ft.pacsat.pb_ui_port',   # pacsat.* PACSAT stage 4 (DEV-FileTransfer, N181; net admin: net_admin)
    'ax25.ax25_ft.ftp.ftp_ui_port',     # userdb.ftp_code_* FTP code secrets (DEV-FileTransfer, PRIO 145 F3; core only)
    'ax25.ax25_ft.ftp.ftp_client_ui_port',  # ft.ftp_* PoPT FTP client window (DEV-FileTransfer, PRIO 148)
    'core.boxmail.boxmail_ui_port',          # DEV-BBS (R62b BBS-146): box mail lists of the core's hub
    'core.netgraph.netgraph_ui_port',        # DEV-Core (PRIO 101): net.graph/route/nr_route/station, net.version
    'cli.guestbook_ui_port',                 # DEV-GUI-2 (R82, GUI-2-160): guestbook.entries / guestbook.delete
    'core.new_conn_ui_port',                 # DEV-GUI-2 (R83 user bug): newconn.* the connect dialog's lists
)

_loaded = {}


def load(modules=None) -> dict:
    """ imports the area modules not imported yet; {module: '' | error text} of this call """
    out = {}
    for name in (AREA_MODULES if modules is None else modules):
        if name in _loaded:
            continue
        try:
            importlib.import_module(name)
            _loaded[name] = out[name] = ''
        except Exception as ex:      # noqa: one broken area must not stop the core
            _loaded[name] = out[name] = f'{type(ex).__name__}: {ex}'
            logger.log(logging.ERROR, f"UI facade: area module {name} not loaded: {ex!r}", exc_info=True)
    return out
