"""
Kanalstreifen (DESIGN_PRP_ADMIN_GUI.md): Was auf diesem Link gerade unterwegs ist und was in
welcher Reihenfolge wartet - gemessen in Sekunden bei der gemessenen/geschätzten Linkrate.

Reihenfolge der Segmente = Sendereihenfolge aus Phase 2:
    Empfang (Antwort kommt gerade an)   air, voll
    laufendes Frame (geht gerade raus)  air, schraffiert
    Prio  (Steuerung, CLI-ESC, Admin)   queued, voll
    CLI   (normale Ausgabe)             queued, schraffiert
    Stream (Monitor, Log)               queued, nur Umriss
Darunter eine Zeile pro offenem Auftrag mit Fortschritt, Restzeit und Abbrechen.
"""
import time
import tkinter as tk
from tkinter import ttk

from prp.prp_admin.prpAdmin_client import JOB_QUEUED, JOB_SENT, JOB_RECEIVING
from .theme import tr, palette, theme_bg, theme_fg, fmt_duration, fmt_bytes

STRIP_H   = 22      # px, Höhe der Zeitleiste
MIN_SCALE = 30.0    # s, kürzeste Achse (kleine Mengen nicht künstlich aufblasen)
MAX_JOB_ROWS = 4


class ChannelStrip(ttk.Frame):
    def __init__(self, master, fonts):
        super().__init__(master)
        self._fonts = fonts
        self._client = None
        self._prp = None
        self._job_rows = {}         # job.id -> widgets
        self._last_sig = None

        top = ttk.Frame(self)
        top.pack(fill=tk.X)
        legend_h = self._fonts.small.metrics('linespace') + 8
        self._canvas = tk.Canvas(top, height=STRIP_H + legend_h, highlightthickness=0, bd=0)
        self._canvas.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self._total = ttk.Label(top, anchor='e', width=22)
        self._total.pack(side=tk.RIGHT, anchor='n', padx=(14, 0))
        self._jobs_f = ttk.Frame(self)
        self._jobs_f.pack(fill=tk.X)
        self._jobs_f.columnconfigure(0, weight=1)
        self._canvas.bind('<Configure>', lambda e: self._draw())

    def set_station(self, prp, client):
        self._prp, self._client = prp, client
        self._last_sig = None
        for jid in list(self._job_rows):
            self._drop_row(jid)
        self._draw()

    # ======================================================================
    def tick(self):
        self._draw()
        self._update_jobs()

    def _segments(self):
        """ [(token, fill, seconds, bytes, text)] in Sendereihenfolge """
        if self._client is None:
            return []
        c = self._client
        st = c.tx_stats()
        segs = []
        receiving = [j for j in c.get_jobs(include_final=False) if j.state == JOB_RECEIVING]
        rx_rest = sum(max(0, j.rx_total - j.rx_bytes) for j in receiving)
        if rx_rest:
            segs.append(('air', 'solid', c.seconds_for(rx_rest), rx_rest, tr('prpa_ch_rx')))
        if st.get('open_rest'):
            segs.append(('air', 'hatch', c.seconds_for(st['open_rest']), st['open_rest'], tr('prpa_ch_open')))
        if st.get('prio_bytes'):
            segs.append(('queued', 'solid', c.seconds_for(st['prio_bytes']), st['prio_bytes'], tr('prpa_ch_prio')))
        if st.get('raw_cli_bytes'):
            segs.append(('queued', 'hatch', c.seconds_for(st['raw_cli_bytes']), st['raw_cli_bytes'], tr('prpa_ch_cli')))
        if st.get('stream_bytes'):
            segs.append(('queued', 'outline', c.seconds_for(st['stream_bytes']), st['stream_bytes'],
                          tr('prpa_ch_stream')))
        return segs

    def _draw(self):
        cv = self._canvas
        segs = self._segments()
        width = max(cv.winfo_width(), 50)
        sig = (width, tuple((t, f, round(s, 1), b) for t, f, s, b, _ in segs))
        if sig == self._last_sig:
            return
        self._last_sig = sig
        pal = palette(self)
        fg = theme_fg(self)
        cv.configure(background=theme_bg(self))
        cv.delete('all')
        y0, y1 = 2, 2 + STRIP_H
        if self._client is None:
            self._total.configure(text='')
            return
        cv.create_rectangle(1, y0, width - 1, y1, outline=pal['quiet'], width=1)   # freier Kanal
        small = self._fonts.small
        ly = y1 + 4                                    # Legendenzeile
        cv.create_text(2, ly, anchor='nw', text=tr('prpa_ch_now'), fill=pal['quiet'], font=small)
        if not segs:
            cv.create_text(10, (y0 + y1) // 2, anchor='w', text=tr('prpa_ch_free'), fill=pal['quiet'], font=small)
            self._total.configure(text=self._rate_text(), style='PRPQuiet.TLabel')
            return
        total = sum(s for _, _, s, _, _ in segs)
        scale = max(total, MIN_SCALE)
        usable = width - 2
        x = 1.0
        for token, fill, seconds, _nbytes, _text in segs:
            w = max(3.0, usable * seconds / scale)
            self._shape(cv, x, y0, x + w, y1, pal[token], fill)
            x += w
        end_x = min(width - 2, 1 + usable * total / scale)
        cv.create_line(end_x, y0 - 2, end_x, y1 + 2, fill=fg, width=2)
        # Legende: Muster + Name + Menge, in Sendereihenfolge
        lx = 2 + small.measure(tr('prpa_ch_now')) + 18
        sw = small.metrics('ascent') - 1
        for token, fill, _s, nbytes, text in segs:
            label = f'{text} {fmt_bytes(nbytes)}'
            need = sw + 6 + small.measure(label) + 16
            if lx + need > width:
                break
            self._shape(cv, lx, ly + 2, lx + sw, ly + 2 + sw, pal[token], fill)
            cv.create_text(lx + sw + 6, ly, anchor='nw', text=label, fill=fg, font=small)
            lx += need
        self._total.configure(text=tr('prpa_ch_total').format(fmt_duration(total)), style='TLabel')

    @staticmethod
    def _shape(cv, x0, y0, x1, y1, color, fill):
        if fill == 'solid':
            cv.create_rectangle(x0, y0, x1, y1, fill=color, outline=color)
        elif fill == 'hatch':
            cv.create_rectangle(x0, y0, x1, y1, fill=color, outline=color, stipple='gray50')
        else:
            cv.create_rectangle(x0 + 1, y0 + 1, x1 - 1, y1 - 1, outline=color, width=2)

    def _rate_text(self):
        rate, measured = self._client.link_rate()
        key = 'prpa_rate_measured' if measured else 'prpa_rate_estimated'
        return tr(key).format(int(round(rate * 8)))

    # ======================================================================
    # Auftragszeilen
    # ======================================================================
    def _update_jobs(self):
        jobs = self._client.get_jobs(include_final=False)[:MAX_JOB_ROWS] if self._client else []
        wanted = {j.id for j in jobs}
        for jid in [jid for jid in self._job_rows if jid not in wanted]:
            self._drop_row(jid)
        for row, job in enumerate(jobs):
            if job.id not in self._job_rows:
                self._add_row(job)
            w = self._job_rows[job.id]
            w['frame'].grid(row=row, column=0, sticky='ew', pady=(4, 0))
            w['state'].configure(text=self._state_text(job))
            if job.state == JOB_RECEIVING and job.rx_total:
                w['bar'].configure(mode='determinate', maximum=job.rx_total, value=job.rx_bytes)
            else:
                w['bar'].configure(mode='determinate', maximum=1, value=0)
            eta = self._client.job_eta(job)
            w['eta'].configure(text=tr('prpa_job_eta').format(fmt_duration(eta)) if eta is not None else '')

    def _state_text(self, job):
        if job.state == JOB_QUEUED:
            return tr('prpa_job_queued')
        if job.state == JOB_SENT:
            waited = time.time() - (job.sent_at or job.created)
            return tr('prpa_job_sent').format(fmt_duration(waited))
        if job.state == JOB_RECEIVING:
            return tr('prpa_job_receiving').format(fmt_bytes(job.rx_bytes), fmt_bytes(job.rx_total))
        return ''

    def _add_row(self, job):
        f = ttk.Frame(self._jobs_f)
        f.columnconfigure(1, weight=1)
        label = ttk.Label(f, text=job.label, width=34, anchor='w')
        label.grid(row=0, column=0, sticky='w')
        state = ttk.Label(f, anchor='w')
        state.grid(row=0, column=1, sticky='ew', padx=(8, 8))
        bar = ttk.Progressbar(f, length=140, mode='determinate')
        bar.grid(row=0, column=2, padx=(0, 8))
        eta = ttk.Label(f, width=14, anchor='e')
        eta.grid(row=0, column=3)
        btn = ttk.Button(f, text=tr('prpa_cancel'), command=lambda jid=job.id: self._cancel(jid))
        btn.grid(row=0, column=4, padx=(8, 0))
        self._job_rows[job.id] = {'frame': f, 'state': state, 'bar': bar, 'eta': eta}

    def _drop_row(self, jid):
        w = self._job_rows.pop(jid, None)
        if w:
            w['frame'].destroy()

    def _cancel(self, jid):
        if self._client is not None:
            self._client.cancel(jid)
