import tkinter as tk
from datetime import datetime
from tkinter import ttk

from cfg.popt_config import POPT_CFG
from fnc.gui_fnc import delete_tree
from fnc.str_fnc import format_number, get_strTab
from gui.gui_classes import call_menu
from gui.gui_classes.guiCL_row_menu import RowMenu
import fnc.date_fmt as date_fmt  # PRIO 184 (rest d): the date format of the GUI


class GuiUserDbConnHistory(ttk.Frame):
    """
    Tab für PRP-Rechte im UserDB-Notebook.
    Benutzerfreundlich mit Checkboxes – kein JSON!
    - Vordefinierte Level (Dropdown)
    - Individuelle Funktionen (Checkboxes)
    - Zugangspasswort
    - Komplett sperren
    """

    def __init__(self, frame, user_db_gui):
        super().__init__(frame)
        self._guiUserDB_root = user_db_gui
        self._popt_root      = user_db_gui.gui_popt_root
        self._getTabStr      = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        self._conn_typ_icon_tab = self._popt_root.guiIcon.get_conn_typ_icon_16()

        # ===============================
        self._rev_conn_his = False
        self._asked_call   = ''
        # ===============================
        columns = (
            'channel',
            'call',
            'port',
            'typ',
            'via',
            'dauer',
            'tx_bytes_n',
            'rx_bytes_n',
            'tx_pack_n',
            'rx_pack_n',
            'time',
        )

        self._conn_his_tab = ttk.Treeview(self, columns=columns, show='tree headings')

        self._conn_his_tab.heading('channel', text='CH', command=lambda: self._sort_conn_his('channel'))
        self._conn_his_tab.heading('call', text=self._getTabStr('from'), command=lambda: self._sort_conn_his('call'))
        self._conn_his_tab.heading('port', text=self._getTabStr('port'), command=lambda: self._sort_conn_his('port'))
        self._conn_his_tab.heading('typ', text='Typ', command=lambda: self._sort_conn_his('typ'))
        self._conn_his_tab.heading('via', text='VIA', command=lambda: self._sort_conn_his('via'))
        self._conn_his_tab.heading('dauer', text=self._getTabStr('time_connected'), command=lambda: self._sort_conn_his('dauer'))
        self._conn_his_tab.heading('tx_bytes_n', text='Bytes TX', command=lambda: self._sort_conn_his('tx_bytes_n'))
        self._conn_his_tab.heading('rx_bytes_n', text='Bytes RX', command=lambda: self._sort_conn_his('rx_bytes_n'))
        self._conn_his_tab.heading('tx_pack_n', text='Pac. TX', command=lambda: self._sort_conn_his('tx_pack_n'))
        self._conn_his_tab.heading('rx_pack_n', text='Pac. RX', command=lambda: self._sort_conn_his('rx_pack_n'))
        self._conn_his_tab.heading('time', text='Time', command=lambda: self._sort_conn_his('time'))

        self._conn_his_tab.column("#0", anchor='w', stretch=tk.NO, width=45)
        self._conn_his_tab.column("channel", anchor='center', stretch=tk.NO, width=40)
        self._conn_his_tab.column("call", anchor='w', stretch=tk.NO, width=90)
        self._conn_his_tab.column("port", anchor='center', stretch=tk.NO, width=50)
        self._conn_his_tab.column("typ", anchor='w', stretch=tk.NO, width=110)
        self._conn_his_tab.column("via", anchor='w', stretch=tk.YES, width=90)
        self._conn_his_tab.column("dauer", anchor='center', stretch=tk.NO, width=90)
        self._conn_his_tab.column("tx_bytes_n", anchor='w', stretch=tk.NO, width=50)
        self._conn_his_tab.column("rx_bytes_n", anchor='w', stretch=tk.NO, width=50)
        self._conn_his_tab.column("tx_pack_n", anchor='w', stretch=tk.NO, width=50)
        self._conn_his_tab.column("rx_pack_n", anchor='w', stretch=tk.NO, width=50)
        self._conn_his_tab.column("time", anchor='w', stretch=tk.NO, width=130)
        self._conn_his_tab.pack(side='left', fill='both', expand=True)
        # RM1 right-click menu (the entry is already open in this window); PRIO 149 stage 2: connect (New
        # connection prefilled, nothing sent) and the route audit at the call
        self._row_menu = RowMenu(self._conn_his_tab, (
            *call_menu.call_entries(self._popt_root, 'call', ('connect', 'route'), port_column='port'), ('sep',),
            ('copy', 'rm_copy_call', 'call'), ('copy', 'rm_copy_via', 'via'), ('copy_rows', 'rm_copy_rows'),
        ), self._getTabStr)

    #######################################
    def update_conn_his(self):
        delete_tree(self._conn_his_tab)

        curr_ent     = self._guiUserDB_root.current_ent
        if not hasattr(curr_ent, 'call_str'):
            return
        self._asked_call = curr_ent.call_str
        self._ask_page(curr_ent.call_str, 0)

    def _ask_page(self, call: str, skip: int):
        """ one page of userdb.conn_history (CONN_HIST_ROWS_MAX rows); the next older one follows when it is
            answered, until the last - all entries end up in the table (Tk thread) """
        from gui.guiMain.ui_access import core_query_then
        core_query_then(self._popt_root, 'userdb.conn_history',
                        lambda ok, error, page, c=call, s=skip: self._fill_conn_his(c, s, page if ok else None),
                        call=call, skip=skip)

    def _fill_conn_his(self, call: str, skip: int, page):
        """ Tk thread: a page {rows (oldest first), more} - the first replaces the table (newest on top), older
            pages go below; then the next page is asked """
        try:
            if not self.winfo_exists() or call != self._asked_call:
                return
        except tk.TclError:
            return
        if not skip:
            delete_tree(self._conn_his_tab)
        page = page if isinstance(page, dict) else {}
        rows = [ent for ent in page.get('rows') or () if isinstance(ent, dict)]
        self._insert_rows(rows)
        if page.get('more') and rows:
            self._ask_page(call, skip + len(rows))

    def _insert_rows(self, conn_history):
        """ rows oldest first, older than all in the table: newest of them on top of them, below the rest """
        for ent in reversed(conn_history):
            port        = ent.get('port_id', -1)
            typ         = ent.get('typ', '')
            image_typ   = str(ent.get('image_typ', ''))
            image       = self._conn_typ_icon_tab.get(image_typ, None)
            tags = ()  # Optional: tags = ('disco',) if ent.disco else ()

            duration_str = ent.get('duration', '') or "--:--:--"
            time_str     = ent.get('time', '')

            ent_values = (
                ent.get('ch_id', 0),       # channel
                ent.get('own_call', ''),       # call (To)
                port,  # port
                typ,  # typ
                '>'.join(ent.get('via', [])),
                duration_str,  # dauer (Time)
                format_number(ent.get('tx_bytes_n', 0)),  #
                format_number(ent.get('rx_bytes_n', 0)),  #
                format_number(ent.get('tx_pack_n', 0)),  #
                format_number(ent.get('rx_pack_n', 0)),  #
                time_str,  # time (Duration)
            )
            if image:
                self._conn_his_tab.insert('', 'end', values=ent_values, tags=tags, image=image)
            else:
                self._conn_his_tab.insert('', 'end', values=ent_values, tags=tags)

    #######################################
    def _sort_conn_his(self, flag: str):
        # Thanks Grok-AI
        # Alle Einträge aus dem Treeview holen
        items = [(self._conn_his_tab.set(k, flag), k) for k in self._conn_his_tab.get_children('')]

        # Sortierfunktion basierend auf Flag definieren
        def sort_key(item):
            value = item[0]
            if flag == 'channel':
                return int(value) if value else 0
            elif flag == 'port':
                return int(value) if value else -1
            elif flag == 'dist':
                return int(value) if value else -1
            elif flag == 'dauer':
                # Dauer als Sekunden umwandeln (z.B. "--:--:--" ignorieren, sonst HH:MM:SS)
                if value == "--:--:--":
                    return 0
                try:
                    h, m, s = map(int, value.split(':'))
                    return h * 3600 + m * 60 + s
                except ValueError:
                    return 0
            elif flag == 'time':
                # Deutsches Format parsen: DD.MM.YYYY HH:MM:SS
                try:
                    return date_fmt.strptime(value, '%d.%m.%y %H:%M:%S')
                except ValueError:
                    return datetime.min  # Ungültige Zeiten ans Ende sortieren
            else:
                # Für Strings: lexikographisch, leere Strings ans Ende
                return value if value else ''

        # Sortieren
        items.sort(key=sort_key, reverse=self._rev_conn_his)

        # Richtungswechsel für nächsten Klick
        self._rev_conn_his = not self._rev_conn_his

        # Einträge neu einfügen
        for index, (val, k) in enumerate(items):
            self._conn_his_tab.move(k, '', index)

