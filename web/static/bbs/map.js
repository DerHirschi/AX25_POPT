// PoPT BBS-Web: APRS map (PRIO 66, K1/K2). Own small map view, no outside library and no request to any other
// host: Web Mercator, a Maidenhead grid as background, APRS symbols from /api/map/icon, with map tiles on
// (K2 'cache', K3 'fetch', offline 'folder' and 'mbtiles') the tiles from /api/map/tile under the grid - fetched, if at all, by PoPT. Everything from APRS came over
// radio or the internet and is hostile: texts only via textContent, numbers via Number().
'use strict';
(function () {
  const TILE = 256;
  const ZMIN = 2;
  const ZMAX = 16;
  const POLL_MS = 30000;
  const ICON_PX = 24;
  const ICON_RETRY_MS = 1500;   // one more try of a symbol that failed
  const LABEL_MAX = 300;        // more visible markers: symbols without labels
  const KIND = { station: 'Station', wx: 'Wetterstation', object: 'Objekt', item: 'Item' };
  const FIELD = 'ABCDEFGHIJKLMNOPQR';
  const SUB = 'abcdefghijklmnopqrstuvwx';
  const TILE_KEEP = 400;      // tile images kept in memory
  const TILE_RETRY_MS = 30000;
  const TILE_RETRY_FETCH_MS = 4000;   // 'fetch': PoPT fetches a few per second, ask again soon

  let api = null;
  let shown = false;
  let view = null;            // { lat, lon, z }
  let data = { items: [], own: null };
  let timer = null;
  let fetchTimer = null;
  let busy = false;
  let drag = null;
  let meta = null;            // { enabled, max_age_min, truncated, tiles, attribution } of the last answer
  const tiles = new Map();    // 'z/x/y' -> { img, ok, failed }
  let tileFrame = 0;
  let track = null;           // { id, points: [[ts, lat, lon], ...] } of the station in the info box (DEV-APRS map_track)
  let trackLine = null;       // the 'Spur: ...' line of the info box

  const $ = function (id) { return document.getElementById(id); };

  function el(tag, text, cls) {
    const e = document.createElement(tag);
    if (text !== undefined && text !== null) { e.textContent = String(text); }
    if (cls) { e.className = cls; }
    return e;
  }

  // ------------------------------------------------------------------ projection
  function worldSize(z) { return TILE * Math.pow(2, z); }
  function clampLat(lat) { return Math.max(-85.05, Math.min(85.05, lat)); }
  function toX(lon, z) { return (lon + 180) / 360 * worldSize(z); }
  function toY(lat, z) {
    const r = clampLat(lat) * Math.PI / 180;
    return (1 - Math.log(Math.tan(r) + 1 / Math.cos(r)) / Math.PI) / 2 * worldSize(z);
  }
  function toLon(x, z) { return x / worldSize(z) * 360 - 180; }
  function toLat(y, z) {
    const n = Math.PI - 2 * Math.PI * y / worldSize(z);
    return 180 / Math.PI * Math.atan(0.5 * (Math.exp(n) - Math.exp(-n)));
  }
  function normLon(lon) { return ((lon + 180) % 360 + 360) % 360 - 180; }

  function box() {
    const c = $('map-canvas');
    return { w: c.clientWidth, h: c.clientHeight };
  }

  // screen position of lat/lon (the copy of the world nearest to the centre)
  function screen(lat, lon) {
    const b = box();
    const ws = worldSize(view.z);
    let dx = toX(lon, view.z) - toX(view.lon, view.z);
    if (dx > ws / 2) { dx -= ws; } else if (dx < -ws / 2) { dx += ws; }
    return { x: b.w / 2 + dx, y: b.h / 2 + toY(lat, view.z) - toY(view.lat, view.z) };
  }

  function latLonAt(px, py) {
    const b = box();
    const x = toX(view.lon, view.z) + px - b.w / 2;
    const y = toY(view.lat, view.z) + py - b.h / 2;
    return { lat: clampLat(toLat(y, view.z)), lon: normLon(toLon(x, view.z)) };
  }

  function bboxText() {
    const b = box();
    // the box below is 10 % wider on each side: from 1/1.2 of the world on it would wrap around and become a
    // date-line box that leaves out most stations (hunt R42 W-H10) - whole width then, no box
    if (b.w * 1.2 >= worldSize(view.z)) { return ''; }
    const nw = latLonAt(-b.w * 0.1, -b.h * 0.1);
    const se = latLonAt(b.w * 1.1, b.h * 1.1);
    return [se.lat, nw.lon, nw.lat, se.lon].map(function (v) { return v.toFixed(4); }).join(',');
  }

  // ------------------------------------------------------------------ grid background
  function gridStep() {
    // Maidenhead: field 20x10 deg, square 2x1 deg, subsquare 5x2.5 min
    if (view.z >= 10) { return { lon: 5 / 60, lat: 2.5 / 60, level: 3 }; }
    if (view.z >= 5) { return { lon: 2, lat: 1, level: 2 }; }
    return { lon: 20, lat: 10, level: 1 };
  }

  function locator(lat, lon, level) {
    const x = lon + 180;
    const y = lat + 90;
    let s = FIELD.charAt(Math.floor(x / 20)) + FIELD.charAt(Math.floor(y / 10));
    if (level >= 2) { s += String(Math.floor(x % 20 / 2)) + String(Math.floor(y % 10)); }
    if (level >= 3) { s += SUB.charAt(Math.floor(x % 2 * 12)) + SUB.charAt(Math.floor(y % 1 * 24)); }
    return s;
  }

  function drawGrid() {
    const c = $('map-canvas');
    const b = box();
    const ratio = window.devicePixelRatio || 1;
    if (c.width !== Math.round(b.w * ratio) || c.height !== Math.round(b.h * ratio)) {
      c.width = Math.round(b.w * ratio);
      c.height = Math.round(b.h * ratio);
    }
    const g = c.getContext('2d');
    g.setTransform(ratio, 0, 0, ratio, 0, 0);
    const css = getComputedStyle(document.documentElement);
    const line = css.getPropertyValue('--line').trim() || '#ccc';
    const mute = css.getPropertyValue('--mute').trim() || '#666';
    const accent = css.getPropertyValue('--accent').trim() || '#06c';
    const bg = css.getPropertyValue('--bg').trim() || '#fff';
    g.fillStyle = css.getPropertyValue('--hi').trim() || '#eef';
    g.fillRect(0, 0, b.w, b.h);
    const withTiles = meta && meta.tiles !== 'off';
    if (withTiles) { drawTiles(g, b); }
    g.globalAlpha = withTiles ? 0.45 : 1;
    const st = gridStep();
    const tl = latLonAt(0, 0);
    const br = latLonAt(b.w, b.h);
    const lat0 = Math.floor(br.lat / st.lat) * st.lat;
    const span = b.w >= worldSize(view.z) ? 360 : ((br.lon - tl.lon + 360) % 360 || 360);
    const lon0 = Math.floor(tl.lon / st.lon) * st.lon;
    const cells = Math.ceil(span / st.lon) + 2;
    g.lineWidth = 1;
    g.font = '12px system-ui, sans-serif';
    g.textAlign = 'center';
    g.textBaseline = 'middle';
    for (let i = 0; i <= cells && i < 400; i++) {
      const lon = lon0 + i * st.lon;
      const x = Math.round(screen(0, normLon(lon)).x) + 0.5;
      const field = Math.abs(lon / 20 - Math.round(lon / 20)) < 1e-9;
      g.strokeStyle = field ? accent : line;
      g.beginPath(); g.moveTo(x, 0); g.lineTo(x, b.h); g.stroke();
    }
    for (let lat = lat0; lat <= tl.lat + st.lat && lat <= 90; lat += st.lat) {
      const y = Math.round(screen(lat, view.lon).y) + 0.5;
      const field = Math.abs(lat / 10 - Math.round(lat / 10)) < 1e-9;
      g.strokeStyle = field ? accent : line;
      g.beginPath(); g.moveTo(0, y); g.lineTo(b.w, y); g.stroke();
    }
    // labels in the cells, when there is room
    const cw = screen(0, st.lon).x - screen(0, 0).x;
    const ch = Math.abs(screen(st.lat, view.lon).y - screen(0, view.lon).y);
    g.globalAlpha = 1;
    if (cw > 36 && ch > 18) {
      g.fillStyle = withTiles ? '#000' : mute;
      g.strokeStyle = withTiles ? '#fff' : bg;
      g.lineWidth = withTiles ? 3 : 0;
      for (let i = 0; i <= cells && i < 400; i++) {
        const lon = normLon(lon0 + (i + 0.5) * st.lon);
        for (let lat = lat0 + st.lat / 2; lat <= tl.lat + st.lat && lat < 90; lat += st.lat) {
          if (lat < -90) { continue; }
          const p = screen(lat, lon);
          if (p.x < -40 || p.x > b.w + 40 || p.y < -20 || p.y > b.h + 20) { continue; }
          if (withTiles) { g.strokeText(locator(lat, lon, st.level), p.x, p.y); }
          g.fillText(locator(lat, lon, st.level), p.x, p.y);
        }
      }
    }
  }

  // ------------------------------------------------------------------ tiles (K2)
  // Only from PoPT (/api/map/tile, tiles the GUI map stored). A missing tile leaves the grid; it is asked
  // again after TILE_RETRY_MS at the earliest.
  function tileImage(z, x, y) {
    const key = z + '/' + x + '/' + y;
    let t = tiles.get(key);
    const retry = meta && meta.tiles === 'fetch' ? TILE_RETRY_FETCH_MS : TILE_RETRY_MS;
    if (t && t.failed && Date.now() - t.failed > retry) { tiles.delete(key); t = null; }
    if (t) { tiles.delete(key); tiles.set(key, t); return t; }               // most recent last
    t = { img: new Image(), ok: false, failed: 0 };
    t.img.onload = function () { t.ok = true; scheduleRedraw(); };
    t.img.onerror = function () { t.failed = Date.now(); };
    t.img.src = '/api/map/tile?z=' + z + '&x=' + x + '&y=' + y;
    tiles.set(key, t);
    while (tiles.size > TILE_KEEP) { tiles.delete(tiles.keys().next().value); }
    return t;
  }

  function scheduleRedraw() {
    if (tileFrame) { return; }
    tileFrame = window.requestAnimationFrame(function () { tileFrame = 0; redraw(); });
  }

  function drawTiles(g, b) {
    const z = view.z;
    const n = Math.pow(2, z);
    const left = toX(view.lon, z) - b.w / 2;
    const top = toY(view.lat, z) - b.h / 2;
    const tx0 = Math.floor(left / TILE);
    const tx1 = Math.floor((left + b.w) / TILE);
    const ty0 = Math.max(0, Math.floor(top / TILE));
    const ty1 = Math.min(n - 1, Math.floor((top + b.h) / TILE));
    for (let ty = ty0; ty <= ty1; ty++) {
      for (let tx = tx0; tx <= tx1 && tx - tx0 < 64; tx++) {
        const t = tileImage(z, ((tx % n) + n) % n, ty);
        if (t.ok) { g.drawImage(t.img, Math.round(tx * TILE - left), Math.round(ty * TILE - top), TILE, TILE); }
      }
    }
  }

  // ------------------------------------------------------------------ track of the selected station
  function drawTrack() {
    if (!track || track.points.length < 2) { return; }
    const g = $('map-canvas').getContext('2d');
    const color = getComputedStyle(document.documentElement).getPropertyValue('--accent').trim() || '#0b5cad';
    g.save();
    g.lineJoin = 'round';
    g.lineCap = 'round';
    g.beginPath();
    track.points.forEach(function (p, i) {
      const s = screen(Number(p[1]), Number(p[2]));
      if (i) { g.lineTo(s.x, s.y); } else { g.moveTo(s.x, s.y); }
    });
    g.lineWidth = 6;                    // dark halo: visible on light tiles and on the grid alike
    g.strokeStyle = 'rgba(0, 0, 0, 0.55)';
    g.stroke();
    g.lineWidth = 3;
    g.strokeStyle = color;
    g.stroke();
    g.fillStyle = color;
    track.points.forEach(function (p) {
      const s = screen(Number(p[1]), Number(p[2]));
      g.beginPath(); g.arc(s.x, s.y, 2.5, 0, 2 * Math.PI); g.fill();
    });
    g.restore();
  }

  function loadTrack(id, poll) {
    if (!meta || !meta.tracks) { return; }
    api('GET', '/api/map/track?id=' + encodeURIComponent(id), null, poll === true).then(function (r) {
      const box = $('map-info');
      if (box.hidden || box.getAttribute('data-id') !== id) { return; }     // another station meanwhile
      const pts = r.status === 200 && Array.isArray(r.data.points) ? r.data.points : [];
      track = { id: id, points: pts };
      const line = trackLine;
      if (line) {
        line.textContent = pts.length > 1 ? 'Spur: ' + pts.length + ' Punkte, der erste ' + ago(pts[0][0])
          + (r.data.truncated ? ' (gekürzt)' : '') : (r.status === 200 ? 'Keine Spur gespeichert.' : '');
      }
      redraw();
    }).catch(function () { /* the map stays as it is */ });
  }

  function clearTrack() {
    track = null;
    redraw();
  }

  // ------------------------------------------------------------------ markers
  function ago(last) {
    if (!last) { return ''; }
    const min = Math.max(0, Math.round((Date.now() / 1000 - Number(last)) / 60));
    return min < 1 ? 'gerade eben' : (min < 120 ? 'vor ' + min + ' min' : 'vor ' + Math.round(min / 60) + ' h');
  }

  function num(v, unit, digits) {
    return (v === null || v === undefined) ? null : Number(v).toFixed(digits || 0).replace('.', ',') + ' ' + unit;
  }

  function labelOf(it) {
    if (it.kind === 'wx' && it.wx && it.wx.temp !== null && it.wx.temp !== undefined) {
      return it.id + ' ' + num(it.wx.temp, '°C', 1);
    }
    return it.id;
  }

  function marker(it, own) {
    const m = el('button', null, 'map-mark' + (own ? ' own' : ''));
    m.type = 'button';
    if (it.icon) {
      const img = el('img');
      // a symbol fetch can fail at the first opening (the browser's pre-connects meet the limit of silent
      // connections per IP): load it once more, else the marker stays broken until a reload (APRS>WEB-8 W1)
      img.addEventListener('error', function retry() {
        img.removeEventListener('error', retry);
        setTimeout(function () { img.src = img.src; }, ICON_RETRY_MS);
      });
      img.src = '/api/map/icon?f=' + encodeURIComponent(it.icon);
      img.width = ICON_PX; img.height = ICON_PX; img.alt = '';
      m.appendChild(img);
      if (it.overlay) { m.appendChild(el('span', it.overlay, 'ovl')); }
    } else {
      m.appendChild(el('span', '', 'dot'));
    }
    m.appendChild(el('span', own ? it.call : labelOf(it), 'lbl'));
    m.setAttribute('aria-label', own ? 'Eigene Station ' + it.call : (KIND[it.kind] || '') + ' ' + it.id);
    if (!own) { m.addEventListener('click', function (ev) { ev.stopPropagation(); showInfo(it); }); }
    return m;
  }

  function drawMarkers() {
    const layer = $('map-marks');
    while (layer.firstChild) { layer.removeChild(layer.firstChild); }
    const b = box();
    const withIs = $('map-is').checked;
    const kind = $('map-kind').value;           // '' = all; objects and items are one group
    const list = data.items.filter(function (it) {
      const group = it.kind === 'item' ? 'object' : it.kind;
      return (withIs || it.via !== 'is') && (!kind || group === kind);
    });
    const shown = [];
    list.forEach(function (it) {
      const p = screen(it.lat, it.lon);
      if (p.x < -30 || p.x > b.w + 30 || p.y < -30 || p.y > b.h + 30) { return; }
      shown.push([it, p]);
    });
    // many markers: the labels cover each other completely - only symbols, the label on click (APRS>WEB-8 W2)
    layer.classList.toggle('nolbl', shown.length > LABEL_MAX);
    const drawn = shown.length;
    shown.forEach(function (pair) {
      const it = pair[0], p = pair[1];
      const m = marker(it, false);
      m.style.left = Math.round(p.x - ICON_PX / 2) + 'px';
      m.style.top = Math.round(p.y - ICON_PX / 2) + 'px';
      layer.appendChild(m);
    });
    if (data.own) {
      const p = screen(data.own.lat, data.own.lon);
      const m = marker(data.own, true);
      m.style.left = Math.round(p.x - ICON_PX / 2) + 'px';
      m.style.top = Math.round(p.y - ICON_PX / 2) + 'px';
      layer.appendChild(m);
    }
    return drawn;
  }

  function showInfo(it) {
    const box = $('map-info');
    while (box.firstChild) { box.removeChild(box.firstChild); }
    box.appendChild(el('strong', it.id));
    box.appendChild(el('span', ' ' + (KIND[it.kind] || '') + (it.via === 'is' ? ' (APRS-IS)' : ' (Funk)'), 'mute'));
    const rows = [['Gehört', ago(it.last)], ['Gemeldet von', it.reporter || null],
      ['Kurs', num(it.course, '°')], ['Geschwindigkeit', num(it.speed, 'km/h')], ['Höhe', num(it.alt, 'm')]];
    if (it.wx) {
      rows.push(['Temperatur', num(it.wx.temp, '°C', 1)], ['Wind', num(it.wx.wind, 'm/s', 1)],
        ['Böen', num(it.wx.gust, 'm/s', 1)], ['Windrichtung', num(it.wx.dir, '°')],
        ['Regen 1 h', num(it.wx.rain_1h, 'mm', 1)], ['Luftdruck', num(it.wx.press, 'hPa', 1)],
        ['Feuchte', num(it.wx.hum, '%')]);
    }
    rows.push(['Position', Number(it.lat).toFixed(4) + ', ' + Number(it.lon).toFixed(4) + ' (' + locator(it.lat, it.lon, 3) + ')']);
    const dl = el('dl');
    rows.forEach(function (r) {
      if (!r[1]) { return; }
      dl.appendChild(el('dt', r[0]));
      dl.appendChild(el('dd', r[1]));
    });
    box.appendChild(dl);
    if (it.comment) { box.appendChild(el('p', it.comment, 'comment')); }
    trackLine = null;
    if (meta && meta.tracks) {
      trackLine = el('p', 'Spur wird geladen …', 'mute');
      box.appendChild(trackLine);
    }
    const close = el('button', 'Schließen', 'link');
    close.type = 'button';
    close.addEventListener('click', function () { box.hidden = true; box.removeAttribute('data-id'); clearTrack(); });
    box.appendChild(close);
    box.setAttribute('data-id', it.id);
    box.hidden = false;
    if (!track || track.id !== it.id) { track = null; redraw(); }
    loadTrack(it.id);
  }

  function redraw() {
    if (!shown || !view) { return; }
    drawGrid();
    drawTrack();
    const n = drawMarkers();
    $('map-zoom').textContent = 'Zoom ' + view.z;
    if (meta) {
      say(meta.enabled === false ? 'APRS ist auf dieser Station aus oder liefert noch keine Daten.'
        : n + ' sichtbar, gehört in den letzten ' + Number(meta.max_age_min) + ' min' +
          (meta.truncated ? ' – zu viele Einträge, bitte Ausschnitt verkleinern.' : '.'));
    }
  }

  // ------------------------------------------------------------------ data
  function say(text) { $('map-status').textContent = text || ''; }

  function load(poll) {
    if (!shown || busy) { return; }
    busy = true;
    const bb = view ? bboxText() : '';
    api('GET', '/api/map/items' + (bb ? '?bbox=' + bb : ''), null, poll === true).then(function (r) {
      busy = false;
      if (r.status === 503) { meta = null; say('Die Karte ist gerade nicht verfügbar.'); return; }
      if (r.status !== 200) { meta = null; say('Kartendaten nicht geladen (' + r.status + ').'); return; }
      const d = r.data;
      data = { items: Array.isArray(d.items) ? d.items : [], own: d.own || null };
      meta = { enabled: d.enabled, max_age_min: d.max_age_min, truncated: d.truncated === true,
        tiles: ['cache', 'fetch', 'folder', 'mbtiles'].indexOf(d.tiles) >= 0 ? d.tiles : 'off', attribution: typeof d.attribution === 'string' ? d.attribution : '',
        tracks: d.tracks === true, tile_zmax: Number.isInteger(d.tile_zmax) ? d.tile_zmax : ZMAX };
      $('map-attr').textContent = meta.attribution;
      $('map-attr').hidden = !meta.attribution;
      $('map-hint').textContent = meta.tiles === 'fetch'
        ? 'Hintergrund: Kartenkacheln über PoPT; fehlende lädt der PoPT-Rechner nach und nach von OpenStreetMap. Der Browser fragt keinen fremden Server.'
        : meta.tiles === 'folder'
        ? 'Hintergrund: Kartenkacheln aus dem Ordner, den der Sysop befüllt hat; wo keine liegen, das Maidenhead-Gitter. Der Browser fragt keinen fremden Server.'
        : meta.tiles === 'mbtiles'
        ? 'Hintergrund: Kartenkacheln aus der MBTiles-Datei, die der Sysop hinterlegt hat; wo keine sind, das Maidenhead-Gitter. Der Browser fragt keinen fremden Server.'
        : meta.tiles === 'cache'
        ? 'Hintergrund: Kartenkacheln, die PoPT gespeichert hat; wo keine liegen, das Maidenhead-Gitter. Der Browser fragt keinen fremden Server.'
        : 'Hintergrund: Maidenhead-Gitter (Felder, Quadrate, Unterquadrate). Keine Kartenkacheln, der Browser fragt keinen fremden Server.';
      if (!view) { firstView(); }
      view.z = Math.min(view.z, zmax());
      redraw();
      if (track && !$('map-info').hidden) { loadTrack(track.id, poll); }  // the track grows with the station
    }).catch(function () { busy = false; say('Server nicht erreichbar.'); });
  }

  function firstView() {
    if (data.own) { view = { lat: data.own.lat, lon: data.own.lon, z: 8 }; return; }
    if (data.items.length) {
      const it = data.items[0];
      view = { lat: it.lat, lon: it.lon, z: 7 };
      return;
    }
    view = { lat: 51, lon: 10, z: 4 };
  }

  function loadSoon() {
    if (fetchTimer) { clearTimeout(fetchTimer); }
    fetchTimer = setTimeout(function () { fetchTimer = null; load(); }, 500);
  }

  // ------------------------------------------------------------------ interaction
  // O3: with an offline source ('folder', 'mbtiles') no zooming past its last zoom level - only the grid there
  function zmax() {
    if (!meta || (meta.tiles !== 'folder' && meta.tiles !== 'mbtiles')) { return ZMAX; }
    return Math.max(ZMIN, Math.min(ZMAX, meta.tile_zmax));
  }

  function zoomAt(dz, px, py) {
    const z = Math.max(ZMIN, Math.min(zmax(), view.z + dz));
    if (z === view.z) { return; }
    const b = box();
    const here = latLonAt(px === undefined ? b.w / 2 : px, py === undefined ? b.h / 2 : py);
    const dx = (px === undefined ? b.w / 2 : px) - b.w / 2;
    const dy = (py === undefined ? b.h / 2 : py) - b.h / 2;
    view.z = z;
    view.lat = clampLat(toLat(toY(here.lat, z) - dy, z));
    view.lon = normLon(toLon(toX(here.lon, z) - dx, z));
    redraw();
    loadSoon();
  }

  function wire() {
    const area = $('map-area');
    area.addEventListener('pointerdown', function (ev) {
      if (ev.target.closest('.map-mark')) { return; }
      drag = { x: ev.clientX, y: ev.clientY, lat: view.lat, lon: view.lon };
      area.setPointerCapture(ev.pointerId);
    });
    area.addEventListener('pointermove', function (ev) {
      if (!drag) { return; }
      const z = view.z;
      view.lat = clampLat(toLat(toY(drag.lat, z) - (ev.clientY - drag.y), z));
      view.lon = normLon(toLon(toX(drag.lon, z) - (ev.clientX - drag.x), z));
      redraw();
    });
    const end = function () { if (drag) { drag = null; loadSoon(); } };
    area.addEventListener('pointerup', end);
    area.addEventListener('pointercancel', end);
    area.addEventListener('wheel', function (ev) {
      ev.preventDefault();
      const r = area.getBoundingClientRect();
      zoomAt(ev.deltaY < 0 ? 1 : -1, ev.clientX - r.left, ev.clientY - r.top);
    }, { passive: false });
    $('map-in').addEventListener('click', function () { zoomAt(1); });
    $('map-out').addEventListener('click', function () { zoomAt(-1); });
    $('map-home').addEventListener('click', function () { view = null; firstView(); redraw(); loadSoon(); });
    $('map-is').addEventListener('change', redraw);
    $('map-kind').addEventListener('change', redraw);
    window.addEventListener('resize', function () { if (shown) { redraw(); } });
    document.addEventListener('visibilitychange', function () { if (shown && !document.hidden) { load(); } });
  }

  window.PoptMap = {
    show: function (apiFn) {
      api = apiFn;
      shown = true;
      if (view) { redraw(); }
      load();
      if (!timer) { timer = setInterval(function () { if (!document.hidden) { load(true); } }, POLL_MS); }   // no activity (W-H4)
    },
    hide: function () {
      shown = false;
      track = null;
      if (timer) { clearInterval(timer); timer = null; }
    },
    // for the tests of the page logic (no DOM needed)
    _locator: locator,
  };

  document.addEventListener('DOMContentLoaded', wire);
})();
