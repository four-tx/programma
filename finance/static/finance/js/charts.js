/* Построение графиков Chart.js по данным, переданным шаблонами через json_script. */
(function () {
  'use strict';
  var css = getComputedStyle(document.documentElement);
  var color = function (name) { return css.getPropertyValue(name).trim(); };
  var C = { in: color('--in'), out: color('--out'), primary: color('--primary'), warn: color('--warn'),
            muted: color('--muted'), line: color('--line') };
  var PALETTE = [C.primary, C.in, C.warn, C.out, '#6b7fd7', '#8a6bb8', '#4aa3a3', '#9aa5a8'];

  function data(id) {
    var el = document.getElementById(id);
    return el ? JSON.parse(el.textContent) : null;
  }
  function mln(v) { return (v / 1e6).toLocaleString('ru-RU', { maximumFractionDigits: 1 }); }
  function axis(title) {
    return { ticks: { color: C.muted, callback: function (v) { return mln(v); } }, grid: { color: C.line },
             title: { display: true, text: title || 'млн руб.', color: C.muted } };
  }
  function base(extra) {
    var o = { responsive: true, maintainAspectRatio: false, interaction: { mode: 'index', intersect: false },
      plugins: { legend: { labels: { color: C.muted } },
        tooltip: { callbacks: { label: function (c) {
          var v = c.parsed.y !== undefined && c.parsed.y !== null ? c.parsed.y : c.parsed;
          return c.dataset.label + ': ' + mln(v) + ' млн руб.'; } } } },
      scales: { x: { ticks: { color: C.muted }, grid: { display: false } }, y: axis() } };
    return Object.assign(o, extra || {});
  }
  function draw(id, config) {
    var canvas = document.getElementById(id);
    if (canvas && window.Chart) { return new Chart(canvas, config); }
  }

  var flow = data('data-flow');
  if (flow) {
    draw('chart-flow', { data: { labels: flow.labels, datasets: [
      { type: 'bar', label: 'Поступления', data: flow.inflow, backgroundColor: C.in },
      { type: 'bar', label: 'Платежи', data: flow.outflow, backgroundColor: C.out },
      { type: 'line', label: 'Остаток на конец месяца', data: flow.closing, borderColor: C.primary,
        backgroundColor: C.primary, tension: .25, pointRadius: 3 }] }, options: base() });
    var s = flow.structure;
    draw('chart-structure', { type: 'doughnut', data: { labels: s.labels, datasets: [
      { data: s.values, backgroundColor: PALETTE, borderColor: color('--surface') }] },
      options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { position: 'right',
        labels: { color: C.muted, boxWidth: 12 } }, tooltip: { callbacks: { label: function (c) {
          return c.label + ': ' + mln(c.parsed) + ' млн руб.'; } } } } } });
    var a = flow.activity;
    draw('chart-activity', { type: 'bar', data: { labels: a.labels, datasets: [
      { label: 'Чистый поток', data: a.values, backgroundColor: a.values.map(function (v) { return v >= 0 ? C.in : C.out; }) }] },
      options: base({ plugins: { legend: { display: false }, tooltip: { callbacks: { label: function (c) {
        return mln(c.parsed.y) + ' млн руб.'; } } } } }) });
  }

  var odds = data('data-odds');
  if (odds) {
    draw('chart-odds', { data: { labels: odds.labels, datasets: [
      { type: 'bar', label: 'Чистый денежный поток', data: odds.net,
        backgroundColor: odds.net.map(function (v) { return v >= 0 ? C.in : C.out; }) },
      { type: 'line', label: 'Остаток на конец месяца', data: odds.closing, borderColor: C.primary,
        backgroundColor: C.primary, tension: .25 }] }, options: base() });
  }

  var pf = data('data-planfact');
  if (pf) {
    draw('chart-planfact', { type: 'bar', data: { labels: pf.labels, datasets: [
      { label: 'План', data: pf.plan, backgroundColor: C.muted },
      { label: 'Факт', data: pf.fact, backgroundColor: C.primary }] }, options: base() });
  }

  var fc = data('data-forecast');
  if (fc) {
    draw('chart-forecast', { type: 'line', data: { labels: fc.labels, datasets: fc.series.map(function (s, i) {
      return { label: s.name, data: s.values, borderColor: PALETTE[i % PALETTE.length], tension: .2, pointRadius: 4,
               backgroundColor: PALETTE[i % PALETTE.length] }; }) }, options: base() });
  }

  var ind = data('data-indicators');
  if (ind) {
    var plain = function (title) { var o = base(); o.scales.y = { ticks: { color: C.muted }, grid: { color: C.line },
      title: { display: true, text: title, color: C.muted } };
      o.plugins.tooltip = { callbacks: { label: function (c) { return c.dataset.label + ': ' + c.parsed.y; } } }; return o; };
    draw('chart-coverage', { type: 'line', data: { labels: ind.labels, datasets: [
      { label: 'Покрытие', data: ind.coverage, borderColor: C.primary, backgroundColor: C.primary, tension: .2 }] },
      options: plain('поступления / платежи') });
    draw('chart-days', { type: 'bar', data: { labels: ind.labels, datasets: [
      { label: 'Запас, дней', data: ind.days, backgroundColor: ind.days.map(function (v) { return v < 15 ? C.out : C.primary; }) }] },
      options: plain('дней') });
  }

  var abc = data('data-abc');
  if (abc) {
    draw('chart-abc', { data: { labels: abc.labels, datasets: [
      { type: 'bar', label: 'Доля оборота, %', data: abc.shares, backgroundColor: C.primary, yAxisID: 'y' },
      { type: 'line', label: 'Накопленная доля, %', data: abc.cumulative, borderColor: C.warn,
        backgroundColor: C.warn, yAxisID: 'y2', tension: .2 }] },
      options: { responsive: true, maintainAspectRatio: false, interaction: { mode: 'index', intersect: false },
        plugins: { legend: { labels: { color: C.muted } } },
        scales: { x: { ticks: { color: C.muted, maxRotation: 60, autoSkip: false }, grid: { display: false } },
          y: { ticks: { color: C.muted }, grid: { color: C.line }, title: { display: true, text: 'доля, %', color: C.muted } },
          y2: { position: 'right', min: 0, max: 100, grid: { display: false }, ticks: { color: C.muted } } } } });
  }

  var party = data('data-party');
  if (party) {
    draw('chart-party', { type: 'bar', data: { labels: party.labels, datasets: [
      { label: 'Поступления', data: party.inflow, backgroundColor: C.in },
      { label: 'Платежи', data: party.outflow, backgroundColor: C.out }] }, options: base() });
  }
}());
