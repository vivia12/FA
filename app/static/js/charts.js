/* 轻量图表：全部手写 SVG，无第三方依赖 */
import { h, shortMoney, money, int } from './ui.js';

const NS = 'http://www.w3.org/2000/svg';

function s(tag, attrs = {}) {
  const el = document.createElementNS(NS, tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === null || value === undefined) continue;
    el.setAttribute(key, value);
  }
  return el;
}

export function trendChart(series, { height = 190, valueKey = 'amount', labelKey = 'day' } = {}) {
  const data = (series || []).filter((d) => d);
  if (!data.length) return h('div', { class: 'empty-state' }, '暂无趋势数据');
  const width = 900;
  const pad = { top: 14, right: 12, bottom: 22, left: 46 };
  const innerW = width - pad.left - pad.right;
  const innerH = height - pad.top - pad.bottom;
  const values = data.map((d) => Number(d[valueKey]) || 0);
  const maxValue = Math.max(...values, 1);
  const stepX = data.length > 1 ? innerW / (data.length - 1) : innerW;
  const px = (i) => pad.left + (data.length > 1 ? i * stepX : innerW / 2);
  const py = (v) => pad.top + innerH - (v / maxValue) * innerH;

  const root = s('svg', { viewBox: `0 0 ${width} ${height}`, width: '100%', height, preserveAspectRatio: 'none' });
  const defs = s('defs');
  const gradient = s('linearGradient', { id: 'trendFill', x1: '0', y1: '0', x2: '0', y2: '1' });
  gradient.appendChild(s('stop', { offset: '0%', 'stop-color': '#3b82f6', 'stop-opacity': '.28' }));
  gradient.appendChild(s('stop', { offset: '100%', 'stop-color': '#3b82f6', 'stop-opacity': '0' }));
  defs.appendChild(gradient);
  root.appendChild(defs);

  for (let i = 0; i <= 4; i += 1) {
    const y = pad.top + (innerH / 4) * i;
    root.appendChild(s('line', { x1: pad.left, y1: y, x2: width - pad.right, y2: y, stroke: '#eef2f8', 'stroke-width': 1 }));
    root.appendChild(s('text', {
      x: pad.left - 7, y: y + 3.5, 'text-anchor': 'end', 'font-size': '9.5', fill: '#93a1b5',
    })).textContent = shortMoney(maxValue - (maxValue / 4) * i);
  }

  let line = '';
  let area = `M ${pad.left} ${pad.top + innerH} `;
  data.forEach((d, i) => {
    const x = px(i);
    const y = py(Number(d[valueKey]) || 0);
    line += (i === 0 ? 'M' : 'L') + ` ${x.toFixed(1)} ${y.toFixed(1)} `;
    area += `L ${x.toFixed(1)} ${y.toFixed(1)} `;
  });
  area += `L ${pad.left + innerW} ${pad.top + innerH} Z`;
  root.appendChild(s('path', { d: area, fill: 'url(#trendFill)', stroke: 'none' }));
  root.appendChild(s('path', { d: line, fill: 'none', stroke: '#2563eb', 'stroke-width': 1.8 }));

  data.forEach((d, i) => {
    if (data.length > 80 && i % Math.ceil(data.length / 80) !== 0) return;
    const dot = s('circle', {
      cx: px(i), cy: py(Number(d[valueKey]) || 0), r: 2.2, fill: '#2563eb', opacity: '.85',
    });
    const title = s('title');
    title.textContent = `${d[labelKey]}：${money(d[valueKey])} 元，${d.count ?? ''} 笔`;
    dot.appendChild(title);
    root.appendChild(dot);
  });

  root.appendChild(s('text', {
    x: pad.left, y: height - 6, 'font-size': '10', fill: '#93a1b5',
  })).textContent = data[0][labelKey];
  root.appendChild(s('text', {
    x: width - pad.right, y: height - 6, 'font-size': '10', fill: '#93a1b5', 'text-anchor': 'end',
  })).textContent = data[data.length - 1][labelKey];

  return h('div', { style: { width: '100%' } }, root);
}

export function flowTrendChart(series, { height = 200, mode = 'amount' } = {}) {
  const data = (series || []).filter((d) => d);
  if (!data.length) return h('div', { class: 'empty-state' }, '暂无趋势数据');

  const lines = mode === 'amount'
    ? [
        ['in_amount', '#16a34a', '流入'],
        ['out_amount', '#d97706', '流出'],
      ]
    : [
        ['in_count', '#16a34a', '流入笔数'],
        ['out_count', '#d97706', '流出笔数'],
      ];

  const width = 900;
  const pad = { top: 14, right: 12, bottom: 22, left: 54 };
  const innerW = width - pad.left - pad.right;
  const innerH = height - pad.top - pad.bottom;

  let maxValue = 1;
  lines.forEach(([key]) => {
    data.forEach((d) => {
      const v = Number(d[key]) || 0;
      if (v > maxValue) maxValue = v;
    });
  });

  const stepX = data.length > 1 ? innerW / (data.length - 1) : innerW;
  const px = (i) => pad.left + (data.length > 1 ? i * stepX : innerW / 2);
  const py = (v) => pad.top + innerH - ((Number(v) || 0) / maxValue) * innerH;

  const root = s('svg', { viewBox: `0 0 ${width} ${height}`, width: '100%', height, preserveAspectRatio: 'none' });
  for (let i = 0; i <= 4; i += 1) {
    const y = pad.top + (innerH / 4) * i;
    const val = maxValue * (1 - i / 4);
    root.appendChild(s('line', { x1: pad.left, y1: y, x2: width - pad.right, y2: y, stroke: '#eef2f8', 'stroke-width': 1 }));
    root.appendChild(s('text', {
      x: pad.left - 7, y: y + 3.5, 'text-anchor': 'end', 'font-size': '9.5', fill: '#93a1b5',
    })).textContent = shortMoney(val);
  }

  lines.forEach(([key, color]) => {
    let path = '';
    data.forEach((d, i) => {
      const x = px(i);
      const y = py(d[key]);
      path += (i === 0 ? 'M' : 'L') + ` ${x.toFixed(1)} ${y.toFixed(1)} `;
    });
    root.appendChild(s('path', { d: path, fill: 'none', stroke: color, 'stroke-width': 1.8 }));
  });

  lines.forEach(([key, color, label]) => {
    data.forEach((d, i) => {
      if (data.length > 90 && i % Math.ceil(data.length / 90) !== 0) return;
      const dot = s('circle', { cx: px(i), cy: py(d[key]), r: 1.8, fill: color, opacity: '.8' });
      const title = s('title');
      title.textContent = `${d.day}：${label} ${mode === 'count' ? int(d[key]) + ' 笔' : money(d[key]) + ' 元'}`;
      dot.appendChild(title);
      root.appendChild(dot);
    });
  });

  root.appendChild(s('text', {
    x: pad.left, y: height - 6, 'font-size': '10', fill: '#93a1b5',
  })).textContent = data[0].day;
  root.appendChild(s('text', {
    x: width - pad.right, y: height - 6, 'font-size': '10', fill: '#93a1b5', 'text-anchor': 'end',
  })).textContent = data[data.length - 1].day;

  return h('div', { style: { width: '100%' } }, root);
}

export function barList(items, { valueKey = 'amount', labelKey = 'label', max = 8, unit = '元', color = '' } = {}) {
  const list = (items || []).slice(0, max);
  if (!list.length) return h('div', { class: 'page-sub' }, '暂无数据');
  const peak = Math.max(...list.map((x) => Number(x[valueKey]) || 0), 1);
  return h('div', { class: 'bar-list' }, list.map((item) => {
    const value = Number(item[valueKey]) || 0;
    return h('div', { class: 'bar-item' },
      h('div', { class: 'name', title: String(item[labelKey] ?? '') }, String(item[labelKey] ?? '-')),
      h('div', { class: 'val' }, `${shortMoney(value)} ${unit}`),
      h('div', { class: 'bar-track' },
        h('div', {
          class: 'bar-fill',
          style: { width: Math.max(3, (value / peak) * 100) + '%', background: color || undefined },
        })));
  }));
}

export function columnChart(series, { valueKey = 'count', labelKey = 'label', height = 150 } = {}) {
  const data = series || [];
  if (!data.length) return h('div', { class: 'page-sub' }, '暂无数据');
  const width = 460;
  const pad = { top: 10, bottom: 26, left: 30, right: 6 };
  const innerH = height - pad.top - pad.bottom;
  const maxValue = Math.max(...data.map((d) => Number(d[valueKey]) || 0), 1);
  const band = (width - pad.left - pad.right) / data.length;
  const root = s('svg', { viewBox: `0 0 ${width} ${height}`, width: '100%', height });
  data.forEach((d, i) => {
    const value = Number(d[valueKey]) || 0;
    const barH = (value / maxValue) * innerH;
    const x = pad.left + i * band + band * 0.15;
    root.appendChild(s('rect', {
      x, y: pad.top + innerH - barH, width: band * 0.7, height: Math.max(1, barH),
      rx: 3, fill: '#3b82f6', opacity: String(0.45 + 0.55 * (value / maxValue)),
    }));
    const title = s('title');
    title.textContent = `${d[labelKey]}：${money(value, 0)}`;
    root.lastChild.appendChild(title);
    if (data.length <= 12) {
      root.appendChild(s('text', {
        x: x + band * 0.35, y: height - 8, 'font-size': '9', fill: '#93a1b5', 'text-anchor': 'middle',
      })).textContent = String(d[labelKey]);
    }
  });
  return h('div', { style: { width: '100%' } }, root);
}
