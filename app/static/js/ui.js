/* 通用 UI 工具：DOM 构建、表格、弹窗、提示 */
export function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key === 'class') el.className = value;
    else if (key === 'style' && typeof value === 'object') Object.assign(el.style, value);
    else if (key === 'html') el.innerHTML = value;
    else if (key === 'dataset') Object.assign(el.dataset, value);
    else if (key === 'value') el.value = value;
    else if (key.startsWith('on') && typeof value === 'function') {
      el.addEventListener(key.slice(2).toLowerCase(), value);
    } else if (value === true) el.setAttribute(key, '');
    else el.setAttribute(key, value);
  }
  append(el, children);
  return el;
}

function append(el, children) {
  for (const child of children) {
    if (child === null || child === undefined || child === false) continue;
    if (Array.isArray(child)) append(el, child);
    else if (child instanceof Node) el.appendChild(child);
    else el.appendChild(document.createTextNode(String(child)));
  }
}

export function esc(text) {
  return String(text ?? '').replace(/[&<>"']/g, (c) => (
    { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]
  ));
}

export function money(value, digits = 2) {
  const n = Number(value);
  if (!Number.isFinite(n)) return '-';
  return n.toLocaleString('zh-CN', { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

export function shortMoney(value) {
  const n = Number(value) || 0;
  const abs = Math.abs(n);
  if (abs >= 1e8) return (n / 1e8).toFixed(2) + '亿';
  if (abs >= 1e4) return (n / 1e4).toFixed(2) + '万';
  return money(n, 0);
}

export function int(value) {
  const n = Number(value);
  return Number.isFinite(n) ? n.toLocaleString('zh-CN') : '-';
}

export function timeText(value, withTime = true) {
  if (!value) return '-';
  return withTime ? String(value).slice(0, 16) : String(value).slice(0, 10);
}

export function pill(text, kind = '') {
  return h('span', { class: `pill ${kind}` }, text);
}

let toastTimer = 0;
export function toast(message, type = '') {
  const root = document.getElementById('toast-root');
  if (!root) return;
  const node = h('div', { class: `toast ${type}` }, message);
  root.appendChild(node);
  clearTimeout(toastTimer);
  setTimeout(() => {
    node.style.opacity = '0';
    node.style.transform = 'translateX(12px)';
    node.style.transition = 'all .2s';
    setTimeout(() => node.remove(), 220);
  }, 2600);
}

export function modal({ title, body, footer, wide = false, onClose }) {
  const root = document.getElementById('modal-root');
  const mask = h('div', { class: 'modal-mask' });
  const box = h('div', { class: `modal ${wide ? 'wide' : ''}` },
    h('div', { class: 'modal-head' }, h('span', {}, title || ''), h('div', { class: 'spacer' }),
      h('button', { class: 'btn ghost sm', onclick: () => close() }, '✕')),
    h('div', { class: 'modal-body' }, body),
    footer ? h('div', { class: 'modal-foot' }, footer) : null,
  );
  mask.appendChild(box);
  mask.addEventListener('click', (event) => { if (event.target === mask) close(); });
  const onKey = (event) => { if (event.key === 'Escape') close(); };
  document.addEventListener('keydown', onKey);
  root.appendChild(mask);

  function close() {
    document.removeEventListener('keydown', onKey);
    mask.remove();
    onClose && onClose();
  }
  return { close, element: box };
}

export function confirmDialog(message, { title = '请确认', danger = false } = {}) {
  return new Promise((resolve) => {
    let settled = false;
    const done = (value) => { if (!settled) { settled = true; resolve(value); } };
    const dialog = modal({
      title,
      body: h('div', { style: { fontSize: '13px', lineHeight: '1.8', color: '#3c4a5f' } }, message),
      footer: [
        h('button', { class: 'btn', onclick: () => { done(false); dialog.close(); } }, '取消'),
        h('button', {
          class: `btn ${danger ? 'danger' : 'primary'}`,
          onclick: () => { done(true); dialog.close(); },
        }, '确定'),
      ],
      onClose: () => done(false),
    });
  });
}

export function dataTable({ columns, rows, empty = '暂无数据', onRowClick, maxHeight, footer, rowClass }) {
  const wrap = h('div', { class: 'table-wrap', style: maxHeight ? { maxHeight, overflow: 'auto' } : {} });
  const table = h('table', { class: 'table' });
  const thead = h('thead', {}, h('tr', {}, columns.map((col) => h('th', {
    class: col.align === 'right' ? 'num' : (col.className || ''),
    style: col.width ? { width: typeof col.width === 'number' ? col.width + 'px' : col.width } : {},
  }, col.title))));
  table.appendChild(thead);

  const tbody = h('tbody');
  if (!rows || !rows.length) {
    tbody.appendChild(h('tr', {}, h('td', { class: 'empty', colspan: columns.length }, empty)));
  } else {
    rows.forEach((row, index) => {
      const extraClass = typeof rowClass === 'function' ? rowClass(row, index) || '' : '';
      const tr = h('tr', { class: [onRowClick ? 'clickable' : '', extraClass].join(' ').trim() });
      columns.forEach((col) => {
        const content = col.render ? col.render(row, index) : (row[col.key] ?? '');
        tr.appendChild(h('td', {
          class: [col.align === 'right' ? 'num' : '', col.className || '', col.mono ? 'mono' : ''].join(' ').trim(),
        }, content instanceof Node ? content : String(content ?? '')));
      });
      if (onRowClick) tr.addEventListener('click', () => onRowClick(row, index));
      tbody.appendChild(tr);
    });
  }
  table.appendChild(tbody);
  if (footer && rows && rows.length) {
    table.appendChild(h('tfoot', {}, h('tr', {}, footer.map((cell, i) => h('td', {
      class: columns[i] && columns[i].align === 'right' ? 'num' : '',
      colspan: i === footer.length - 1 ? 1 : 1,
    }, cell)))));
  }
  wrap.appendChild(table);
  return wrap;
}

export function emptyState(icon, title, desc, action) {
  return h('div', { class: 'empty-state' },
    h('div', { class: 'icon' }, icon),
    h('div', { class: 'title' }, title),
    desc ? h('div', { class: 'desc' }, desc) : null,
    action || null);
}

export function pager({ page, pages, total, size, onPage }) {
  return h('div', { class: 'pager' },
    h('span', {}, `共 ${int(total)} 条`),
    h('div', { class: 'spacer' }),
    h('button', { class: 'btn sm', disabled: page <= 1, onclick: () => onPage(page - 1) }, '上一页'),
    h('span', {}, `第 ${page} / ${Math.max(1, pages)} 页`),
    h('button', { class: 'btn sm', disabled: page >= pages, onclick: () => onPage(page + 1) }, '下一页'),
  );
}

export function debounce(fn, wait = 220) {
  let timer = 0;
  return (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), wait);
  };
}

export function field(label, control, { required = false, hint = '' } = {}) {
  return h('div', { class: 'field' },
    h('label', {}, label, required ? h('span', { class: 'req' }, ' *') : null),
    control,
    hint ? h('div', { class: 'page-sub', style: { fontSize: '11px' } }, hint) : null);
}

export function select(options, value, attrs = {}) {
  const el = h('select', { class: 'select', ...attrs });
  options.forEach((opt) => {
    const item = typeof opt === 'string' ? { value: opt, label: opt } : opt;
    el.appendChild(h('option', { value: item.value, selected: String(item.value) === String(value) }, item.label));
  });
  el.value = value;
  return el;
}

export function download(href) {
  const a = document.createElement('a');
  a.href = href;
  a.download = '';
  document.body.appendChild(a);
  a.click();
  a.remove();
}
