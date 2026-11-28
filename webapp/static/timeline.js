// Charts on one time axis (night of a session, or the course over all sessions) with a shared crosshair:
// moving over any chart fills a value table (fixed size, nothing below jumps); a click shows one light /
// opens a session. The sources (WBPP, PHD2 …) can be switched off; the choice is remembered in the browser.
(() => {
    const host = document.getElementById('pl-tl');
    const src = document.getElementById('pl-tl-data');
    if (!host || !src) return;
    const D = JSON.parse(src.textContent);
    const NS = 'http://www.w3.org/2000/svg';
    const W = 1000, L = 80, R = 14, T = 8, B = 20, H = 130, LANE = 26;
    const night = D.kind === 'night';
    const X = t => L + (t - D.t0) / ((D.t1 - D.t0) || 1) * (W - L - R);
    const tAt = x => D.t0 + (x - L) / (W - L - R) * (D.t1 - D.t0);
    const pad2 = n => String(n).padStart(2, '0');
    const fmtT = t => { const d = new Date(t); return night ? `${pad2(d.getUTCHours())}:${pad2(d.getUTCMinutes())}`
                                                           : `${pad2(d.getUTCDate())}.${pad2(d.getUTCMonth() + 1)}.${String(d.getUTCFullYear()).slice(2)}`; };
    const fmtV = (v, dec) => v == null ? '–' : Number(v).toFixed(dec).replace('.', ',');
    const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
    const el = (name, attrs, parent) => { const e = document.createElementNS(NS, name);
        for (const k in attrs) e.setAttribute(k, attrs[k]); if (parent) parent.appendChild(e); return e; };

    const readout = document.getElementById('pl-tl-readout');
    const detail = document.getElementById('pl-tl-detail');
    const switches = document.getElementById('pl-tl-sources');

    // ---- sources that can be switched off
    const KEY = 'pl-tl-off';
    let off = new Set();
    try { off = new Set(JSON.parse(localStorage.getItem(KEY) || '[]')); } catch (e) { /* no storage */ }
    const shown = s => !s || !off.has(s);
    if (switches && D.sources) {
        for (const so of D.sources) {
            const b = document.createElement('button');
            b.type = 'button';
            b.className = 'pl-tl-src';
            b.textContent = so.label;
            if (!so.on) { b.disabled = true; b.classList.add('none'); b.title = 'keine Daten in dieser Session'; }
            const sync = () => { b.classList.toggle('on', so.on && !off.has(so.key)); b.setAttribute('aria-pressed', String(so.on && !off.has(so.key)));
                                 if (so.on) b.title = off.has(so.key) ? 'Einblenden' : 'Ausblenden'; };
            b.onclick = () => {
                off.has(so.key) ? off.delete(so.key) : off.add(so.key);
                try { localStorage.setItem(KEY, JSON.stringify([...off])); } catch (e) { /* no storage */ }
                sync(); render();
            };
            sync();
            switches.appendChild(b);
        }
    }

    let cursors = [], charts = [], cells = [], selected = null;
    const expOf = id => D.exposures.find(e => String(e[2]) === String(id));

    // the selected light: a light blue band over its exposure in every chart (behind the data)
    function markSelected() {
        host.querySelectorAll('.pl-tl-sel').forEach(r => r.remove());
        const e = selected != null && expOf(selected);
        if (!e) return;
        host.querySelectorAll('.pl-tl-svg').forEach(svg => {
            const h = svg.viewBox.baseVal.height;
            const x0 = X(e[0]), w = Math.max(3, X(e[1]) - x0);
            const r = el('rect', {x: x0 - (w < 3 ? 1.5 : 0), y: T, width: w, height: h - T - B, class: 'pl-tl-sel'});
            svg.insertBefore(r, svg.firstChild);
        });
    }

    function xTicks(svg, h) {
        const n = 6;
        for (let i = 0; i <= n; i++) {
            const t = D.t0 + (D.t1 - D.t0) * i / n, x = X(t);
            el('line', {x1: x, x2: x, y1: T, y2: h - B, class: 'pl-grid pl-grid-v'}, svg);
            el('text', {x, y: h - 5, 'text-anchor': i === 0 ? 'start' : i === n ? 'end' : 'middle', class: 'pl-axis'}, svg).textContent = fmtT(t);
        }
    }
    function bands(svg, h) {
        for (const [a, b, label, s] of D.gaps || []) {
            if (!shown(s)) continue;
            const r = el('rect', {x: X(a), y: T, width: Math.max(1, X(b) - X(a)), height: h - T - B, class: 'pl-tl-gap'}, svg);
            el('title', {}, r).textContent = `${fmtT(a)}–${fmtT(b)} UTC · ${label}`;
        }
        // meridian flips last: on top of the (often many) alerts around them
        const evs = (D.events || []).filter(e => shown(e.src)).sort((a, b) => (a.kind === 'flip') - (b.kind === 'flip'));
        for (const e of evs) {
            const l = el('line', {x1: X(e.t), x2: X(e.t), y1: T, y2: h - B, class: `pl-tl-ev pl-tl-ev-${e.kind}`}, svg);
            el('title', {}, l).textContent = `${fmtT(e.t)} UTC · ${e.label}${e.detail ? ' – ' + e.detail : ''}`;
        }
    }
    function flipLabels(svg) {
        for (const e of D.events || []) {
            if (e.kind !== 'flip' || !shown(e.src)) continue;
            const t = el('text', {x: X(e.t) + 3, y: T + 9, class: 'pl-tl-flip-label'}, svg);
            t.textContent = 'Flip';
            el('title', {}, t).textContent = `${fmtT(e.t)} UTC · ${e.label}`;
        }
    }
    // fixed axis: stretches beyond it as a bar at the upper / lower edge, with the extreme value
    function outside(svg, s, lo, hi, unit) {
        const join = 2 * 60000;
        for (const side of [1, -1]) {
            let run = null;
            const flush = () => {
                // only lasting stretches (a minute or more) - single spikes are normal and stay as they are
                if (!run || run.b - run.a < 60000) { run = null; return; }
                const x0 = X(run.a), w = Math.max(3, X(run.b) - x0);
                const y = side > 0 ? T : H - B - 5;
                const r = el('rect', {x: x0, y, width: w, height: 5, fill: s.color, class: 'pl-tl-out'}, svg);
                el('title', {}, r).textContent = `${s.name} ${fmtT(run.a)}–${fmtT(run.b)} UTC außerhalb der Achse: bis ${(run.ext > 0 ? '+' : '') + fmtV(run.ext, 0)}${unit}`;
                run = null;
            };
            for (const [t, v] of s.points) {
                if (side > 0 ? v > hi : v < lo) {
                    if (run && t - run.b <= join) { run.b = t; run.ext = side > 0 ? Math.max(run.ext, v) : Math.min(run.ext, v); }
                    else { flush(); run = {a: t, b: t, ext: v}; }
                }
            }
            flush();
        }
    }
    function cursor(svg, h) { cursors.push(el('line', {x1: -10, x2: -10, y1: T, y2: h - B, class: 'pl-tl-cursor'}, svg)); }

    function render() {
        host.innerHTML = ''; cursors = [];
        charts = D.charts.map(c => ({...c, series: c.series.filter(s => shown(s.src))})).filter(c => c.series.length);

        // night log (ASIAIR / NINA via Airgus): one row per lane - log, guiding, tracking (red: off) - and alerts
        if (night && D.log && shown('night')) {
            const ROW = 18, rows = D.log.lanes.length + (D.log.alerts.length ? 1 : 0);
            const h = T + rows * ROW + B;
            const fig = document.createElement('figure'); fig.className = 'pl-chart pl-tl-chart';
            fig.innerHTML = '<figcaption><span class="pl-tl-title">Nachtprotokoll <small>(ASIAIR/NINA-Log)</small></span> <span>'
                + '<i class="pl-legend-dot" style="background:#3fb96d"></i>aktiv<i class="pl-legend-dot" style="background:#ff5c5c"></i>aus'
                + '<i class="pl-legend-dot" style="background:#f0c04a"></i>Warnung<i class="pl-legend-dot" style="background:#ff5c5c"></i>Meldung</span></figcaption>';
            const svg = el('svg', {viewBox: `0 0 ${W} ${h}`, class: 'pl-tl-svg'}); fig.appendChild(svg);
            const clamp = t => Math.min(Math.max(t, D.t0), D.t1);
            D.log.lanes.forEach((ln, i) => {
                const y = T + i * ROW;
                el('text', {x: L - 6, y: y + 12, 'text-anchor': 'end', class: 'pl-axis'}, svg).textContent = ln.name;
                el('line', {x1: L, x2: W - R, y1: y + ROW - 1, y2: y + ROW - 1, class: 'pl-grid'}, svg);
                for (const [a, b, state] of ln.segments) {
                    if (b < D.t0 || a > D.t1) continue;
                    const x0 = X(clamp(a)), w = Math.max(1.5, X(clamp(b)) - x0);
                    const r = el('rect', {x: x0, y: y + 3, width: w, height: ROW - 7, rx: 2, class: state === 'off' ? 'pl-tl-seg off' : 'pl-tl-seg'}, svg);
                    el('title', {}, r).textContent = `${ln.name}: ${fmtT(a)}–${fmtT(b)} UTC${state === 'off' ? ' · aus' : ''}`;
                }
            });
            if (D.log.alerts.length) {
                const y = T + D.log.lanes.length * ROW;
                el('text', {x: L - 6, y: y + 12, 'text-anchor': 'end', class: 'pl-axis'}, svg).textContent = 'Meldungen';
                for (const al of D.log.alerts) {
                    if (al.t < D.t0 || al.t > D.t1) continue;
                    const x = X(al.t);
                    const m = el('path', {d: `M${x},${y + 3} L${x + 5},${y + ROW - 4} L${x - 5},${y + ROW - 4} Z`,
                                          class: al.level >= 2 ? 'pl-tl-alert high' : 'pl-tl-alert'}, svg);
                    el('title', {}, m).textContent = `${fmtT(al.t)} UTC · ${al.title}${al.detail ? ' – ' + al.detail : ''}`;
                }
            }
            xTicks(svg, h); cursor(svg, h);
            host.appendChild(fig);
        }

        if (night && D.exposures.length) {
            const fig = document.createElement('figure'); fig.className = 'pl-chart pl-tl-chart';
            fig.innerHTML = '<figcaption><span class="pl-tl-title">Belichtungen</span> <span><i class="pl-legend-dot" style="background:#e0a43a"></i>verwendet'
                + '<i class="pl-legend-dot" style="background:#ff5c5c"></i>auffällig<i class="pl-legend-dot" style="background:#6b7686"></i>aussortiert'
                + '<i class="pl-legend-line pl-tl-ev-flip"></i>Flip<i class="pl-legend-line pl-tl-ev-error"></i>Meldung</span></figcaption>';
            const h = LANE + T + B;
            const svg = el('svg', {viewBox: `0 0 ${W} ${h}`, class: 'pl-tl-svg'}); fig.appendChild(svg);
            bands(svg, h);
            for (const [a, b, id, flag] of D.exposures) {
                const r = el('rect', {x: X(a), y: T + 3, width: Math.max(1.2, X(b) - X(a) - 0.6), height: LANE - 6,
                                      class: 'pl-tl-exp ' + (flag || 'ok'), 'data-id': id}, svg);
                el('title', {}, r).textContent = D.frames[id] ? D.frames[id].name : '';
            }
            flipLabels(svg);
            xTicks(svg, h); cursor(svg, h);
            host.appendChild(fig);
        }

        for (const c of charts) {
            const vals = c.series.flatMap(s => s.points.map(p => p[1])).sort((a, b) => a - b);
            if (!vals.length) continue;
            let lo = vals[0], hi = vals[vals.length - 1];
            const fixed = c.ylim != null;                 // guide error: symmetric axis as in the guiding card
            if (fixed) { lo = -c.ylim; hi = c.ylim; }
            // single outliers (guiding lost for a moment) must not squash the rest
            const med = vals[Math.floor((vals.length - 1) / 2)];
            let lim = vals.length >= 20 ? vals[Math.floor(0.98 * (vals.length - 1))] * 1.5 : (vals.length >= 3 ? med * 4 : Infinity);
            if (med > 0 && vals.length >= 20) lim = Math.min(lim, med * 10);     // a longer broken stretch (lost star)
            const clipped = !fixed && hi > lim && lim > 0;
            if (clipped) hi = lim;
            if (!fixed) {
                const pad = (hi - lo) * 0.1 || Math.abs(hi) * 0.1 || 1; lo -= pad; hi += pad;
                if (vals[0] >= 0 && lo < 0) lo = 0;
            }
            const Y = v => T + (hi - Math.max(lo, Math.min(v, hi))) / (hi - lo) * (H - T - B);
            const fig = document.createElement('figure'); fig.className = 'pl-chart pl-tl-chart';
            const legend = c.series.length > 1 ? c.series.map(s => `<i class="pl-legend-dot" style="background:${s.color}"></i>${esc(s.name)}`).join(' ') : '';
            fig.innerHTML = `<figcaption><span class="pl-tl-title">${esc(c.label)}${c.unit && c.unit.trim() ? ' <small>(' + c.unit.trim() + ')</small>' : ''}`
                + `${clipped ? ' <small title="Achse begrenzt, damit einzelne Ausreißer den Rest nicht zusammendrücken – höhere Werte liegen am oberen Rand">· Spitzen abgeschnitten</small>' : ''}</span> <span>${legend}</span></figcaption>`;
            const svg = el('svg', {viewBox: `0 0 ${W} ${H}`, class: 'pl-tl-svg', role: 'img', 'aria-label': c.label}); fig.appendChild(svg);
            bands(svg, H);
            const ticks = fixed ? [hi, hi / 2, 0, lo / 2, lo] : [0, 1, 2, 3].map(i => lo + (hi - lo) * i / 3);
            for (const v of ticks) {
                const y = Y(v);
                el('line', {x1: L, x2: W - R, y1: y, y2: y, class: fixed && v === 0 ? 'pl-grid pl-grid-zero' : 'pl-grid'}, svg);
                el('text', {x: L - 6, y: y + 3, 'text-anchor': 'end', class: 'pl-axis'}, svg).textContent =
                    fixed ? (v > 0 ? '+' : '') + fmtV(v, Number.isInteger(v) ? 0 : 1) + c.unit : fmtV(v, c.dec);
            }
            xTicks(svg, H);
            for (const s of c.series) {
                if (s.kind === 'line' || s.kind === 'steps') {
                    // a pause breaks the line: longer than 3 x the usual step (at least 5 minutes)
                    const steps = s.points.slice(1).map((p, i) => p[0] - s.points[i][0]).sort((a, b) => a - b);
                    const maxStep = night ? Math.max(5 * 60000, 3 * (steps[Math.floor(steps.length / 2)] || 0)) : 1e15;
                    let d = '', prev = null;
                    for (const [t, v] of s.points) {
                        const x = X(t), y = Y(v);
                        const gap = prev && (t - prev) > maxStep;
                        if (!d || gap) d += `M${x.toFixed(1)},${y.toFixed(1)} `;
                        else if (s.kind === 'steps') d += `H${x.toFixed(1)} V${y.toFixed(1)} `;   // focuser: holds its position
                        else d += `L${x.toFixed(1)},${y.toFixed(1)} `;
                        prev = t;
                    }
                    if (fixed) outside(svg, s, lo, hi, c.unit);
                    el('path', {d, fill: 'none', stroke: s.color, 'stroke-width': fixed ? 1 : 1.4, 'stroke-linejoin': 'round',
                                'stroke-opacity': fixed ? (s.name === 'Dec' ? .6 : .85) : 1}, svg);   // as in the guiding card
                }
                if (s.kind !== 'line') {
                    for (const [t, v, id, flag] of s.points) {
                        const p = el('circle', {cx: X(t), cy: Y(v), r: night ? (flag === 'outlier' ? 3.6 : 2.4) : 4,
                                                fill: flag === 'rejected' ? '#6b7686' : s.color, 'data-id': id ?? ''}, svg);
                        if (flag === 'outlier') { p.setAttribute('stroke', '#ff5c5c'); p.setAttribute('stroke-width', 1.6); }
                    }
                }
            }
            cursor(svg, H);
            host.appendChild(fig);
        }
        buildReadout();
        markSelected();
        host.querySelectorAll('.pl-tl-svg').forEach(svg => {
            svg.addEventListener('mousemove', move);
            svg.addEventListener('click', e => {
                const id = e.target.dataset && e.target.dataset.id;
                if (id) return showFrame(id);
                const f = nearestFrame(tAt(svgX(svg, e)));
                if (f) showFrame(f[0]);
            });
        });
    }

    // ---- value table: one cell per chart and series, always the same cells - only the numbers change
    function buildReadout() {
        cells = [];
        let html = `<div class="pl-tl-ro-head"><b class="pl-tl-ro-time">–</b><span class="pl-tl-ro-name">${night
            ? 'Über ein Diagramm fahren: Werte aller Quellen zu diesem Zeitpunkt · Klick: Werte eines Lights'
            : 'Über ein Diagramm fahren: Werte der Sessions · Klick: Nachtverlauf der Session öffnen'}</span></div><div class="pl-tl-ro-grid">`;
        charts.forEach((c, ci) => {
            html += `<div class="pl-tl-ro-cell"><span class="pl-tl-ro-label">${esc(c.label)}</span>`;
            c.series.forEach((s, si) => {
                html += `<span class="pl-tl-ro-val" style="color:${s.color}">${c.series.length > 1 ? `<small>${esc(s.name)}</small> ` : ''}<b data-c="${ci}" data-s="${si}">–</b></span>`;
            });
            html += '</div>';
        });
        readout.innerHTML = html + '</div>';
        readout.querySelectorAll('b[data-c]').forEach(b => cells.push(b));
    }

    const near = night ? 4 * 60000 : 20 * 86400000;
    function svgX(svg, e) { const pt = svg.createSVGPoint(); pt.x = e.clientX; pt.y = e.clientY; return pt.matrixTransform(svg.getScreenCTM().inverse()).x; }
    function nearestFrame(t) {
        let best = null;
        for (const [id, f] of Object.entries(D.frames)) if (f.t != null && (!best || Math.abs(f.t - t) < Math.abs(best[1].t - t))) best = [id, f];
        return best && Math.abs(best[1].t - t) < (night ? 20 * 60000 : 60 * 86400000) ? best : null;
    }
    function move(e) {
        const x = svgX(e.currentTarget, e);
        if (x < L || x > W - R) return;
        const t = tAt(x);
        for (const c of cursors) { c.setAttribute('x1', x); c.setAttribute('x2', x); }
        const f = nearestFrame(t);
        readout.querySelector('.pl-tl-ro-time').textContent = fmtT(t) + (night ? ' UTC' : '');
        readout.querySelector('.pl-tl-ro-name').textContent = f ? f[1].name : '';
        for (const b of cells) {
            const c = charts[+b.dataset.c], s = c.series[+b.dataset.s];
            let best = null;
            for (const p of s.points) if (Math.abs(p[0] - t) < near && (!best || Math.abs(p[0] - t) < Math.abs(best[0] - t))) best = p;
            b.textContent = best ? fmtV(best[1], c.dec) + c.unit : '–';
        }
    }
    const v = (o, k, d, u = '') => o && o[k] != null ? fmtV(o[k], d) + u : '–';
    function showFrame(id) {
        const f = D.frames[id]; if (!f) return;
        if (!night) { location.href = f.link; return; }
        selected = id; markSelected();
        document.querySelectorAll('[data-tl-frame]').forEach(r => r.classList.toggle('is-selected', r.dataset.tlFrame === String(id)));
        const u = f.unit;
        const row = (name, key, o, extra) => shown(key) && o ? `<tr><td>${name}</td>${extra}</tr>` : '';
        detail.innerHTML = `<div class="pl-card-head"><span class="pl-phd-title">${esc(f.name)}</span>
            <span class="pl-phd-kpi">${fmtT(f.t)} UTC · ${f.exp ? fmtV(f.exp, 0) + ' s' : ''}${f.filter ? ' · ' + esc(f.filter) : ''}
            ${f.flag === 'rejected' ? ' · aussortiert' : ''}${f.why.length ? ' · <span class="text-warning">' + f.why.map(esc).join(', ') + '</span>' : ''}</span>
            <button type="button" class="btn-close btn-sm ms-auto pl-tl-unselect" aria-label="Schließen"></button></div>
            <table class="pl-spec-table"><thead><tr><th></th><th class="text-end">FWHM</th><th class="text-end">HFR</th><th class="text-end">Exzentr.</th><th class="text-end">Sterne</th><th class="text-end">weiteres</th></tr></thead><tbody>
            ${row('PhotonLedger', 'own', f.own, `<td class="text-end">${v(f.own, 'fwhm', 2, u)}</td><td class="text-end">${v(f.own, 'hfr', 2, u)}</td><td class="text-end">${v(f.own, 'ecc', 2)}</td><td class="text-end">${v(f.own, 'stars', 0)}</td><td class="text-end">Hintergrund ${v(f.own, 'background', 0)} ADU</td>`)}
            ${row('WBPP', 'wbpp', f.wbpp, `<td class="text-end">${v(f.wbpp, 'fwhm', 2, u)}</td><td class="text-end">–</td><td class="text-end">${v(f.wbpp, 'ecc', 2)}</td><td class="text-end">${v(f.wbpp, 'stars', 0)}</td><td class="text-end">PSF-Gewicht ${v(f.wbpp, 'psfw', 3)} · SNR ${v(f.wbpp, 'snr', 2)}</td>`)}
            ${row('SAD', 'sad', f.sad, `<td class="text-end">${v(f.sad, 'fwhm_center', 2, u)}</td><td class="text-end">–</td><td class="text-end">ε ${v(f.sad, 'ellipticity', 2)}</td><td class="text-end">–</td><td class="text-end">Rand ${v(f.sad, 'fwhm_edge', 2, u)} · Verkippung ${v(f.sad, 'tilt', 2)}</td>`)}
            </tbody></table>
            <p class="pl-note mb-0">${f.guide && shown('phd') ? `Guiding während der Belichtung ${v(f.guide, 'total', 2, '″')} (RA ${v(f.guide, 'ra', 2, '″')}, Dec ${v(f.guide, 'dec', 2, '″')}) · ` : ''}Höhe ${v(f, 'alt', 0, '°')} · Sensor ${v(f, 'temp', 1, ' °C')} · Fokus ${v(f, 'focus', 0)}</p>`;
        detail.hidden = false;
        detail.querySelector('.pl-tl-unselect').onclick = () => {
            detail.hidden = true; selected = null; markSelected();
            document.querySelectorAll('[data-tl-frame].is-selected').forEach(r => r.classList.remove('is-selected'));
        };
    }
    // rows elsewhere on the page (conspicuous lights) select a light as well
    document.addEventListener('click', e => {
        const row = e.target.closest('[data-tl-frame]');
        if (!row || !D.frames[row.dataset.tlFrame]) return;
        showFrame(row.dataset.tlFrame);
        document.querySelectorAll('[data-tl-frame].is-selected').forEach(r => r.classList.remove('is-selected'));
        row.classList.add('is-selected');
        detail.scrollIntoView({behavior: 'smooth', block: 'center'});
    });
    render();
})();
