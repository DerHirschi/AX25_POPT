"""
Wizard pictures, drawn on a Tk canvas (DEV-Wizard S1). No image files: the drawings scale to any
size and take the colours of the active theme (fg = text colour, accent = highlight).

draw_icon(canvas, name, x, y, size, fg, accent) draws picture `name` into the square with the
top left corner (x, y). Unknown names draw a neutral dot, so a new wizard never breaks the window.
Names: station, tnc, modem, internet, later, language, network, preview, done, fail, info, warn,
telnet, kernel, port, beacon, text, clock, aprs, house, car, digi, igate, converse, mail, forward.
"""
import math

ACCENT = '#3a9a5b'     # PoPT green (awthemes highlight #007000, a bit lighter for dark themes)
WARN = '#d9a000'
ERROR = '#d9534f'


def _w(size, factor=0.045):
    return max(1, int(round(size * factor)))


def _station(c, x, y, s, fg, ac):
    w = _w(s)
    mx = x + s * 0.5
    # mast (lattice)
    top, foot = y + s * 0.28, y + s * 0.95
    c.create_line(mx, top, x + s * 0.30, foot, fill=fg, width=w)
    c.create_line(mx, top, x + s * 0.70, foot, fill=fg, width=w)
    for i in range(1, 4):
        yy = top + (foot - top) * i / 4
        half = (s * 0.20) * i / 4
        c.create_line(mx - half, yy, mx + half, yy, fill=fg, width=max(1, w - 1))
    c.create_oval(mx - s * 0.05, top - s * 0.05, mx + s * 0.05, top + s * 0.05, fill=ac, outline=ac)
    # radio waves
    for r in (0.15, 0.25, 0.35):
        rr = s * r
        for start in (-40, 140):
            c.create_arc(mx - rr, top - rr, mx + rr, top + rr, start=start, extent=80, style='arc',
                         outline=ac, width=w)


def _tnc(c, x, y, s, fg, ac):
    w = _w(s)
    # radio
    c.create_rectangle(x + s * 0.08, y + s * 0.40, x + s * 0.55, y + s * 0.80, outline=fg, width=w)
    c.create_line(x + s * 0.45, y + s * 0.40, x + s * 0.52, y + s * 0.08, fill=fg, width=w)
    for i in range(3):
        yy = y + s * (0.50 + i * 0.09)
        c.create_line(x + s * 0.14, yy, x + s * 0.30, yy, fill=fg, width=max(1, w - 1))
    c.create_oval(x + s * 0.36, y + s * 0.50, x + s * 0.48, y + s * 0.62, outline=fg, width=w)
    # TNC box with LEDs
    c.create_rectangle(x + s * 0.62, y + s * 0.55, x + s * 0.95, y + s * 0.80, outline=fg, width=w)
    for i, col in enumerate((ac, WARN, ac)):
        cx = x + s * (0.69 + i * 0.09)
        c.create_oval(cx - s * 0.025, y + s * 0.64, cx + s * 0.025, y + s * 0.69, fill=col, outline=col)
    # cable
    c.create_line(x + s * 0.55, y + s * 0.68, x + s * 0.62, y + s * 0.68, fill=ac, width=w)


def _modem(c, x, y, s, fg, ac):
    w = _w(s)
    c.create_rectangle(x + s * 0.10, y + s * 0.15, x + s * 0.90, y + s * 0.68, outline=fg, width=w)
    c.create_line(x + s * 0.5, y + s * 0.68, x + s * 0.5, y + s * 0.80, fill=fg, width=w)
    c.create_line(x + s * 0.30, y + s * 0.82, x + s * 0.70, y + s * 0.82, fill=fg, width=w)
    pts = []
    for i in range(41):
        t = i / 40
        pts += [x + s * (0.16 + 0.68 * t), y + s * (0.42 - 0.15 * math.sin(t * math.pi * 4))]
    c.create_line(*pts, fill=ac, width=w, smooth=True)


def _internet(c, x, y, s, fg, ac):
    w = _w(s)
    x0, y0, x1, y1 = x + s * 0.12, y + s * 0.12, x + s * 0.88, y + s * 0.88
    c.create_oval(x0, y0, x1, y1, outline=fg, width=w)
    c.create_oval(x + s * 0.34, y0, x + s * 0.66, y1, outline=ac, width=w)
    c.create_line(x + s * 0.5, y0, x + s * 0.5, y1, fill=ac, width=w)
    c.create_line(x0, y + s * 0.5, x1, y + s * 0.5, fill=ac, width=w)
    for yy in (0.30, 0.70):
        half = math.sqrt(max(0.0, 0.38 ** 2 - (yy - 0.5) ** 2))
        c.create_line(x + s * (0.5 - half), y + s * yy, x + s * (0.5 + half), y + s * yy, fill=ac, width=w)


def _later(c, x, y, s, fg, ac):
    w = _w(s)
    c.create_oval(x + s * 0.15, y + s * 0.15, x + s * 0.85, y + s * 0.85, outline=fg, width=w)
    c.create_line(x + s * 0.5, y + s * 0.5, x + s * 0.5, y + s * 0.26, fill=ac, width=w + 1)
    c.create_line(x + s * 0.5, y + s * 0.5, x + s * 0.68, y + s * 0.58, fill=ac, width=w + 1)
    for i in range(12):
        a = i * math.pi / 6
        r0, r1 = 0.30, 0.34
        c.create_line(x + s * (0.5 + r0 * math.cos(a)), y + s * (0.5 + r0 * math.sin(a)),
                      x + s * (0.5 + r1 * math.cos(a)), y + s * (0.5 + r1 * math.sin(a)), fill=fg)


def _language(c, x, y, s, fg, ac):
    w = _w(s)
    c.create_polygon(x + s * 0.10, y + s * 0.15, x + s * 0.90, y + s * 0.15, x + s * 0.90, y + s * 0.65,
                     x + s * 0.45, y + s * 0.65, x + s * 0.25, y + s * 0.85, x + s * 0.28, y + s * 0.65,
                     x + s * 0.10, y + s * 0.65, outline=fg, fill='', width=w)
    c.create_text(x + s * 0.5, y + s * 0.40, text='Aa', fill=ac, font=('TkDefaultFont', max(6, int(s * 0.25)), 'bold'))


def _network(c, x, y, s, fg, ac):
    w = _w(s)
    nodes = ((0.2, 0.3), (0.8, 0.25), (0.5, 0.75), (0.85, 0.75))
    for a, b in ((0, 1), (0, 2), (1, 2), (1, 3), (2, 3)):
        c.create_line(x + s * nodes[a][0], y + s * nodes[a][1], x + s * nodes[b][0], y + s * nodes[b][1],
                      fill=fg, width=w)
    for i, (nx, ny) in enumerate(nodes):
        r = s * 0.08
        col = ac if i == 0 else fg
        c.create_oval(x + s * nx - r, y + s * ny - r, x + s * nx + r, y + s * ny + r, fill=col, outline=col)


def _preview(c, x, y, s, fg, ac):
    w = _w(s)
    c.create_rectangle(x + s * 0.20, y + s * 0.12, x + s * 0.80, y + s * 0.90, outline=fg, width=w)
    c.create_rectangle(x + s * 0.38, y + s * 0.06, x + s * 0.62, y + s * 0.18, outline=fg, fill=ac, width=w)
    for i in range(4):
        yy = y + s * (0.32 + i * 0.15)
        c.create_line(x + s * 0.30, yy, x + s * 0.36, yy + s * 0.04, x + s * 0.42, yy - s * 0.04,
                      fill=ac, width=w)
        c.create_line(x + s * 0.48, yy, x + s * 0.72, yy, fill=fg, width=w)


def _done(c, x, y, s, fg, ac, col=None):
    w = _w(s, 0.08)
    col = col or ac
    c.create_oval(x + s * 0.08, y + s * 0.08, x + s * 0.92, y + s * 0.92, outline=col, fill=col)
    c.create_line(x + s * 0.28, y + s * 0.52, x + s * 0.44, y + s * 0.68, x + s * 0.73, y + s * 0.34,
                  fill='white', width=w, capstyle='round', joinstyle='round')


def _fail(c, x, y, s, fg, ac):
    w = _w(s, 0.08)
    c.create_oval(x + s * 0.08, y + s * 0.08, x + s * 0.92, y + s * 0.92, outline=ERROR, fill=ERROR)
    c.create_line(x + s * 0.32, y + s * 0.32, x + s * 0.68, y + s * 0.68, fill='white', width=w, capstyle='round')
    c.create_line(x + s * 0.68, y + s * 0.32, x + s * 0.32, y + s * 0.68, fill='white', width=w, capstyle='round')


def _info(c, x, y, s, fg, ac):
    c.create_oval(x + s * 0.1, y + s * 0.1, x + s * 0.9, y + s * 0.9, outline=ac, width=_w(s, 0.08))
    c.create_text(x + s * 0.5, y + s * 0.52, text='i', fill=ac,
                  font=('TkDefaultFont', max(6, int(s * 0.5)), 'bold'))


def _warn(c, x, y, s, fg, ac):
    c.create_polygon(x + s * 0.5, y + s * 0.08, x + s * 0.94, y + s * 0.88, x + s * 0.06, y + s * 0.88,
                     fill=WARN, outline=WARN)
    c.create_text(x + s * 0.5, y + s * 0.60, text='!', fill='black',
                  font=('TkDefaultFont', max(6, int(s * 0.45)), 'bold'))


def _telnet(c, x, y, s, fg, ac):
    w = _w(s)
    # terminal screen with a prompt
    c.create_rectangle(x + s * 0.08, y + s * 0.14, x + s * 0.92, y + s * 0.72, outline=fg, width=w)
    c.create_line(x + s * 0.18, y + s * 0.30, x + s * 0.30, y + s * 0.40, x + s * 0.18, y + s * 0.50,
                  fill=ac, width=w + 1)
    c.create_line(x + s * 0.36, y + s * 0.52, x + s * 0.56, y + s * 0.52, fill=ac, width=w + 1)
    c.create_line(x + s * 0.5, y + s * 0.72, x + s * 0.5, y + s * 0.82, fill=fg, width=w)
    c.create_line(x + s * 0.30, y + s * 0.84, x + s * 0.70, y + s * 0.84, fill=fg, width=w)


def _kernel(c, x, y, s, fg, ac):
    w = _w(s)
    # chip with pins and the interface name
    c.create_rectangle(x + s * 0.24, y + s * 0.24, x + s * 0.76, y + s * 0.76, outline=fg, width=w)
    for i in range(4):
        p = s * (0.32 + i * 0.12)
        c.create_line(x + p, y + s * 0.10, x + p, y + s * 0.24, fill=fg, width=w)
        c.create_line(x + p, y + s * 0.76, x + p, y + s * 0.90, fill=fg, width=w)
        c.create_line(x + s * 0.10, y + p, x + s * 0.24, y + p, fill=fg, width=w)
        c.create_line(x + s * 0.76, y + p, x + s * 0.90, y + p, fill=fg, width=w)
    c.create_text(x + s * 0.5, y + s * 0.5, text='ax0', fill=ac,
                  font=('TkDefaultFont', max(6, int(s * 0.16)), 'bold'))


def _port(c, x, y, s, fg, ac):
    w = _w(s)
    # socket (left) and plug with cable (right), a plus: 'add a port'
    c.create_rectangle(x + s * 0.06, y + s * 0.30, x + s * 0.36, y + s * 0.70, outline=fg, width=w)
    for yy in (0.42, 0.58):
        c.create_line(x + s * 0.36, y + s * yy, x + s * 0.48, y + s * yy, fill=fg, width=w + 1)
    c.create_rectangle(x + s * 0.48, y + s * 0.34, x + s * 0.68, y + s * 0.66, outline=ac, fill=ac, width=w)
    c.create_line(x + s * 0.68, y + s * 0.5, x + s * 0.80, y + s * 0.5, x + s * 0.88, y + s * 0.70,
                  fill=ac, width=w + 1, smooth=True)
    c.create_line(x + s * 0.80, y + s * 0.10, x + s * 0.80, y + s * 0.30, fill=ac, width=w + 1)
    c.create_line(x + s * 0.70, y + s * 0.20, x + s * 0.90, y + s * 0.20, fill=ac, width=w + 1)


def _beacon(c, x, y, s, fg, ac):
    w = _w(s)
    # small mast (left) sending a text bubble (right) again and again (waves)
    mx, top, foot = x + s * 0.22, y + s * 0.40, y + s * 0.92
    c.create_line(mx, top, x + s * 0.10, foot, fill=fg, width=w)
    c.create_line(mx, top, x + s * 0.34, foot, fill=fg, width=w)
    c.create_line(x + s * 0.15, y + s * 0.70, x + s * 0.29, y + s * 0.70, fill=fg, width=max(1, w - 1))
    c.create_oval(mx - s * 0.04, top - s * 0.04, mx + s * 0.04, top + s * 0.04, fill=ac, outline=ac)
    for r in (0.12, 0.20):
        rr = s * r
        c.create_arc(mx - rr, top - rr, mx + rr, top + rr, start=-30, extent=60, style='arc', outline=ac, width=w)
    # bubble with text lines
    bx0, by0, bx1, by1 = x + s * 0.46, y + s * 0.10, x + s * 0.94, y + s * 0.52
    c.create_rectangle(bx0, by0, bx1, by1, outline=fg, width=w)
    c.create_polygon(bx0 + s * 0.06, by1, bx0 + s * 0.16, by1, bx0 - s * 0.02, by1 + s * 0.12,
                     outline=fg, fill='', width=w)
    for i, ln in enumerate((0.36, 0.28, 0.32)):
        yy = by0 + s * (0.10 + i * 0.10)
        c.create_line(bx0 + s * 0.06, yy, bx0 + s * (0.06 + ln), yy, fill=ac, width=w + 1)


def _text(c, x, y, s, fg, ac):
    w = _w(s)
    # sheet with lines and a '$' (variables)
    c.create_rectangle(x + s * 0.18, y + s * 0.08, x + s * 0.78, y + s * 0.92, outline=fg, width=w)
    for i in range(5):
        yy = y + s * (0.24 + i * 0.12)
        c.create_line(x + s * 0.28, yy, x + s * (0.68 if i % 2 == 0 else 0.56), yy, fill=fg, width=w)
    c.create_oval(x + s * 0.56, y + s * 0.60, x + s * 0.92, y + s * 0.96, fill=ac, outline=ac)
    c.create_text(x + s * 0.74, y + s * 0.78, text='$', fill='white',
                  font=('TkDefaultFont', max(6, int(s * 0.22)), 'bold'))


def _clock(c, x, y, s, fg, ac):
    w = _w(s)
    # clock face with a 'repeat' arrow around it
    _later(c, x + s * 0.12, y + s * 0.12, s * 0.76, fg, ac)
    rr = s * 0.46
    cx, cy = x + s * 0.5, y + s * 0.5
    c.create_arc(cx - rr, cy - rr, cx + rr, cy + rr, start=20, extent=290, style='arc', outline=ac, width=w + 1)
    ax, ay = cx + rr * math.cos(math.radians(20)), cy - rr * math.sin(math.radians(20))
    c.create_polygon(ax - s * 0.08, ay - s * 0.02, ax + s * 0.07, ay - s * 0.04, ax, ay + s * 0.10,
                     fill=ac, outline=ac)


def _aprs(c, x, y, s, fg, ac):
    w = _w(s)
    # map pin (position) with radio waves
    cx, top = x + s * 0.40, y + s * 0.14
    r = s * 0.22
    c.create_oval(cx - r, top, cx + r, top + 2 * r, outline=fg, width=w)
    c.create_polygon(cx - r * 0.85, top + r * 1.5, cx + r * 0.85, top + r * 1.5, cx, y + s * 0.90,
                     outline=fg, fill='', width=w)
    c.create_oval(cx - r * 0.4, top + r * 0.6, cx + r * 0.4, top + r * 1.4, fill=ac, outline=ac)
    for rr in (0.16, 0.26):
        q = s * rr
        ox, oy = x + s * 0.66, y + s * 0.30
        c.create_arc(ox - q, oy - q, ox + q, oy + q, start=-40, extent=80, style='arc', outline=ac, width=w)
    c.create_line(x + s * 0.10, y + s * 0.92, x + s * 0.90, y + s * 0.92, fill=fg, width=w)


def _house(c, x, y, s, fg, ac):
    w = _w(s)
    c.create_polygon(x + s * 0.12, y + s * 0.50, x + s * 0.50, y + s * 0.14, x + s * 0.88, y + s * 0.50,
                     outline=ac, fill='', width=w + 1)
    c.create_rectangle(x + s * 0.22, y + s * 0.48, x + s * 0.78, y + s * 0.88, outline=fg, width=w)
    c.create_rectangle(x + s * 0.44, y + s * 0.62, x + s * 0.58, y + s * 0.88, outline=fg, fill=ac, width=w)


def _car(c, x, y, s, fg, ac):
    w = _w(s)
    c.create_polygon(x + s * 0.08, y + s * 0.66, x + s * 0.08, y + s * 0.50, x + s * 0.28, y + s * 0.48,
                     x + s * 0.38, y + s * 0.30, x + s * 0.70, y + s * 0.30, x + s * 0.82, y + s * 0.48,
                     x + s * 0.92, y + s * 0.52, x + s * 0.92, y + s * 0.66, outline=fg, fill='', width=w)
    c.create_line(x + s * 0.40, y + s * 0.34, x + s * 0.34, y + s * 0.48, fill=fg, width=max(1, w - 1))
    for wx in (0.28, 0.72):
        r = s * 0.09
        c.create_oval(x + s * wx - r, y + s * 0.66 - r, x + s * wx + r, y + s * 0.66 + r, fill=ac, outline=fg,
                      width=w)


def _digi(c, x, y, s, fg, ac):
    w = _w(s)
    # mast with an arrow in and an arrow out (repeats packets)
    mx = x + s * 0.50
    c.create_line(mx, y + s * 0.20, x + s * 0.36, y + s * 0.90, fill=fg, width=w)
    c.create_line(mx, y + s * 0.20, x + s * 0.64, y + s * 0.90, fill=fg, width=w)
    c.create_oval(mx - s * 0.05, y + s * 0.15, mx + s * 0.05, y + s * 0.25, fill=ac, outline=ac)
    c.create_line(x + s * 0.06, y + s * 0.30, x + s * 0.34, y + s * 0.30, fill=ac, width=w + 1, arrow='last')
    c.create_line(x + s * 0.66, y + s * 0.30, x + s * 0.94, y + s * 0.30, fill=ac, width=w + 1, arrow='last')


def _igate(c, x, y, s, fg, ac):
    # mast (radio) on the left, globe (internet) on the right, arrow from radio to internet only
    _digi(c, x - s * 0.22, y + s * 0.10, s * 0.80, fg, ac)
    _internet(c, x + s * 0.48, y + s * 0.22, s * 0.50, fg, ac)
    c.create_line(x + s * 0.36, y + s * 0.82, x + s * 0.58, y + s * 0.82, fill=ac, width=_w(s) + 1, arrow='last')


def _converse(c, x, y, s, fg, ac):
    w = _w(s)
    # two speech bubbles (group chat)
    c.create_rectangle(x + s * 0.08, y + s * 0.14, x + s * 0.62, y + s * 0.50, outline=fg, width=w)
    c.create_polygon(x + s * 0.18, y + s * 0.50, x + s * 0.30, y + s * 0.50, x + s * 0.14, y + s * 0.64,
                     outline=fg, fill='', width=w)
    c.create_rectangle(x + s * 0.40, y + s * 0.42, x + s * 0.92, y + s * 0.78, outline=ac, width=w + 1)
    c.create_polygon(x + s * 0.72, y + s * 0.78, x + s * 0.84, y + s * 0.78, x + s * 0.88, y + s * 0.92,
                     outline=ac, fill='', width=w)
    for i in range(3):
        cx = x + s * (0.54 + i * 0.12)
        c.create_oval(cx - s * 0.03, y + s * 0.57, cx + s * 0.03, y + s * 0.63, fill=ac, outline=ac)


def _mail(c, x, y, s, fg, ac):
    w = _w(s)
    # envelope (mailbox / PMS)
    c.create_rectangle(x + s * 0.10, y + s * 0.26, x + s * 0.90, y + s * 0.80, outline=fg, width=w)
    c.create_line(x + s * 0.10, y + s * 0.26, x + s * 0.50, y + s * 0.56, x + s * 0.90, y + s * 0.26,
                  fill=fg, width=w)
    c.create_oval(x + s * 0.64, y + s * 0.10, x + s * 0.94, y + s * 0.40, fill=ac, outline=ac)


def _file(c, x, y, s, fg, ac):
    w = _w(s)
    # a sheet with a folded corner and two text lines (file transfer, PACSAT)
    c.create_line(x + s * 0.24, y + s * 0.10, x + s * 0.60, y + s * 0.10, x + s * 0.78, y + s * 0.28,
                  x + s * 0.78, y + s * 0.90, x + s * 0.24, y + s * 0.90, x + s * 0.24, y + s * 0.10,
                  fill=fg, width=w)
    c.create_line(x + s * 0.60, y + s * 0.10, x + s * 0.60, y + s * 0.28, x + s * 0.78, y + s * 0.28,
                  fill=fg, width=w)
    for row in (0.50, 0.66):
        c.create_line(x + s * 0.34, y + s * row, x + s * 0.68, y + s * row, fill=ac, width=w)


def _forward(c, x, y, s, fg, ac):
    w = _w(s)
    # two envelopes and an arrow between them (mail forward to other BBS)
    for x0 in (0.04, 0.58):
        c.create_rectangle(x + s * x0, y + s * 0.34, x + s * (x0 + 0.38), y + s * 0.62, outline=fg, width=w)
        c.create_line(x + s * x0, y + s * 0.34, x + s * (x0 + 0.19), y + s * 0.48, x + s * (x0 + 0.38),
                      y + s * 0.34, fill=fg, width=max(1, w - 1))
    c.create_line(x + s * 0.30, y + s * 0.20, x + s * 0.70, y + s * 0.20, fill=ac, width=w + 1, arrow='last',
                  arrowshape=(s * 0.10, s * 0.12, s * 0.05))
    c.create_line(x + s * 0.70, y + s * 0.78, x + s * 0.30, y + s * 0.78, fill=ac, width=w + 1, arrow='last',
                  arrowshape=(s * 0.10, s * 0.12, s * 0.05))


def _emu(c, x, y, s, fg, ac):
    """ TNC2 emulator: an old terminal at a TNC that exists only in PoPT (dashed box) """
    w = _w(s)
    # terminal with a prompt
    c.create_rectangle(x + s * 0.06, y + s * 0.12, x + s * 0.52, y + s * 0.52, outline=fg, width=w)
    c.create_line(x + s * 0.13, y + s * 0.24, x + s * 0.20, y + s * 0.30, x + s * 0.13, y + s * 0.36,
                  fill=ac, width=w)
    c.create_line(x + s * 0.24, y + s * 0.38, x + s * 0.36, y + s * 0.38, fill=ac, width=w)
    c.create_line(x + s * 0.20, y + s * 0.52, x + s * 0.20, y + s * 0.60, x + s * 0.38, y + s * 0.60,
                  x + s * 0.38, y + s * 0.52, fill=fg, width=max(1, w - 1))
    # virtual TNC: dashed box with LEDs
    c.create_rectangle(x + s * 0.50, y + s * 0.62, x + s * 0.94, y + s * 0.88, outline=fg, width=w, dash=(3, 2))
    for i, col in enumerate((ac, WARN, ac)):
        cx = x + s * (0.60 + i * 0.12)
        c.create_oval(cx - s * 0.03, y + s * 0.72, cx + s * 0.03, y + s * 0.78, fill=col, outline=col)
    # cable terminal -> TNC
    c.create_line(x + s * 0.29, y + s * 0.60, x + s * 0.29, y + s * 0.75, x + s * 0.50, y + s * 0.75,
                  fill=ac, width=w)


def _stat(c, x, y, s, fg, ac):
    w = _w(s)
    # three bars on a base line (statistics)
    c.create_line(x + s * 0.12, y + s * 0.88, x + s * 0.88, y + s * 0.88, fill=fg, width=w)
    for x0, top in ((0.20, 0.58), (0.42, 0.30), (0.64, 0.46)):
        c.create_rectangle(x + s * x0, y + s * top, x + s * (x0 + 0.16), y + s * 0.88, outline=fg, width=w,
                           fill=ac if top == 0.30 else '')


def _tools(c, x, y, s, fg, ac):
    w = _w(s)
    # a wrench: ring head and a handle at an angle
    r = s * 0.17
    cx, cy = x + s * 0.32, y + s * 0.32
    c.create_arc(cx - r, cy - r, cx + r, cy + r, start=80, extent=290, style='arc', outline=fg, width=w + 1)
    c.create_line(cx + r * 0.7, cy + r * 0.7, x + s * 0.84, y + s * 0.84, fill=fg, width=w * 2.4,
                  capstyle='round')
    c.create_oval(x + s * 0.76, y + s * 0.76, x + s * 0.88, y + s * 0.88, fill=ac, outline=ac)


def _security(c, x, y, s, fg, ac):
    w = _w(s)
    # a shield with a tick
    c.create_polygon(x + s * 0.50, y + s * 0.08, x + s * 0.84, y + s * 0.22, x + s * 0.80, y + s * 0.56,
                     x + s * 0.50, y + s * 0.92, x + s * 0.20, y + s * 0.56, x + s * 0.16, y + s * 0.22,
                     outline=fg, fill='', width=w)
    c.create_line(x + s * 0.34, y + s * 0.50, x + s * 0.46, y + s * 0.62, x + s * 0.68, y + s * 0.36,
                  fill=ac, width=w * 1.6)


def _mesh(c, x, y, s, fg, ac):
    w = _w(s)
    # four nodes, each linked to the others (mesh network)
    pts = ((0.20, 0.30), (0.80, 0.22), (0.30, 0.80), (0.78, 0.74))
    for i, (x1, y1) in enumerate(pts):
        for x2, y2 in pts[i + 1:]:
            c.create_line(x + s * x1, y + s * y1, x + s * x2, y + s * y2, fill=fg, width=w)
    r = s * 0.08
    for px, py in pts:
        c.create_oval(x + s * px - r, y + s * py - r, x + s * px + r, y + s * py + r, fill=ac, outline=fg)


_DRAW = dict(station=_station, tnc=_tnc, modem=_modem, internet=_internet, later=_later, language=_language,
             network=_network, preview=_preview, done=_done, fail=_fail, info=_info, warn=_warn,
             telnet=_telnet, kernel=_kernel, port=_port, beacon=_beacon, text=_text, clock=_clock,
             aprs=_aprs, house=_house, car=_car, digi=_digi, igate=_igate, converse=_converse,
             mail=_mail, forward=_forward, emu=_emu, file=_file,
             stat=_stat, tools=_tools, security=_security, mesh=_mesh)
NAMES = tuple(_DRAW)


def draw_icon(canvas, name: str, x: float, y: float, size: float, fg: str = 'black', accent: str = ACCENT):
    fnc = _DRAW.get(name)
    if fnc is None:
        r = size * 0.15
        canvas.create_oval(x + size / 2 - r, y + size / 2 - r, x + size / 2 + r, y + size / 2 + r,
                           fill=accent, outline=accent)
        return
    fnc(canvas, x, y, size, fg, accent)


def step_marker(canvas, state: str, x: float, y: float, size: float, number: int, fg: str, accent: str):
    """ Round marker of the step list: 'done' (tick), 'current' (filled number), 'todo' (ring). """
    if state == 'done':
        _done(canvas, x, y, size, fg, accent)
        return
    if state == 'current':
        canvas.create_oval(x + 1, y + 1, x + size - 1, y + size - 1, fill=accent, outline=accent)
        col = 'white'
    else:
        canvas.create_oval(x + 1, y + 1, x + size - 1, y + size - 1, outline=fg, width=max(1, int(size * 0.07)))
        col = fg
    canvas.create_text(x + size / 2, y + size / 2, text=str(number), fill=col,
                       font=('TkDefaultFont', max(6, int(size * 0.45)), 'bold'))
