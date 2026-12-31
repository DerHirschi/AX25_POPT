"""
PRIO 98 #6 (list check #9, R72): the inventory of the settings pages for the remote GUI - what a remote admin
(N172) gets on each page of the settings window (gui/settings/guiSettingsMain.py SettingsMain._win_tab).

    REMOTE_PAGES[page_key] = Page(kind, modules, writes, areas, local, note)

kind
    'core'    the page writes through the core (cfg.set / cfg.set_many or its own commands); the core decides per
              command and field (core/ui_port/net_admin: CORE_ONLY, REMOTE_SYSTEM, ARG_RULES, FILE_AREAS ...)
    'read'    over the net only readable: every write of the page is refused by the core
    'locked'  over the net of no use: its writes need the core's computer (CORE_ONLY) or the switch 'remote system'
    'gui'     the page holds settings of the GUI computer itself (GUI areas, never sent to the core)
modules   the source files (or packages) of the page below gui/settings, as the test scans them
writes    every core command the page sends (tests/test_settings_remote_pages.py finds them in the modules and in
          what they import below gui/settings and gui/prp; cfg.set / cfg.set_many count as areas)
areas     every config area the page writes through cfg_tx (cfg.set), GUI areas left out
local     the writes of the page a remote admin never gets: CORE_ONLY, or REMOTE_SYSTEM without the switch
note      one line: what is limited over the net and where (German, for the report)

Only data, Tk-free, no import from gui (the core and the reports may read it). A new page, a new command or a new
area of a page without an entry here turns the test red. The rules themselves stay in the core: this list only
names them; a change of net_admin does not need one here unless a write changes its kind.
"""
from collections import namedtuple

Page = namedtuple('Page', 'kind modules writes areas local note')

KINDS = ('core', 'read', 'locked', 'gui')


def _p(kind, modules, writes=(), areas=(), local=(), note=''):
    return Page(kind, tuple(modules), frozenset(writes), frozenset(areas), frozenset(local), note)


REMOTE_PAGES = {
    # PRIO 193: the speech block writes the core's voice (sound.voice_set) and plays its test at the core's computer
    'general_settings': _p('core', ('guiGeneralSettings.py', 'general_model.py'),
                           {'core.autosave_reinit', 'sound.voice_set', 'sound.voice_test',
                            # R82 GUI-2-164: the button 'Guestbook' opens the window (guestbook_window): admin
                            'guestbook.add', 'guestbook.delete', 'guestbook.pin'},
                           {'unit_cfg', 'guestbook', 'log_cfg', 'shutdown_cfg'}),
    'prp_settings': _p('core', ('guiPRPSettings.py',),
                       {'prp.shell_set', 'prp.shell_check', 'prp.shell_brake_lift', 'prp.shell_key_new',
                        'prp.shell_key_set', 'prp.shell_key_remove', 'prp.ui_key_set', 'prp.ui_key_remove',
                        'prp.shell_end'},                   # B17: ends the running console
                       {'prp_cfg'},
                       {'prp.shell_set', 'prp.shell_check', 'prp.shell_brake_lift', 'prp.shell_key_new',
                        'prp.shell_key_set', 'prp.shell_key_remove', 'prp.shell_end'},
                       note='PRP-Konsole (prp.shell_*, Schlüssel und Bremse) nur am Kernrechner; RUN_COMMAND '
                            'weiter nur mit remote_system; die Schlüssel von PRP über UI (prp.ui_key_*) auch fern'),
    'stat_settings': _p('core', ('guiStationSettings.py',), {'stat.delete', 'stat.texts_save'},
                        {'stat_cfgs', 'digi_cfg', 'pipe_cfgs'},
                        note='Pipes (pipe_cfgs) sind Programme: nur mit remote_system'),
    'port': _p('core', ('guiPortSettings.py', 'port_settings'),
               {'port.apply_cfg', 'port.delete', 'port.reinit', 'port.unblock_all', 'ext.release',
                'ext.end_leftover', 'ext.timing_auto_undo',
                # R83 N2/N3 (DW-150): the TX lock dialog and the carrier protection's release - admin, also remote
                'ext.txlock_set', 'ext.carrier_release'},
               {'port_cfgs', 'ext_process'},
               {'ext.release', 'ext.end_leftover', 'ext.timing_auto_undo', 'port.unblock_all'},
               note='Geräte (port_devices) und Direwolf (ext_process, ext.*) nur mit remote_system; der Dialog '
                    'Timing-Automatik nur am Kernrechner; port.unblock_all nach einem Neustart der Ports sendet '
                    'nur das Fenster der Station (GCV-4)'),
    'beacon_settings': _p('core', ('guiBeaconSettings.py',), {'beacon.reinit'}, {'beacon_tasks'},
                          note='Datei-Bake (text_filename) nur mit remote_system'),
    'Digipeater': _p('core', ('guiDigiSettings.py',), (), {'digi_cfg'}),
    'F-Text': _p('gui', ('guiFTextSettings.py',), note='GUI-Bereich gui_main_parm, auf dem GUI-Rechner'),
    'MCast': _p('core', ('guiMCastSettings.py',),
                {'mcast.add_member', 'mcast.del_channel', 'mcast.del_member', 'mcast.move_member',
                 'mcast.release_fixed', 'mcast.reload'}, {'mcast_cfg', 'port_cfgs'},
                note='AXIP-Adressen sind Netz-Endpunkte: Notice und Step-up nach Schalter'),
    'RX-Echo': _p('core', ('guiRxEchoSettings.py',), {'settings.rx_echo_apply'}, {'rx_echo_cfg'}),
    'dx_mode_settings': _p('core', ('guiDxModeSettings.py',), (), {'dx_mode_cfg'}),
    'converse_settings': _p('core', ('guiConverseSettings.py',), {'converse.reload'}, {'converse'},
                            note='TCP-Server, Partner-Adressen und to_radio sind Netz-Endpunkte: Notice und Step-up '
                                 'nach Schalter; Ausschalten frei'),
    'cfg_monc_tab': _p('gui', ('guiMonColorSettings.py',), note='GUI-Bereich gui_main_parm, auf dem GUI-Rechner'),
    'web_settings': _p('core', ('guiWebSettings.py',), {'web.apply'}, {'web'},
                       note='TLS-Dateien nur mit remote_system; der Teil gui wie auf der Seite Fern-GUI'),
    'remote_gui_settings': _p('core', ('guiRemoteGuiSettings.py',), {'web.apply'}, {'web'},
                              note='web.gui: weiter öffnen nur am Kernrechner, fern nur schließen und enger '
                                   'machen'),
    'notify_settings': _p('core', ('guiNotifySettings.py',), {'notify.test'}, {'notify'},
                          note='Ziele sind Netz-Endpunkte: Notice und Step-up nach Schalter'),
    'mqtt_settings': _p('core', ('guiMqttSettings.py', 'mqtt_model.py'), (), {'mqtt_cfg'},
                        note='Broker ist Netz-Endpunkt: Notice und Step-up nach Schalter; MQTT und Befehle '
                             'einschalten nur lokal (OPEN_LOCAL_ONLY), fern nur ausschalten'),
    'ft_settings': _p('core', ('guiFTSettings.py',), (), {'ft_cfg', 'log_cfg'},
                      note='ft_cfg ist Dateibereich: Pfade nur mit remote_system'),
    'printer_settings': _p('core', ('guiPrinterSettings.py',), {'printer.test_page'}, {'printer_cfg'},
                           note='printer_cfg ist Dateibereich: Gerät und Dateien nur mit remote_system'),
    'db_settings': _p('core', ('guiDBSettings.py',), (), {'db_cfg', 'db_maint_cfg'},
                      note='DB-Zugang ist Netz-Endpunkt: Notice und Step-up nach Schalter'),
    'net_inventory_settings': _p('core', ('guiNetInventorySettings.py',), {'netinv.reload'}, {'net_inventory'}),
    'cfg_transfer_tab': _p('locked', ('cfg_transfer',), {'cfg.export', 'cfg.import'}, (),
                           {'cfg.export', 'cfg.import'},
                           note='Import und Export lesen und schreiben Dateien des Kernrechners: nur mit '
                                'remote_system'),
    '1-Wire': _p('core', ('gui1WireSettings.py',), (), {'1wire_cfg'},
                 note='1wire_cfg ist Dateibereich: Sensorpfade nur mit remote_system'),
    'GPIO': _p('core', ('guiGPIO_Settings.py', 'gpio_remote_frame.py', 'guiGPIO_PinSetup.py', 'gpio_model.py'),
               {'gpio.init_pin', 'gpio.reinit'}, {'gpio_cfg', 'prp_cfg'},
               # gpio.init_pin: REMOTE_SYSTEM since SECURITY-540 SOLL 8 (a new pin drives hardware)
               local={'gpio.init_pin'},
               note='Pins und Fern-GPIO-Freigaben öffnen nur lokal (gpio_local_only_hits); einen neuen Pin '
                    'anlegen nur lokal oder mit "Fernsystem" (SECURITY-540 SOLL 8)'),
}

__all__ = ['Page', 'KINDS', 'REMOTE_PAGES']
