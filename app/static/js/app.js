/* 应用外壳：导航、路由、案件上下文 */
import { api } from './api.js';
import { h, toast, modal, shortMoney, int } from './ui.js';
import { icon } from './icons.js';
import casesView from './views/cases.js';
import workbenchView from './views/workbench.js';
import subjectsView from './views/subjects.js';
import importView from './views/import.js';
import flowsView from './views/flows.js';
import graphView from './views/graph.js';
import analysisView from './views/analysis.js';
import reportsView from './views/reports.js';
import settingsView from './views/settings.js';

const VIEWS = {
  cases: casesView,
  workbench: workbenchView,
  subjects: subjectsView,
  import: importView,
  flows: flowsView,
  graph: graphView,
  analysis: analysisView,
  reports: reportsView,
  settings: settingsView,
};

const NAV = [
  {
    group: '案件',
    items: [
      { key: 'workbench', label: '案件工作台', icon: 'workbench' },
      { key: 'cases', label: '案件管理', icon: 'cases' },
      { key: 'subjects', label: '涉案主体', icon: 'subjects' },
    ],
  },
  {
    group: '数据',
    items: [
      { key: 'import', label: '导入数据', icon: 'import' },
      { key: 'flows', label: '流水查询', icon: 'flows' },
    ],
  },
  {
    group: '资金分析',
    items: [
      { key: 'graph', label: '资金流图', icon: 'graph' },
      { key: 'analysis', label: '可疑特征', icon: 'analysis' },
    ],
  },
  { group: '输出', items: [{ key: 'reports', label: '分析报告', icon: 'reports' }] },
  { group: '系统', items: [{ key: 'settings', label: '系统设置', icon: 'settings' }] },
];

const state = {
  caseId: null,
  caseItem: null,
  cases: [],
  meta: { case_types: ['刑侦', '经侦', '反诈', '纪检', '禁毒', '其他'] },
  view: null,
};

const appEl = document.getElementById('app');

function currentRoute() {
  const hash = (location.hash || '').replace(/^#\/?/, '');
  const key = hash.split('?')[0];
  return VIEWS[key] ? key : 'cases';
}

function currentQuery() {
  const hash = (location.hash || '').replace(/^#\/?/, '');
  const [, queryPart = ''] = hash.split('?');
  const query = {};
  new URLSearchParams(queryPart).forEach((value, key) => { query[key] = value; });
  return query;
}

function navigate(key, query = '') {
  const hash = `#/${key}${query ? '?' + query : ''}`;
  if (location.hash === hash) {
    renderRoute();
  } else {
    location.hash = hash;
  }
}

function setCase(caseId) {
  state.caseId = Number(caseId) || null;
  state.caseItem = state.cases.find((c) => Number(c.id) === state.caseId) || null;
  try { localStorage.setItem('fund.caseId', String(state.caseId || '')); } catch (err) { /* ignore */ }
  updateTopbar();
}

function updateTopbar() {
  const chip = document.getElementById('case-chip');
  if (!chip) return;
  const item = state.caseItem;
  chip.innerHTML = '';
  if (!item) {
    chip.appendChild(h('span', { class: 'dot', style: { background: '#f59e0b' } }));
    chip.appendChild(h('span', { class: 'name' }, '未选择案件'));
    chip.appendChild(h('span', { class: 'meta' }, '点击选择'));
    return;
  }
  chip.appendChild(h('span', { class: 'dot' }));
  chip.appendChild(h('span', { class: 'name' }, item.name));
  chip.appendChild(h('span', { class: 'meta' },
    `${item.case_no} · ${int(item.flow_count)} 笔`));
}

function openCaseSwitcher() {
  const list = h('div', { style: { display: 'flex', flexDirection: 'column', gap: '6px' } });
  if (!state.cases.length) {
    list.appendChild(h('div', { class: 'page-sub' }, '还没有案件，先新建一个案件。'));
  }
  state.cases.forEach((item) => {
    const active = Number(item.id) === state.caseId;
    const row = h('div', {
      class: 'case-option',
      style: {
        display: 'flex', alignItems: 'center', gap: '10px', padding: '9px 12px',
        border: `1px solid ${active ? '#bfd3f6' : '#e3e8f0'}`,
        background: active ? '#f2f7ff' : '#fff', borderRadius: '8px', cursor: 'pointer',
      },
      onclick: () => {
        setCase(item.id);
        dialog.close();
        renderRoute();
      },
    },
      h('div', { style: { flex: '1', minWidth: '0' } },
        h('div', { style: { fontWeight: '600' } }, item.name),
        h('div', { class: 'page-sub' },
          `${item.case_no} · ${item.case_type} · ${int(item.flow_count)} 笔 · ${shortMoney(item.total_amount)} 元`)),
      active ? h('span', { class: 'pill blue' }, '当前') : null);
    list.appendChild(row);
  });

  const dialog = modal({
    title: '选择案件',
    body: list,
    footer: [
      h('button', {
        class: 'btn', onclick: () => { dialog.close(); navigate('import'); },
      }, '新建并导入'),
      h('button', { class: 'btn primary', onclick: () => { dialog.close(); navigate('cases'); } }, '案件管理'),
    ],
  });
}

async function refreshCases() {
  const data = await api.cases();
  state.cases = data.items || [];
  if (state.caseId) {
    state.caseItem = state.cases.find((c) => Number(c.id) === state.caseId) || null;
    if (!state.caseItem) state.caseId = null;
  }
  if (!state.caseId && state.cases.length) {
    setCase(state.cases[0].id);
  }
  updateTopbar();
}

function buildShell() {
  appEl.className = 'app';
  appEl.innerHTML = '';

  const nav = h('nav', { class: 'nav' });
  const navItems = new Map();
  NAV.forEach((group) => {
    nav.appendChild(h('div', { class: 'nav-group' }, group.group));
    group.items.forEach((item) => {
      const el = h('div', { class: 'nav-item', onclick: () => navigate(item.key) },
        h('span', { class: 'ico' }, icon(item.icon)), h('span', {}, item.label));
      navItems.set(item.key, el);
      nav.appendChild(el);
    });
  });

  const sidebar = h('aside', { class: 'sidebar' },
    h('div', { class: 'brand' },
      h('div', { class: 'brand-mark' }, '资'),
      h('div', { class: 'brand-text' },
        h('b', {}, '深度资金分析'),
        h('span', {}, 'FUND ANALYSIS'))),
    nav,
    h('div', { class: 'sidebar-foot' }, '本地部署 · 数据不出机'));

  const chip = h('div', { class: 'case-chip', id: 'case-chip', onclick: openCaseSwitcher },
    h('span', { class: 'name' }, '未选择案件'));

  const topbar = h('header', { class: 'topbar' },
    chip,
    h('button', { class: 'btn sm', onclick: () => navigate('cases', 'new=1') }, '＋ 新建案件'),
    h('button', { class: 'btn sm', onclick: () => navigate('import') }, '导入数据'),
    h('button', { class: 'btn sm primary', onclick: () => navigate('analysis') }, '一键分析'),
    h('button', { class: 'btn sm', onclick: () => navigate('reports') }, '导出报告'),
    h('div', { class: 'spacer' }),
    h('button', {
      class: 'btn sm ghost',
      title: '刷新当前页',
      onclick: () => renderRoute(),
    }, '⟳ 刷新'));

  const content = h('main', { class: 'content', id: 'view-root' });
  appEl.appendChild(sidebar);
  appEl.appendChild(h('div', { class: 'main' }, topbar, content));

  state.navItems = navItems;
  updateTopbar();
}

function renderRoute() {
  const key = currentRoute();
  const view = VIEWS[key];
  const root = document.getElementById('view-root');
  if (!root) return;
  [...(state.navItems?.values() || [])].forEach((el) => el.classList.remove('active'));
  state.navItems?.get(key)?.classList.add('active');
  root.innerHTML = '';
  const ctx = {
    get caseId() { return state.caseId; },
    get caseItem() { return state.caseItem; },
    get cases() { return state.cases; },
    get meta() { return state.meta; },
    query: currentQuery(),
    setCase,
    navigate,
    refreshCases,
    renderRoute,
  };
  try {
    view.render(root, ctx);
  } catch (err) {
    console.error(err);
    root.appendChild(h('div', { class: 'card' },
      h('div', { class: 'card-body' },
        h('div', { class: 'warn-box' }, '页面渲染失败：' + err.message))));
  }
  root.scrollTop = 0;
}

async function bootstrap() {
  window.addEventListener('hashchange', renderRoute);
  try {
    const meta = await api.meta();
    state.meta = { ...state.meta, ...meta };
    await refreshCases();
    const saved = Number(localStorage.getItem('fund.caseId') || 0);
    if (saved && state.cases.some((c) => Number(c.id) === saved)) setCase(saved);
    else if (!state.caseId && state.cases.length) setCase(state.cases[0].id);
  } catch (err) {
    appEl.className = '';
    appEl.innerHTML = '';
    appEl.appendChild(h('div', { class: 'empty-state', style: { height: '100vh' } },
      h('div', { class: 'icon' }, '⚠'),
      h('div', { class: 'title' }, '无法连接后端服务'),
      h('div', { class: 'desc' }, err.message + '。请确认已通过 start.bat 启动服务。')));
    return;
  }
  buildShell();
  if (!location.hash) location.hash = '#/cases';
  renderRoute();
}

export { state };
bootstrap();
