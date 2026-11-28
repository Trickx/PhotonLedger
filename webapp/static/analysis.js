// Analysis page: scatter of two values of every light (or session median) with a least-squares trend line
// and Pearson r, coloured by rig / filter / target / year, plus a box plot of the Y value per group.
(() => {
    const D = JSON.parse(document.getElementById('an-data').textContent);
    const $ = id => document.getElementById(id);
    const NS = 'http://www.w3.org/2000/svg';
    const el = (n, a, p) => { const e = document.createElementNS(NS, n); for (const k in a) e.setAttribute(k, a[k]); if (p) p.appendChild(e); return e; };
    const F = Object.fromEntries(D.fields.map(([k, label, unit, dec]) => [k, {k, label, unit, dec}]));
    const fmt = (v, d) => v == null ? '–' : Number(v).toFixed(d).replace('.', ',');
    const COLORS = ['#e0a43a', '#5aa9ff', '#3fb68b', '#ff7a7a', '#b07cff', '#4fd1c5', '#f5d76e', '#e07cd0', '#9aa4b2', '#c48a5a'];
    const state = {x: 'alt', y: 'fwhm'};
    try { Object.assign(state, JSON.parse(localStorage.getItem('pl-an') || '{}')); } catch (e) { /* no storage */ }

    for (const sel of ['an-x', 'an-y']) for (const f of D.fields) $(sel).add(new Option(f[1] + (f[2].trim() ? ` (${f[2].trim()})` : ''), f[0]));
    for (const [k, id] of [['rig', 'an-rig'], ['filter', 'an-filter']])
        [...new Set(D.rows.map(r => r[k]))].sort().forEach(v => $(id).add(new Option(v, v)));
    // sessions: newest first, value = session id
    const sess = {};
    for (const r of D.rows) if (r.sid != null && !(r.sid in sess)) sess[r.sid] = {label: r.session, t: r.t || 0};
    Object.entries(sess).sort((a, b) => b[1].t - a[1].t).forEach(([id, o]) => $('an-session').add(new Option(o.label, id)));
    const want = new URLSearchParams(location.search).get('session');            // ?session=<id> from a session page
    if (want && want in sess) state.session = want;
    for (const [x, y, label] of D.presets) {
        const b = document.createElement('button'); b.type = 'button'; b.className = 'pl-tl-src'; b.textContent = label;
        b.onclick = () => { state.x = x; state.y = y; sync(); draw(); };
        $('an-presets').appendChild(b);
    }
    const sync = () => { for (const k of ['x', 'y', 'color', 'rig', 'filter', 'session', 'level']) if (state[k] != null) $('an-' + k).value = state[k]; };
    for (const k of ['x', 'y', 'color', 'rig', 'filter', 'session', 'level']) $('an-' + k).onchange = () => { state[k] = $('an-' + k).value; draw(); };

    const median = v => { const s = [...v].sort((a, b) => a - b); const n = s.length; return n ? (n % 2 ? s[(n - 1) / 2] : (s[n / 2 - 1] + s[n / 2]) / 2) : null; };
    const q = (s, p) => s[Math.min(s.length - 1, Math.max(0, Math.round(p * (s.length - 1))))];

    function points() {
        let rows = D.rows.filter(r => (!state.rig || r.rig === state.rig) && (!state.filter || r.filter === state.filter)
                                      && (!state.session || String(r.sid) === String(state.session)));
        if (state.level === 'session') {
            const by = {};
            for (const r of rows) (by[r.sid + '|' + r[state.color || 'rig']] ||= []).push(r);
            rows = Object.values(by).map(g => {
                const o = {...g[0], n: g.length};
                for (const f of D.fields) { const v = g.map(r => r[f[0]]).filter(v => v != null); o[f[0]] = v.length ? median(v) : null; }
                return o;
            });
        }
        return rows.filter(r => r[state.x] != null && r[state.y] != null);
    }

    function draw() {
        try { localStorage.setItem('pl-an', JSON.stringify(state)); } catch (e) { /* no storage */ }
        const fx = F[state.x], fy = F[state.y], cby = state.color || 'rig';
        $('an-title').textContent = `${fy.label} gegen ${fx.label}`;
        const pts = points();
        const svg = $('an-svg'); svg.innerHTML = '';
        const W = 1000, H = 420, L = 64, R = 16, T = 12, B = 34;
        if (pts.length < 3) {
            el('text', {x: W / 2, y: H / 2, 'text-anchor': 'middle', class: 'pl-axis'}, svg).textContent = 'Zu wenige Werte für diese Auswahl';
            $('an-stats').textContent = ''; $('an-legend').innerHTML = ''; $('an-box').innerHTML = ''; return;
        }
        const xs = pts.map(p => p[state.x]).sort((a, b) => a - b), ys = pts.map(p => p[state.y]).sort((a, b) => a - b);
        // axis from the 2nd to 98th percentile (single outliers must not squash the cloud)
        let x0 = q(xs, .02), x1 = q(xs, .98), y0 = q(ys, .02), y1 = q(ys, .98);
        const px = (x1 - x0) * .06 || 1, py = (y1 - y0) * .08 || 1; x0 -= px; x1 += px; y0 -= py; y1 += py;
        const X = v => L + (Math.min(Math.max(v, x0), x1) - x0) / (x1 - x0) * (W - L - R);
        const Y = v => T + (y1 - Math.min(Math.max(v, y0), y1)) / (y1 - y0) * (H - T - B);
        for (let i = 0; i <= 4; i++) {
            const vy = y0 + (y1 - y0) * i / 4, vx = x0 + (x1 - x0) * i / 4;
            el('line', {x1: L, x2: W - R, y1: Y(vy), y2: Y(vy), class: 'pl-grid'}, svg);
            el('text', {x: L - 6, y: Y(vy) + 4, 'text-anchor': 'end', class: 'pl-axis'}, svg).textContent = fmt(vy, fy.dec) + fy.unit;
            el('text', {x: X(vx), y: H - 12, 'text-anchor': i === 0 ? 'start' : i === 4 ? 'end' : 'middle', class: 'pl-axis'}, svg).textContent = fmt(vx, fx.dec) + fx.unit;
        }
        const groups = [...new Set(pts.map(p => p[cby]))].sort();
        const color = Object.fromEntries(groups.map((g, i) => [g, COLORS[i % COLORS.length]]));
        const r = state.level === 'session' ? 4.5 : 2.4;
        for (const p of pts) {
            const c = el('circle', {cx: X(p[state.x]), cy: Y(p[state.y]), r, fill: color[p[cby]], 'fill-opacity': .65}, svg);
            el('title', {}, c).textContent = `${p.session} · ${p.rig} · ${p.filter}\n${fx.label} ${fmt(p[state.x], fx.dec)}${fx.unit} · ${fy.label} ${fmt(p[state.y], fy.dec)}${fy.unit}${p.n ? ` · ${p.n} Lights` : ''}`;
            c.style.cursor = 'pointer';
            c.onclick = () => { if (p.sid) location.href = `/session/${p.sid}?nacht=1#stars`; };
        }
        // least squares + Pearson r per group (different rigs / filters do not belong on one line)
        const fit = ps => {
            const n = ps.length; if (n < 8) return null;
            const mx = ps.reduce((a, p) => a + p[state.x], 0) / n, my = ps.reduce((a, p) => a + p[state.y], 0) / n;
            let sxy = 0, sxx = 0, syy = 0;
            for (const p of ps) { const dx = p[state.x] - mx, dy = p[state.y] - my; sxy += dx * dy; sxx += dx * dx; syy += dy * dy; }
            if (!sxx || !syy) return null;
            const xs_ = ps.map(p => p[state.x]);
            return {k: sxy / sxx, d: my - sxy / sxx * mx, r: sxy / Math.sqrt(sxx * syy), lo: Math.min(...xs_), hi: Math.max(...xs_)};
        };
        const strength = rr => Math.abs(rr) >= .7 ? 'stark' : Math.abs(rr) >= .4 ? 'mäßig' : Math.abs(rr) >= .2 ? 'schwach' : 'kaum';
        const fits = {};
        for (const g of groups) {
            const f = fit(pts.filter(p => p[cby] === g)); fits[g] = f;
            if (f) el('line', {x1: X(f.lo), y1: Y(f.k * f.lo + f.d), x2: X(f.hi), y2: Y(f.k * f.hi + f.d), class: 'pl-an-trend', stroke: color[g]}, svg);
        }
        $('an-stats').textContent = `${pts.length} ${state.level === 'session' ? 'Sessions' : 'Lights'} · r je Gruppe in der Legende`;
        $('an-legend').innerHTML = groups.map(g => `<span><i class="pl-legend-dot" style="background:${color[g]}"></i>${g}`
            + (fits[g] ? ` <small>r = ${fmt(fits[g].r, 2)} (${strength(fits[g].r)})</small>` : '') + '</span>').join('');
        box(pts, groups, color, fy, cby);
    }

    function box(pts, groups, color, fy, cby) {
        const svg = $('an-box'); svg.innerHTML = '';
        const ROW = 26, L = 200, R = 16, T = 8, B = 26, W = 1000, H = T + groups.length * ROW + B;
        svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
        const all = pts.map(p => p[state.y]).sort((a, b) => a - b);
        let v0 = q(all, .01), v1 = q(all, .99); const pad = (v1 - v0) * .05 || 1; v0 -= pad; v1 += pad;
        const X = v => L + (Math.min(Math.max(v, v0), v1) - v0) / (v1 - v0) * (W - L - R);
        for (let i = 0; i <= 4; i++) {
            const v = v0 + (v1 - v0) * i / 4;
            el('line', {x1: X(v), x2: X(v), y1: T, y2: H - B, class: 'pl-grid'}, svg);
            el('text', {x: X(v), y: H - 8, 'text-anchor': 'middle', class: 'pl-axis'}, svg).textContent = fmt(v, fy.dec) + fy.unit;
        }
        groups.forEach((g, i) => {
            const v = pts.filter(p => p[cby] === g).map(p => p[state.y]).sort((a, b) => a - b);
            const y = T + i * ROW + ROW / 2;
            el('text', {x: L - 8, y: y + 4, 'text-anchor': 'end', class: 'pl-axis'}, svg).textContent = `${g} (${v.length})`;
            if (!v.length) return;
            const c = color[g];
            el('line', {x1: X(q(v, .05)), x2: X(q(v, .95)), y1: y, y2: y, stroke: c, 'stroke-width': 1.5}, svg);
            el('rect', {x: X(q(v, .25)), y: y - 7, width: Math.max(2, X(q(v, .75)) - X(q(v, .25))), height: 14, fill: c, 'fill-opacity': .35, stroke: c}, svg);
            const m = el('line', {x1: X(median(v)), x2: X(median(v)), y1: y - 9, y2: y + 9, stroke: c, 'stroke-width': 3}, svg);
            el('title', {}, m).textContent = `${g}: Median ${fmt(median(v), fy.dec)}${fy.unit}, mittlere Hälfte ${fmt(q(v, .25), fy.dec)}–${fmt(q(v, .75), fy.dec)}${fy.unit}`;
        });
    }
    sync(); draw();
})();
