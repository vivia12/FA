/* 资金流图渲染：分层布局 + SVG 曲线 + 原生拖拽缩放 */
import { h, shortMoney, money } from './ui.js';

const NS = 'http://www.w3.org/2000/svg';
// 两种节点样式：卡片（信息密集）/ 圆形（紧凑气泡）
const STYLES = {
  card: { nodeW: 172, nodeH: 58, colW: 262, vGap: 16, padX: 60, padY: 48, totalsGap: 12 },
  circle: { nodeW: 84, nodeH: 84, colW: 206, vGap: 44, padX: 66, padY: 54, totalsGap: 4 },
};

function svgEl(tag, attrs = {}) {
  const el = document.createElementNS(NS, tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === null || value === undefined) continue;
    el.setAttribute(key, value);
  }
  return el;
}

function clamp(value, min, max) {
  return Math.min(max, Math.max(min, value));
}

let canvasSeq = 0;

export function createGraphCanvas(container) {
  container.innerHTML = '';
  container.classList.add('graph-canvas');

  const stage = h('div', { class: 'graph-stage' });
  const svg = svgEl('svg', { width: 10, height: 10 });
  const defs = svgEl('defs');
  const uid = ++canvasSeq;
  const markerIds = { out: `arrow-out-${uid}`, in: `arrow-in-${uid}` };
  // 箭头：固定像素大小（markerUnits=userSpaceOnUse），不随线宽变大而变成大三角
  [['#f59e0b', markerIds.out], ['#22c55e', markerIds.in]].forEach(([color, id]) => {
    const marker = svgEl('marker', {
      id, viewBox: '0 0 10 10', markerWidth: 9, markerHeight: 9,
      refX: 10, refY: 5, orient: 'auto', markerUnits: 'userSpaceOnUse',
    });
    marker.appendChild(svgEl('path', { d: 'M0,0 L10,5 L0,10 L2.8,5 z', fill: color }));
    defs.appendChild(marker);
  });
  svg.appendChild(defs);
  stage.appendChild(svg);
  container.appendChild(stage);

  let centerPoint = null;

  const zoomBar = h('div', { class: 'graph-zoom' },
    h('button', { title: '放大', onclick: () => zoomBy(1.2) }, '+'),
    h('button', { title: '缩小', onclick: () => zoomBy(1 / 1.2) }, '−'),
    h('button', { title: '适应画布', onclick: () => fit() }, '⤢'),
    h('button', { title: '回到中心', onclick: () => focusCenter() }, '◎'));
  container.appendChild(zoomBar);

  const legend = h('div', { class: 'graph-legend' },
    h('span', {}, '🟢 资金流入（流向中心）'),
    h('span', {}, '🟠 资金流出（远离中心）'),
    h('span', {}, '线宽 = 金额大小'));
  container.appendChild(legend);
  const hint = h('div', { class: 'graph-hint' }, '拖拽平移 · 滚轮缩放 · 单击查看 · 双击设为中心 · 点击连线看往来明细');
  container.appendChild(hint);

  let view = { scale: 1, x: 0, y: 0 };
  let content = { width: 0, height: 0 };
  let handlers = {};

  function apply() {
    stage.style.transform = `translate(${view.x.toFixed(2)}px, ${view.y.toFixed(2)}px) scale(${view.scale.toFixed(4)})`;
  }

  function zoomBy(factor, origin) {
    const rect = container.getBoundingClientRect();
    const ox = origin ? origin.x : rect.width / 2;
    const oy = origin ? origin.y : rect.height / 2;
    const next = clamp(view.scale * factor, 0.25, 2.6);
    view.x = ox - ((ox - view.x) * next) / view.scale;
    view.y = oy - ((oy - view.y) * next) / view.scale;
    view.scale = next;
    apply();
  }

  function fit() {
    if (!content.width) return;
    const rect = container.getBoundingClientRect();
    const scale = clamp(Math.min((rect.width - 40) / content.width, (rect.height - 40) / content.height), 0.25, 1.2);
    view.scale = scale;
    view.x = (rect.width - content.width * scale) / 2;
    view.y = (rect.height - content.height * scale) / 2;
    apply();
  }

  function focusCenter() {
    if (!centerPoint) return;
    const rect = container.getBoundingClientRect();
    view.x = rect.width / 2 - centerPoint.x * view.scale;
    view.y = rect.height / 2 - centerPoint.y * view.scale;
    apply();
  }

  // 拖拽平移
  let drag = null;
  container.addEventListener('pointerdown', (event) => {
    if (event.target.closest('.gnode') || event.target.closest('.graph-zoom')) return;
    drag = { x: event.clientX, y: event.clientY, ox: view.x, oy: view.y };
    container.setPointerCapture(event.pointerId);
    container.style.cursor = 'grabbing';
  });
  container.addEventListener('pointermove', (event) => {
    if (!drag) return;
    view.x = drag.ox + (event.clientX - drag.x);
    view.y = drag.oy + (event.clientY - drag.y);
    apply();
  });
  const endDrag = () => { drag = null; container.style.cursor = ''; };
  container.addEventListener('pointerup', endDrag);
  container.addEventListener('pointercancel', endDrag);
  container.addEventListener('wheel', (event) => {
    event.preventDefault();
    const rect = container.getBoundingClientRect();
    zoomBy(event.deltaY < 0 ? 1.1 : 1 / 1.1, { x: event.clientX - rect.left, y: event.clientY - rect.top });
  }, { passive: false });

  function layout(nodes, edges, style = 'card') {
    const S = STYLES[style] || STYLES.card;
    const levels = [...new Set(nodes.map((n) => Number(n.level) || 0))].sort((a, b) => a - b);
    const columns = new Map(levels.map((level) => [level, []]));
    nodes.forEach((node) => {
      const level = Number(node.level) || 0;
      (columns.get(level) || columns.set(level, []).get(level)).push(node);
    });
    columns.forEach((items) => items.sort((a, b) => (
      (Number(b.in_amount || 0) + Number(b.out_amount || 0) + Number(b.arrive_amount || 0)) -
      (Number(a.in_amount || 0) + Number(a.out_amount || 0) + Number(a.arrive_amount || 0))
    )));

    const maxCount = Math.max(...[...columns.values()].map((items) => items.length), 1);
    const height = maxCount * (S.nodeH + S.vGap) + S.padY * 2;
    const width = (levels.length - 1) * S.colW + S.nodeW + S.padX * 2;
    const centerY = height / 2;
    const pos = new Map();
    levels.forEach((level, index) => {
      const items = columns.get(level) || [];
      const total = items.length * S.nodeH + (items.length - 1) * S.vGap;
      let y = centerY - total / 2;
      items.forEach((node) => {
        pos.set(node.id, { x: S.padX + index * S.colW, y });
        y += S.nodeH + S.vGap;
      });
    });
    return { pos, width, height, levels };
  }

  function setData(data, opts = {}) {
    handlers = opts;
    const style = opts.nodeStyle === 'circle' ? 'circle' : 'card';
    const S = STYLES[style];
    svg.innerHTML = '';
    svg.appendChild(defs);
    [...stage.querySelectorAll('.gnode')].forEach((node) => node.remove());

    const nodes = data.nodes || [];
    const edges = data.edges || [];
    if (!nodes.length) {
      stage.style.width = '0px';
      stage.style.height = '0px';
      return;
    }
    const { pos, width, height } = layout(nodes, edges, style);
    centerPoint = null;
    if (opts.centerId && pos.get(opts.centerId)) {
      const cp = pos.get(opts.centerId);
      centerPoint = { x: cp.x + S.nodeW / 2, y: cp.y + S.nodeH / 2 };
    }
    content = { width, height };
    stage.style.width = width + 'px';
    stage.style.height = height + 'px';
    svg.setAttribute('width', width);
    svg.setAttribute('height', height);
    svg.setAttribute('viewBox', `0 0 ${width} ${height}`);

    const maxEdge = Math.max(...edges.map((e) => Number(e.amount) || 0), 1);
    const levelOf = new Map(nodes.map((node) => [node.id, Number(node.level) || 0]));
    const edgeKey = (edge) => `${edge.source}\u0000${edge.target}`;
    // 一对节点之间存在双向边时，标签上下错开，避免叠在一起
    const pairCount = new Map();
    edges.forEach((edge) => {
      const k = edge.source < edge.target
        ? `${edge.source}\u0000${edge.target}` : `${edge.target}\u0000${edge.source}`;
      pairCount.set(k, (pairCount.get(k) || 0) + 1);
    });
    const isPaired = (edge) => {
      const k = edge.source < edge.target
        ? `${edge.source}\u0000${edge.target}` : `${edge.target}\u0000${edge.source}`;
      return (pairCount.get(k) || 0) > 1;
    };
    // 边数多时只为金额最大的 Top 边加标签，避免密密麻麻看不清
    const labeledEdges = new Set(
      (edges.length <= 60
        ? edges
        : [...edges].sort((a, b) => (Number(b.amount) || 0) - (Number(a.amount) || 0)).slice(0, 20))
        .map(edgeKey));

    edges.forEach((edge) => {
      const a = pos.get(edge.source);
      const b = pos.get(edge.target);
      if (!a || !b) return;
      const rightward = b.x >= a.x;
      let x1, y1, x2, y2, pathD;
      if (style === 'circle') {
        // 圆形节点：连线端点落在圆周上
        const r = S.nodeW / 2;
        const c1x = a.x + r, c1y = a.y + r;
        const c2x = b.x + r, c2y = b.y + r;
        const dx = c2x - c1x, dy = c2y - c1y;
        const len = Math.hypot(dx, dy) || 1;
        const ux = dx / len, uy = dy / len;
        x1 = c1x + ux * r; y1 = c1y + uy * r;
        x2 = c2x - ux * r; y2 = c2y - uy * r;
        const mx1 = x1 + dx * 0.42, mx2 = x2 - dx * 0.42;
        pathD = `M ${x1} ${y1} C ${mx1} ${y1}, ${mx2} ${y2}, ${x2} ${y2}`;
      } else if (Math.abs(b.x - a.x) < 1) {
        // 同列（同层级）节点：改为上下连接，避免连线横穿节点
        const down = b.y >= a.y;
        const cardH = 64;
        x1 = a.x + S.nodeW / 2;
        y1 = a.y + (down ? cardH : 0);
        x2 = b.x + S.nodeW / 2;
        y2 = b.y + (down ? 0 : cardH);
        const my1 = y1 + (y2 - y1) * 0.42;
        const my2 = y2 - (y2 - y1) * 0.42;
        pathD = `M ${x1} ${y1} C ${x1} ${my1}, ${x2} ${my2}, ${x2} ${y2}`;
      } else {
        x1 = a.x + (rightward ? S.nodeW : 0);
        y1 = a.y + S.nodeH / 2;
        x2 = b.x + (rightward ? 0 : S.nodeW);
        y2 = b.y + S.nodeH / 2;
        const mx = (x1 + x2) / 2;
        pathD = `M ${x1} ${y1} C ${mx} ${y1}, ${mx} ${y2}, ${x2} ${y2}`;
      }
      // 颜色按相对中心的语义：流向中心（|层级|变小）= 资金流入=绿；远离中心 = 资金流出=橙
      const sLvl = levelOf.get(edge.source) ?? 0;
      const tLvl = levelOf.get(edge.target) ?? 0;
      const towardCenter = Math.abs(tLvl) === Math.abs(sLvl)
        ? !rightward
        : Math.abs(tLvl) < Math.abs(sLvl);
      const baseWidth = 1.1 + 2.6 * Math.sqrt((Number(edge.amount) || 0) / maxEdge);
      const path = svgEl('path', {
        d: pathD,
        fill: 'none',
        stroke: towardCenter ? '#22c55e' : '#f59e0b',
        'stroke-width': baseWidth.toFixed(2),
        'stroke-opacity': '0.55',
        'marker-end': towardCenter ? `url(#${markerIds.in})` : `url(#${markerIds.out})`,
        'pointer-events': 'stroke',
        style: 'cursor:pointer',
      });
      const title = svgEl('title');
      title.textContent = `${edge.source} → ${edge.target}\n`
        + `${towardCenter ? '流向中心（资金流入）' : '远离中心（资金流出）'}\n`
        + `金额 ${money(edge.amount)} 元 · ${edge.count} 笔\n`
        + `时间 ${(edge.first_time || '').slice(0, 16)} ~ ${(edge.last_time || '').slice(0, 16)}`;
      path.appendChild(title);
      path.addEventListener('click', (event) => {
        event.stopPropagation();
        opts.onEdgeClick && opts.onEdgeClick(edge);
      });
      path.addEventListener('mouseenter', () => {
        path.setAttribute('stroke-opacity', '0.95');
        path.setAttribute('stroke-width', (baseWidth + 1.4).toFixed(2));
      });
      path.addEventListener('mouseleave', () => {
        path.setAttribute('stroke-opacity', '0.55');
        path.setAttribute('stroke-width', baseWidth.toFixed(2));
      });
      svg.appendChild(path);

      if (labeledEdges.has(edgeKey(edge))) {
        const length = path.getTotalLength();
        const point = path.getPointAtLength(length / 2);
        const labelY = isPaired(edge)
          ? point.y + (edge.source < edge.target ? -8 : 16)
          : point.y - 4;
        const label = svgEl('text', {
          x: point.x, y: labelY, 'text-anchor': 'middle', class: 'edge-label',
        });
        label.textContent = `¥${shortMoney(edge.amount)}·${edge.count}笔`;
        svg.appendChild(label);
        // 标签白色药丸底，压在连线之上时不糊成一团
        try {
          const box = label.getBBox();
          const bg = svgEl('rect', {
            x: box.x - 4, y: box.y - 1, width: box.width + 8, height: box.height + 2,
            rx: 4, ry: 4, fill: 'rgba(255,255,255,0.86)', stroke: '#e2e8f0',
            'stroke-width': 0.6, class: 'edge-label-bg',
          });
          svg.insertBefore(bg, label);
        } catch (err) { /* 量不到就保持纯文字 */ }
      }
    });

    nodes.forEach((node) => {
      const p = pos.get(node.id);
      const isCenter = Number(node.level) === 0 && opts.centerId ? node.id === opts.centerId : Number(node.level) === 0;
      const hidden = (node.hidden_out || 0) + (node.hidden_in || 0);
      const hiddenAmount = (node.hidden_out_amount || 0) + (node.hidden_in_amount || 0);
      const accountText = node.kind === 'subject'
        ? `${(node.accounts || []).length} 个账户`
        : (node.account || '');
      const tip = [
        node.name || '',
        node.kind === 'subject'
          ? `涉案主体 · ${node.role_label || '其他'}`
          : (node.account || node.id),
        node.kind === 'account' && node.role_label ? `角色：${node.role_label}` : '',
        node.kind === 'subject' && node.accounts && node.accounts.length
          ? '账户：' + node.accounts.map((a) => a.account).join('、') : '',
        `图内进 ${money(node.in_amount)} 元 / 出 ${money(node.out_amount)} 元`,
        hidden ? `另有 ${hidden} 个对手未显示（约 ${money(hiddenAmount)} 元）` : '',
      ].filter(Boolean).join('\n');
      const roleClass = node.role ? ` role-${node.role}` : '';
      const baseClass = `gnode${style === 'circle' ? ' circle' : ''}${isCenter ? ' center' : ''}`
        + `${node.kind === 'subject' ? ' subject' : ''}${roleClass}`;
      const totals = h('div', { class: 'totals' },
        h('span', { class: 'in' }, '进 ' + shortMoney(node.in_amount ?? node.arrive_amount ?? 0)),
        h('span', { class: 'out' }, '出 ' + shortMoney(node.out_amount ?? 0)));
      let children;
      if (style === 'circle') {
        const roleText = node.role_label || (node.kind === 'subject' ? '主体' : '');
        children = [
          h('div', { class: 'c-name' }, node.name || node.account || node.id),
          roleText ? h('div', { class: 'c-role' }, roleText) : null,
          totals,
        ];
      } else {
        children = [
          h('div', { class: 'title' }, node.name || node.account || node.id,
            node.role_label ? h('span', { class: 'role-tag' }, node.role_label) : null),
          h('div', { class: 'sub' }, accountText),
          totals,
        ];
      }
      const el = h('div', {
        class: baseClass,
        style: style === 'circle'
          ? { left: p.x + 'px', top: p.y + 'px', width: S.nodeW + 'px', height: S.nodeH + 'px' }
          : { left: p.x + 'px', top: p.y + 'px', width: S.nodeW + 'px' },
        dataset: { id: node.id },
        title: tip,
      }, children);
      el.addEventListener('click', (event) => { event.stopPropagation(); opts.onNodeClick && opts.onNodeClick(node); });
      el.addEventListener('dblclick', (event) => { event.stopPropagation(); opts.onNodeDblClick && opts.onNodeDblClick(node); });
      stage.appendChild(el);
    });

    fit();
  }

  return { setData, fit, zoomBy, container, stage };
}
