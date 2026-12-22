"""
Tab Dateien: Dateibrowser für den data-Ordner der Gegenstation + Download.

    Ordnerzeile  data/logs/                       [Nach oben] [Aktualisieren ≈ 4 s]
    Liste        Name / Größe / Geändert           Details der gewählten Datei
                 (Ordner zuerst, "name/")         Größe, Sendezeit, [Herunterladen]

Jeder Ordner wird einmal übertragen und gecacht (mit Alter); Aktualisieren ist eine bewusste
Entscheidung mit Preis. Größe und Sendezeit einer Datei stehen fest, bevor etwas übertragen wird.

Download: erst FILE_DOWNLOAD info (Größe, Stand), dann die Daten - immer nur ein Request unterwegs,
damit QSO/CLI dazwischen Platz haben. CRC32 pro Abschnitt, Abbruch jederzeit.
    v2-Station:     Bereiche bis 16 kB binär (kein Base64), die Antwort läuft in Teilen am Stück.
                    Geschrieben wird laufend in "<ziel>.part" (+ ".part.json" mit Herkunft); nach einem
                    Abbruch setzt der nächste Download dort fort, wenn Datei, Größe und Stand passen.
    ältere Station: Teile à 2000 Byte als Base64 im JSON, wie bisher, ohne Fortsetzen.

Logs holen (PRIO 17 P4): alle Logdateien der Gegenstation (optional ab Datum) in einen neuen Ordner,
Ablauf in prp/prp_admin/prpAdmin_logfetch.py. Am Ende stehen Bytes in den Logs und auf dem Link da.
"""
import base64
import json
import math
import os
import time
import zlib
import tkinter as tk
from datetime import datetime
from tkinter import ttk, filedialog, messagebox

from prp.prp_admin.prpAdmin_logfetch import LogFetch, ST_DONE, ST_STOPPED
from prp.prp_admin.prp_admin_modules.prpAdminMod_log import parse_since
from prp.prp_admin.prpAdmin_v2 import RAW_KEY

from .common import TabBase, KeyValueGrid, ASK_ABOVE_SECONDS
from .theme import tr, palette, fmt_bytes, fmt_duration
from . import row_menu as rmenu

# base64 im JSON, danach LZHUF: grob 1,15 x Dateigröße auf dem Band, bis ein Teil gemessen ist
WIRE_FACTOR_GUESS = 1.15
WIRE_FACTOR_V2 = 1.03        # binär, Teil-Overhead
CHUNK_OVERHEAD = 60          # JSON-Gerüst + Admin-/PRP-Header je Teil
DEFAULT_CHUNK = 2000
PART_SUFFIX = '.part'
LOGS_WIRE_GUESS = 0.4        # Logs holen: Text nach LZHUF, bis gemessen ist


def resume_offset(target, meta):
    """
    Stand eines abgebrochenen Downloads: Bytes in <target>.part, wenn <target>.part.json zur
    Quelle passt (Station, Pfad, Größe, Änderungszeit), sonst 0.
    """
    part = target + PART_SUFFIX
    try:
        with open(part + '.json', 'r', encoding='utf-8') as fh:
            saved = json.load(fh)
        have = os.path.getsize(part)
    except (OSError, ValueError):
        return 0
    if saved != meta or have > int(meta.get('size', 0)):
        return 0
    return have


class _TabRequests:
    """ LogFetch -> requests of the tab (login check, nothing shown after the window closed). Bound to the
    client of the station it was started for: after a station change nothing goes to the new one, and the
    cancel reaches the old one. """
    def __init__(self, tab):
        self._tab = tab
        self._client = tab.client

    def request(self, sub_op, args, label='', on_done=None, expect_bytes=None):
        if self._tab.client is not self._client:
            return None
        return self._tab.request(sub_op, args, label=label, on_done=on_done, expect_bytes=expect_bytes,
                                 ask_cost=False)

    def cancel(self, job_id):
        if self._client is not None:
            self._client.cancel(job_id)


def join_path(folder, name):
    return f'{folder}/{name}' if folder else name


def parent_path(folder):
    return folder.rsplit('/', 1)[0] if '/' in folder else ''


def norm_folder(text):
    """ Eingabe in der Ordnerzeile -> Pfad relativ zu data/ ('' = data/) """
    text = (text or '').strip().replace('\\', '/').strip('/')
    if text in ('data', '.'):
        return ''
    if text.startswith('data/'):
        text = text[len('data/'):]
    return text.strip('/')


class FilesTab(TabBase):
    def __init__(self, master, win):
        super().__init__(master, win)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)
        self._folder = ''              # aktueller Ordner relativ zu data/
        self._listing = None           # Antwort zum aktuellen Ordner
        self._selected = None          # (name, size, mtime) der gewählten Datei
        self._dl = None                # laufender Download
        self._targets = {}             # (Call, Pfad) -> zuletzt gewähltes Ziel (Fortsetzen)

        # == Ordnerzeile
        bar = ttk.Frame(self)
        bar.grid(row=0, column=0, columnspan=2, sticky='ew')
        bar.columnconfigure(1, weight=1)
        ttk.Label(bar, text=tr('prpa_files_folder')).grid(row=0, column=0, sticky='w', padx=(0, 8))
        self._path_var = tk.StringVar(self, value='data/')
        path_ent = ttk.Entry(bar, textvariable=self._path_var, font=self.fonts.mono)
        path_ent.grid(row=0, column=1, sticky='ew')
        path_ent.bind('<Return>', lambda e: self.open_folder(norm_folder(self._path_var.get())))
        self._up_btn = ttk.Button(bar, text=tr('prpa_files_up'), command=self._go_up)
        self._up_btn.grid(row=0, column=2, padx=(8, 0))
        self._reload_btn = ttk.Button(bar, text=tr('prpa_load'), command=lambda: self._load(self._folder))
        self._reload_btn.grid(row=0, column=3, padx=(8, 0))
        self._age = ttk.Label(self, style='PRPQuiet.TLabel')
        self._age.grid(row=1, column=0, columnspan=2, sticky='w', pady=(4, 6))

        # == Liste
        list_f = ttk.Frame(self)
        list_f.grid(row=2, column=0, sticky='nsew')
        list_f.columnconfigure(0, weight=1)
        list_f.rowconfigure(0, weight=1)
        self._tree = ttk.Treeview(list_f, columns=('size', 'mtime'), show='tree headings', selectmode='browse')
        self._tree.heading('#0', text=tr('prpa_files_name'), anchor='w')
        self._tree.heading('size', text=tr('prpa_files_size'), anchor='e')
        self._tree.heading('mtime', text=tr('prpa_files_mtime'), anchor='w')
        self._tree.column('#0', width=240, stretch=True)
        self._tree.column('size', width=80, anchor='e', stretch=False)
        self._tree.column('mtime', width=120, anchor='w', stretch=False)
        self._tree.grid(row=0, column=0, sticky='nsew')
        sb = ttk.Scrollbar(list_f, orient=tk.VERTICAL, command=self._tree.yview)
        sb.grid(row=0, column=1, sticky='ns')
        self._tree.configure(yscrollcommand=sb.set)
        self._tree.bind('<<TreeviewSelect>>', self._on_select)
        self._tree.bind('<Double-1>', self._on_open)
        self._tree.bind('<Return>', self._on_open)
        self._tree.bind('<BackSpace>', lambda e: self._go_up())
        rmenu.attach(self._tree, [
            rmenu.show_entry(self._tree, 'prpa_rm_show_file', lambda v: self._is_file(v['#iid'])),
            ('action', 'prpa_rm_open_folder', self._open_folder_row, '#iid', lambda v: self._is_dir(v['#iid'])),
            rmenu.name_entry(self._tree)])
        self._list_note = ttk.Label(list_f, style='PRPQuiet.TLabel', wraplength=420, justify='left')
        self._list_note.grid(row=1, column=0, columnspan=2, sticky='w', pady=(4, 0))

        # == Details / Download
        det = ttk.Frame(self, width=260)
        det.grid(row=2, column=1, sticky='nsew', padx=(18, 0))
        det.columnconfigure(0, weight=1)
        self._det_title = ttk.Label(det, style='PRPTitle.TLabel', wraplength=250)
        self._det_title.grid(row=0, column=0, sticky='w')
        self._grid = KeyValueGrid(det, self.fonts, [
            ('size',  tr('prpa_files_size')),
            ('mtime', tr('prpa_files_mtime')),
            ('time',  tr('prpa_files_time')),
        ], wrap=160)
        self._grid.grid(row=1, column=0, sticky='ew', pady=(6, 8))
        self._dl_btn = ttk.Button(det, text=tr('prpa_files_download'), command=self._start, state='disabled')
        self._dl_btn.grid(row=2, column=0, sticky='w')
        self._bar = ttk.Progressbar(det, mode='determinate')
        self._bar.grid(row=3, column=0, sticky='ew', pady=(8, 0))
        self._state = ttk.Label(det, style='PRPQuiet.TLabel', wraplength=250, justify='left')
        self._state.grid(row=4, column=0, sticky='w', pady=(4, 0))
        # Während des Downloads steht "Abbrechen" an der Stelle von "Herunterladen"
        self._stop_btn = ttk.Button(det, text=tr('prpa_files_stop'), command=self._stop)
        self._stop_btn.grid(row=2, column=0, sticky='w')
        self._bar.grid_remove()          # erst während eines Downloads sichtbar
        self._stop_btn.grid_remove()

        # == Logs holen (P4)
        self._logs = None
        logs_f = ttk.Frame(self)
        logs_f.grid(row=3, column=0, columnspan=2, sticky='ew', pady=(10, 0))
        logs_f.columnconfigure(4, weight=1)
        self._logs_btn = ttk.Button(logs_f, text=tr('prpa_logs_fetch'), command=self._logs_start)
        self._logs_btn.grid(row=0, column=0, sticky='w')
        ttk.Label(logs_f, text=tr('prpa_logs_since')).grid(row=0, column=1, sticky='w', padx=(10, 4))
        self._logs_since = tk.StringVar(self, value='')
        ttk.Entry(logs_f, textvariable=self._logs_since, width=11, font=self.fonts.mono).grid(row=0, column=2)
        self._logs_stop_btn = ttk.Button(logs_f, text=tr('prpa_files_stop'), command=self._logs_stop)
        self._logs_stop_btn.grid(row=0, column=3, padx=(10, 0))
        self._logs_stop_btn.grid_remove()
        self._logs_state = ttk.Label(logs_f, style='PRPQuiet.TLabel', wraplength=520, justify='left')
        self._logs_state.grid(row=1, column=0, columnspan=5, sticky='w', pady=(4, 0))

    @staticmethod
    def _cache_key(folder):
        return ('files', folder)

    # ======================================================================
    def on_station(self):
        if self._dl:
            self._cancel_remote()
            self._abort(tr('prpa_files_aborted_station'))
        if self._logs is not None and self._logs.active:
            self._logs.stop()
        self._logs = None
        self._logs_state.configure(text='', style='PRPQuiet.TLabel')
        pal = palette(self)
        self._tree.tag_configure('dir', foreground='')
        self._tree.tag_configure('more', foreground=pal['quiet'])
        self._folder = ''
        self._show_details(None)
        self._show_folder('')

    def tick(self, now):
        if self.client is None:
            return
        self._logs_tick()
        key = self._cache_key(self._folder)
        if self.client.cached(key):
            cost = self.cost_text(key)
            self._reload_btn.configure(text=f"{tr('prpa_refresh')}  {cost}" if cost else tr('prpa_refresh'))
            self._age.configure(text=self.age_text(key))
        else:
            self._reload_btn.configure(text=tr('prpa_load'))
            self._age.configure(text=tr('prpa_not_loaded'))
        self._up_btn.configure(state='normal' if self._folder else 'disabled')
        if self._selected and not self._dl:
            self._grid.set('time', tr('prpa_cost').format(fmt_duration(self._estimate_seconds(self._selected[1]))))
        if self._dl and self._dl.get('range'):
            d = self._dl
            job = d['job']
            have = d['have'] + (job.rx_bytes if job is not None and not job.is_final else 0)
            self._bar.configure(value=min(d['size'], have))
            eta = self._estimate_seconds(max(0, d['size'] - have))
            self._state.configure(text=tr('prpa_files_progress_b').format(
                fmt_bytes(min(d['size'], have)), fmt_bytes(d['size']), fmt_duration(eta)), style='PRPQuiet.TLabel')
        elif self._dl:
            d = self._dl
            remaining = max(0, d['chunks'] - d['received'])
            per_chunk = d['wire'] / d['received'] if d['received'] else None
            eta = (self.client.seconds_for(per_chunk * remaining) if per_chunk
                   else self._estimate_seconds(d['size']))
            self._state.configure(text=tr('prpa_files_progress').format(
                d['received'], d['chunks'], fmt_bytes(len(d['data'])), fmt_duration(eta)), style='PRPQuiet.TLabel')

    def _estimate_seconds(self, size, chunk_size=DEFAULT_CHUNK):
        if self.client is None:
            return 0
        if self.client.remote_v2:
            return self.client.seconds_for(int(size * WIRE_FACTOR_V2) + 20)
        chunks = max(1, math.ceil(size / chunk_size))
        return self.client.seconds_for(int(size * WIRE_FACTOR_GUESS) + chunks * CHUNK_OVERHEAD)

    # ======================================================================
    # Ordner
    # ======================================================================
    def open_folder(self, folder):
        """ Ordner zeigen: aus dem Cache sofort, sonst übertragen """
        folder = norm_folder(folder)
        if self.client is not None and self.client.cached(self._cache_key(folder)):
            self._show_folder(folder)
        else:
            self._load(folder)

    def _go_up(self):
        if self._folder:
            self.open_folder(parent_path(self._folder))

    def _load(self, folder):
        self._list_note.configure(text=tr('prpa_ed_loading'))
        self.request('FILE_DOWNLOAD', {'op': 'list', 'path': folder},
                     label=tr('prpa_job_file_list').format('data/' + folder),
                     cache_key=self._cache_key(folder),
                     on_done=lambda job, f=folder: self._on_list(job, f))

    def _on_list(self, job, folder):
        if not job.ok:
            reason = job.error or (job.result or {}).get('reason', '')
            if 'list' in str(reason) and ('op' in str(reason) or 'unbekannt' in str(reason)):
                reason = tr('prpa_files_list_unsupported')       # ältere PoPT-Version
            self._list_note.configure(text=tr('prpa_error_reason').format(reason))
            self.win.report_error(job)
            return
        self._show_folder(folder)

    def _show_folder(self, folder):
        self._folder = folder
        self._path_var.set('data/' + (folder + '/' if folder else ''))
        self._tree.delete(*self._tree.get_children())
        self._show_details(None)
        entry = self.client.cached(self._cache_key(folder)) if self.client else None
        self._listing = entry['value'] if entry else None
        if not entry:
            self._list_note.configure(text=tr('prpa_files_empty_hint'))
            return
        entries = self._listing.get('entries', [])
        for i, item in enumerate(entries):
            try:
                name, is_dir, size, mtime = item[0], bool(item[1]), int(item[2]), int(item[3])
            except (IndexError, TypeError, ValueError):
                continue
            iid = f'{"d" if is_dir else "f"}:{i}'
            self._tree.insert('', 'end', iid=iid, text=f'{name}/' if is_dir else name,
                              values=('' if is_dir else fmt_bytes(size), self._fmt_mtime(mtime)),
                              tags=('dir',) if is_dir else ())
        if self._listing.get('truncated'):
            self._list_note.configure(text=tr('prpa_files_truncated').format(
                len(entries), self._listing.get('total', '?')))
        elif not entries:
            self._list_note.configure(text=tr('prpa_files_folder_empty'))
        else:
            self._list_note.configure(text='')
        children = self._tree.get_children()
        if children:
            self._tree.focus(children[0])

    @staticmethod
    def _fmt_mtime(ts):
        try:
            dt = datetime.fromtimestamp(int(ts))
        except (OverflowError, OSError, ValueError):
            return ''
        if dt.year == datetime.now().year:
            return dt.strftime('%d.%m. %H:%M')
        return dt.strftime('%d.%m.%Y')

    def _entry(self, iid):
        try:
            return self._listing['entries'][int(iid.split(':', 1)[1])]
        except (TypeError, KeyError, IndexError, ValueError):
            return None

    def _is_file(self, iid) -> bool:
        item = self._entry(iid)
        return item is not None and not item[1]

    def _is_dir(self, iid) -> bool:
        item = self._entry(iid)
        return item is not None and bool(item[1])

    def _open_folder_row(self, iid):
        """ right-click "open folder": the same as a double click on a folder row (no download) """
        item = self._entry(iid)
        if item is not None and item[1]:
            self.open_folder(join_path(self._folder, item[0]))

    def _on_select(self, _event=None):
        sel = self._tree.selection()
        item = self._entry(sel[0]) if sel else None
        if item is None or item[1]:
            self._show_details(None)
            return
        self._show_details((item[0], int(item[2]), int(item[3])))

    def _on_open(self, _event=None):
        sel = self._tree.selection() or (self._tree.focus(),)
        item = self._entry(sel[0]) if sel and sel[0] else None
        if item is None:
            return 'break'
        if item[1]:
            self.open_folder(join_path(self._folder, item[0]))
        elif not self._dl:
            self._start()
        return 'break'

    def _show_details(self, sel):
        if self._dl:
            return
        self._selected = sel
        self._grid.clear()
        if sel is None:
            self._det_title.configure(text=tr('prpa_files_pick'))
            self._dl_btn.configure(state='disabled')
            self._state.configure(text='')
            return
        name, size, mtime = sel
        self._det_title.configure(text=name)
        if self.client is not None and self.client.remote_v2:
            self._grid.set('size', fmt_bytes(size))          # v2: Bereiche am Stück, keine 2000-Byte-Teile
        else:
            chunks = max(1, math.ceil(size / DEFAULT_CHUNK))
            self._grid.set('size', tr('prpa_files_size_val').format(fmt_bytes(size), chunks))
        self._grid.set('mtime', self._fmt_mtime(mtime))
        self._grid.set('time', tr('prpa_cost').format(fmt_duration(self._estimate_seconds(size))))
        self._dl_btn.configure(state='normal' if size else 'disabled')
        self._state.configure(text='', style='PRPQuiet.TLabel')

    # ======================================================================
    # Download
    # ======================================================================
    def _start(self):
        if not self._selected or self._dl or self.client is None:
            return
        name, size, _mtime = self._selected
        secs = self._estimate_seconds(size)
        if secs > ASK_ABOVE_SECONDS:
            msg = tr('prpa_ask_cost').format(name, fmt_bytes(size), fmt_duration(secs))
            if not messagebox.askokcancel(tr('prpa_ask_cost_title'), msg, parent=self):
                return
        path = join_path(self._folder, name)
        last = self._targets.get((self.call, path))
        target = filedialog.asksaveasfilename(
            parent=self, title=tr('prpa_files_save_as'),
            initialfile=os.path.basename(last) if last else name,
            **({'initialdir': os.path.dirname(last)} if last else {}))
        if not target:
            return
        self._targets[(self.call, path)] = target
        self._dl = {'client': self.client,
                    'path': path, 'name': name, 'target': target, 'chunks': max(1, math.ceil(size / DEFAULT_CHUNK)),
                    'size': size, 'next': 0, 'data': bytearray(), 'job': None, 'wire': 0, 'received': 0,
                    'started': time.time()}
        self._bar.configure(maximum=self._dl['chunks'], value=0)
        self._bar.grid()
        self._dl_btn.grid_remove()
        self._stop_btn.grid()
        self.win.set_status(tr('prpa_files_started').format(name, fmt_duration(secs)), 'air')
        # Info zuerst: Teilezahl/-größe der Gegenstation sind maßgeblich
        self._dl['job'] = self.request('FILE_DOWNLOAD', {'op': 'info', 'path': path},
                                       label=tr('prpa_job_file_info').format(name), on_done=self._on_info)
        if self._dl is not None and self._dl['job'] is None:
            self._abort(tr('prpa_need_login'))
    def _on_info(self, job):
        d = self._dl
        if d is None or job.state == 'cancelled':
            return
        if not job.ok:
            self._abort(tr('prpa_error_reason').format(job.error))
            return
        d['chunks'] = int(job.result.get('chunks', d['chunks']))
        d['size'] = int(job.result.get('size', d['size']))
        if job.v2 and job.result.get('range_max'):
            self._start_range(job.result)
            return
        self._bar.configure(maximum=max(1, d['chunks']))
        if d['chunks'] == 0:
            self._finish()
            return
        self._next_chunk()

    # == v2: binäre Bereiche, laufend in .part, Fortsetzen
    def _start_range(self, info):
        d = self._dl
        d['range'] = int(info['range_max'])
        d['meta'] = {'call': self.call, 'path': d['path'], 'size': d['size'], 'mtime': int(info.get('mtime', 0))}
        d['have'] = resume_offset(d['target'], d['meta'])
        part = d['target'] + PART_SUFFIX
        try:
            if not d['have']:
                with open(part + '.json', 'w', encoding='utf-8') as fh:
                    json.dump(d['meta'], fh)
            d['fh'] = open(part, 'r+b' if d['have'] else 'wb')
            d['fh'].seek(d['have'])
            d['fh'].truncate()
        except OSError as e:
            self._abort(tr('prpa_error_reason').format(e))
            return
        self._bar.configure(maximum=max(1, d['size']), value=d['have'])
        if d['have']:
            self.win.set_status(tr('prpa_files_resume').format(d['name'], fmt_bytes(d['have'])), 'air')
        self._next_range()

    def _next_range(self):
        d = self._dl
        if d is None:
            return
        if d['have'] >= d['size']:
            self._finish()
            return
        length = min(d['range'], d['size'] - d['have'])
        d['job'] = self.request('FILE_CHUNK_REQ', {'op': 'chunk', 'path': d['path'], 'off': d['have'], 'len': length},
                                label=tr('prpa_job_file_range').format(d['name'], fmt_bytes(d['have']),
                                                                       fmt_bytes(d['size'])),
                                on_done=self._on_range, expect_bytes=int(length * WIRE_FACTOR_V2))
        if d['job'] is None or (d['job'].is_final and not d['job'].ok):
            self._abort(tr('prpa_send_failed').format(tr('prpa_files_download'), ''))

    def _on_range(self, job):
        d = self._dl
        if d is None or job.state == 'cancelled':
            return
        if not job.ok:
            self._abort(tr('prpa_error_reason').format(job.error))
            return
        r = job.result
        raw = r.get(RAW_KEY, b'')
        if (r.get('off') != d['have'] or format(zlib.crc32(raw) & 0xFFFFFFFF, '08x') != r.get('crc32')
                or not raw and not r.get('eof')):
            self._abort(tr('prpa_files_crc_b').format(fmt_bytes(d['have'])))
            return
        if int(r.get('size', d['size'])) != d['size'] or int(r.get('mtime', 0)) != d['meta']['mtime']:
            self._abort(tr('prpa_files_changed'))
            self._drop_part(d)
            return
        try:
            d['fh'].write(raw)
            d['fh'].flush()
        except OSError as e:
            self._abort(tr('prpa_error_reason').format(e))
            return
        d['have'] += len(raw)
        d['wire'] += job.rx_total
        if r.get('eof'):
            d['size'] = d['have']
        self._next_range()

    @staticmethod
    def _drop_part(d):
        for path in (d['target'] + PART_SUFFIX, d['target'] + PART_SUFFIX + '.json'):
            try:
                os.remove(path)
            except OSError:
                pass

    @staticmethod
    def _close_part(d):
        fh = d.get('fh')
        if fh is not None:
            try:
                fh.close()
            except OSError:
                pass
            d['fh'] = None

    def _next_chunk(self):
        d = self._dl
        if d is None:
            return
        if d['next'] >= d['chunks']:
            self._finish()
            return
        idx = d['next']
        d['next'] += 1
        d['job'] = self.request('FILE_CHUNK_REQ', {'op': 'chunk', 'path': d['path'], 'chunk': idx},
                                label=tr('prpa_job_file_chunk').format(idx + 1, d['chunks']),
                                on_done=lambda job, i=idx: self._on_chunk(job, i))
        if d['job'] is None or (d['job'].is_final and not d['job'].ok):
            self._abort(tr('prpa_send_failed').format(tr('prpa_files_download'), ''))

    def _on_chunk(self, job, idx):
        d = self._dl
        if d is None or job.state == 'cancelled':
            return
        if not job.ok:
            self._abort(tr('prpa_error_reason').format(job.error))
            return
        try:
            raw = base64.b64decode(job.result.get('data', ''))
            crc = format(zlib.crc32(raw) & 0xFFFFFFFF, '08x')
        except (ValueError, TypeError):
            raw, crc = b'', ''
        if crc != job.result.get('crc32') or job.result.get('chunk') != idx:
            self._abort(tr('prpa_files_crc').format(idx + 1))
            return
        d['data'].extend(raw)
        d['wire'] += job.rx_total
        d['received'] += 1
        self._bar.configure(value=d['received'])
        if job.result.get('last'):
            d['next'] = d['chunks']
        self._next_chunk()

    def _finish(self):
        d = self._dl
        try:
            if d.get('range'):
                self._close_part(d)
                os.replace(d['target'] + PART_SUFFIX, d['target'])
                self._drop_part(d)
                got = d['have']
            else:
                with open(d['target'], 'wb') as fh:
                    fh.write(d['data'])
                got = len(d['data'])
        except OSError as e:
            self._abort(tr('prpa_error_reason').format(e))
            return
        text = tr('prpa_files_done').format(os.path.basename(d['target']), fmt_bytes(got),
                                            fmt_duration(time.time() - d['started']))
        self._reset_controls()
        self._state.configure(text=text, style='PRPReady.TLabel')
        self.win.set_status(text, 'ready')

    def _cancel_remote(self):
        """ Laufenden Teil-Auftrag abbrechen: sonst sendet die Gegenstation weiter über den Link """
        d = self._dl
        if d and d.get('job') is not None and d.get('client') is not None:
            d['client'].cancel(d['job'].id)

    def on_close(self):
        """ Fenster wird geschlossen """
        if self._dl:
            self._cancel_remote()
            self._close_part(self._dl)
            self._dl = None
        if self._logs is not None and self._logs.active:
            self._logs.stop()

    # ======================================================================
    # Logs holen (P4)
    # ======================================================================
    def _logs_start(self):
        if self.client is None or (self._logs is not None and self._logs.active):
            return
        since = self._logs_since.get().strip()
        try:
            parse_since(since)
        except ValueError:
            self._logs_state.configure(text=tr('prpa_logs_since_bad'), style='PRPDanger.TLabel')
            return
        target = filedialog.askdirectory(parent=self, title=tr('prpa_logs_folder'), mustexist=True)
        if not target:
            return
        self._logs = LogFetch(_TabRequests(self), target, self.call, since=since, on_change=self._logs_changed,
                              label=lambda name: tr('prpa_job_logs').format(name), confirm=self._logs_confirm)
        self._logs_btn.configure(state='disabled')
        self._logs_stop_btn.grid()
        self._logs.start()

    def _logs_confirm(self, fetch):
        """ once, with the list: ask if it takes long (estimate: logs compress to about 40 %) """
        secs = self.client.seconds_for(int(fetch.total * LOGS_WIRE_GUESS)) if self.client is not None else 0
        if secs <= ASK_ABOVE_SECONDS:
            return True
        msg = tr('prpa_ask_cost').format(tr('prpa_logs_fetch') + f' ({len(fetch.files)})', fmt_bytes(fetch.total),
                                         fmt_duration(secs))
        return messagebox.askokcancel(tr('prpa_ask_cost_title'), msg, parent=self)

    def _logs_stop(self):
        if self._logs is not None:
            self._logs.stop()

    def _logs_changed(self, fetch):
        if fetch is not self._logs:
            return
        if fetch.active:
            self._logs_tick()
            return
        self._logs_btn.configure(state='normal')
        self._logs_stop_btn.grid_remove()
        if fetch.state == ST_DONE:
            text = tr('prpa_logs_done').format(len(fetch.done_files), fetch.dir, fmt_bytes(fetch.raw),
                                               fmt_bytes(fetch.wire), fetch.ratio if fetch.ratio is not None else '-',
                                               fmt_duration(time.time() - fetch.started))
            if fetch.masked:
                text += ' ' + tr('prpa_logs_masked').format(fetch.masked)
            if fetch.cut_lines:
                text += ' ' + tr('prpa_logs_cut').format(fetch.cut_lines)
            if fetch.changed or fetch.truncated:
                text += ' ' + tr('prpa_logs_partial')
            self._logs_state.configure(text=text, style='PRPReady.TLabel')
            self.win.set_status(text, 'ready')
        elif fetch.state == ST_STOPPED:
            self._logs_state.configure(text=tr('prpa_logs_stopped').format(len(fetch.done_files), fetch.dir),
                                       style='PRPDanger.TLabel')
        else:
            self._logs_state.configure(text=tr('prpa_error_reason').format(fetch.error), style='PRPDanger.TLabel')

    def _logs_tick(self):
        fetch = self._logs
        if fetch is None or not fetch.active:
            return
        if not fetch.files:
            self._logs_state.configure(text=tr('prpa_ed_loading'), style='PRPQuiet.TLabel')
            return
        have, total = fetch.progress()
        name = fetch.files[min(fetch.idx, len(fetch.files) - 1)][0] if fetch.idx >= 0 else ''
        eta = self.client.seconds_for(int(max(0, total - have) * (fetch.wire / fetch.raw if fetch.raw
                                                                  else LOGS_WIRE_GUESS)))
        self._logs_state.configure(text=tr('prpa_logs_progress').format(
            max(0, fetch.idx) + 1, len(fetch.files), name, fmt_bytes(have), fmt_bytes(total), fmt_duration(eta)),
            style='PRPQuiet.TLabel')

    def _stop(self):
        d = self._dl
        if d and d['job'] is not None:
            self.client.cancel(d['job'].id)
        if d and d.get('range') and d['have']:
            self._abort(tr('prpa_files_stopped_resume').format(fmt_bytes(d['have']), fmt_bytes(d['size'])))
        else:
            self._abort(tr('prpa_files_stopped'))

    def _abort(self, text):
        if self._dl:
            self._close_part(self._dl)
        self._reset_controls()
        self._state.configure(text=text, style='PRPDanger.TLabel')

    def _reset_controls(self):
        self._dl = None
        self._bar.grid_remove()
        self._stop_btn.grid_remove()
        self._dl_btn.grid()
        self._dl_btn.configure(state='normal' if self._selected and self._selected[1] else 'disabled')
