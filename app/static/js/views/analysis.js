/* 可疑特征分析：概览、时间递推/逆推、回流、过桥、高频、打散归集、对敲 */
import { api } from '../api.js';
import { h, toast, money, shortMoney, int, dataTable, pill, field, select, modal } from '../ui.js';
import { pageHead, noCase, pickEntityModal, openAccountDrawer, openDrawer } from './shared.js';
import { trendChart, barList, columnChart } from '../charts.js';
import { createGraphCanvas } from '../graph.js';

const TYPES = [
  { key: 'overview', label: '案件概览', icon: '▦', desc: '总量、趋势与资金集中度' },
  { key: 'trace', label: '时间递推', icon: '↓', desc: '沿时间向下追踪资金去向' },
  { key: 'backtrace', label: '时间逆推', icon: '↑', desc: '从可疑账户向上追溯来源' },
  { key: 'backflow', label: '资金回流', icon: '↻', desc: '检测资金是否回到起点' },
  { key: 'bridge', label: '过桥中转', icon: '⇄', desc: '快进快出、留存极低的账户' },
  { key: 'freq', label: '高频高额', icon: '⚡', desc: '交易笔数 / 金额异常的账户' },
  { key: 'split', label: '打散转出', icon: '⤡', desc: '同一窗口内分散打给多个账户' },
  { key: 'aggregate', label: '归集入账', icon: '⤢', desc: '同一窗口内汇集多个来源' },
  { key: 'cash', label: '现金对敲', icon: '⇋', desc: '等额反向、时间相近的对手交易' },
  { key: 'commission', label: '佣金抽成', icon: '％', desc: '入账后按稳定比例转出抽留' },
  { key: 'foreign', label: '海外消费', icon: '✈', desc: '境外/外币消费异常的账户' },
  { key: 'cardprobe', label: '开户测卡', icon: '🔎', desc: '小额试探后即大额进出的卡' },
  { key: 'ecommerce', label: '电商交叉', icon: '🛒', desc: '店铺/订单与流水交叉核验' },
  { key: 'login', label: '账户登录', icon: '🔑', desc: '登录日志异常（多地/多账号）' },
];

const state = { type: 'overview', seeds: { trace: '', backtrace: '', backflow: '' } };

function card(title, body, actions = []) {
  return h('div', { class: 'card' },
    h('div', { class: 'card-head' }, h('h3', {}, title), h('div', { class: 'spacer' }), ...actions),
    h('div', { class: 'card-body' }, body));
}

function metric(label, value, hint = '', accent = false) {
  return h('div', { class: `metric${accent ? ' accent' : ''}` },
    h('div', { class: 'label' }, label),
    h('div', { class: 'value' }, value),
    hint ? h('div', { class: 'hint' }, hint) : null);
}

function loadingBox(text = '计算中…') {
  return h('div', { class: 'card' }, h('div', { class: 'card-body page-sub' }, text));
}

function seedField(ctx, key, placeholder = '账号或姓名') {
  const input = h('input', { class: 'input', value: state.seeds[key] || '', placeholder, style: { width: '220px' } });
  const pick = h('button', {
    class: 'btn',
    onclick: () => pickEntityModal(ctx, {
      onPick: (account) => { input.value = account; state.seeds[key] = account; },
    }),
  }, '选择');
  return {
    value: () => { state.seeds[key] = input.value.trim(); return input.value.trim(); },
    el: h('div', { style: { display: 'flex', gap: '6px' } }, input, pick),
  };
}

function tableCard(title, columns, rows, { empty = '没有符合条件的结果', note = '' } = {}) {
  return card(title, h('div', {},
    note ? h('div', { class: 'hint-box', style: { marginBottom: '10px' } }, note) : null,
    dataTable({ columns, rows, empty })));
}

/* ---------------------------------------------------------------- 概览 */
async function renderOverview(main, ctx) {
  main.innerHTML = '';
  main.appendChild(loadingBox());
  let data;
  try {
    data = await api.overview(ctx.caseId);
  } catch (err) {
    main.innerHTML = '';
    main.appendChild(h('div', { class: 'warn-box' }, '加载失败：' + err.message));
    return;
  }
  const m = data.metrics;
  main.innerHTML = '';
  main.appendChild(h('div', { class: 'metrics' },
    metric('有效流水', int(m.flow_count), m.excluded_count ? `已排除分析 ${int(m.excluded_count)} 笔` : '全部参与分析', true),
    metric('交易总额(元)', shortMoney(m.total_amount), '双向合计 · 日均 ' + shortMoney(m.daily_avg_amount)),
    metric('流入合计(元)', shortMoney(m.in_amount), `进 ${int(m.in_count)} 笔`),
    metric('流出合计(元)', shortMoney(m.out_amount), `出 ${int(m.out_count)} 笔`),
    metric('净额(元)', shortMoney(m.net_amount), '流入 - 流出'),
    metric('账户数', int(m.account_count), '人员 ' + int(m.person_count) + ' 人'),
    metric('单笔最大(元)', shortMoney(m.max_amount), '最小 ' + shortMoney(m.min_amount)),
    metric('时间跨度', `${m.days} 天`, `${(m.start_time || '').slice(0, 10)} ~ ${(m.end_time || '').slice(0, 10)}`)));

  main.appendChild(h('div', { style: { height: '14px' } }));
  main.appendChild(card('资金流水趋势（按日）', trendChart(data.daily)));

  main.appendChild(h('div', { style: { height: '14px' } }));
  main.appendChild(h('div', { class: 'chart-row' },
    card('单笔金额分布（笔数）', columnChart(data.buckets, { valueKey: 'count', labelKey: 'label', height: 170 })),
    card('业务标注 Top', barList(data.summaries, { valueKey: 'amount', labelKey: 'label', max: 7 }))));

  main.appendChild(h('div', { style: { height: '14px' } }));
  main.appendChild(h('div', { class: 'chart-row' },
    card('资金流出 Top10（付款方）', dataTable({
      columns: [
        { title: '账户', render: (row) => h('div', {}, h('div', {}, row.name || '-'), h('div', { class: 'mono page-sub', style: { fontSize: '11px' } }, row.account)) },
        { title: '流出金额', align: 'right', render: (row) => shortMoney(row.amount) },
        { title: '笔数', align: 'right', render: (row) => int(row.count) },
      ],
      rows: data.top_out,
      onRowClick: (row) => openAccountDrawer(ctx, row.account, row.name),
    })),
    card('资金流入 Top10（收款方）', dataTable({
      columns: [
        { title: '账户', render: (row) => h('div', {}, h('div', {}, row.name || '-'), h('div', { class: 'mono page-sub', style: { fontSize: '11px' } }, row.account)) },
        { title: '流入金额', align: 'right', render: (row) => shortMoney(row.amount) },
        { title: '笔数', align: 'right', render: (row) => int(row.count) },
      ],
      rows: data.top_in,
      onRowClick: (row) => openAccountDrawer(ctx, row.account, row.name),
    }))));

  main.appendChild(h('div', { style: { height: '14px' } }));
  main.appendChild(h('div', { style: { display: 'flex', gap: '10px' } },
    h('button', {
      class: 'btn primary',
      onclick: async (event) => {
        event.target.disabled = true;
        try {
          const res = await api.createReport({ case_id: ctx.caseId, kind: 'case', params: {} });
          toast('综合报告已生成', 'success');
          ctx.navigate('reports');
        } catch (err) {
          toast(err.message, 'error');
        } finally {
          event.target.disabled = false;
        }
      },
    }, '生成案件综合报告'),
    h('button', { class: 'btn', onclick: () => ctx.navigate('graph') }, '打开资金流图')));
}

/* ---------------------------------------------------------------- 时间递推 / 逆推 */
async function renderTrace(main, ctx, mode) {
  const key = mode === 'backward' ? 'backtrace' : 'trace';
  main.innerHTML = '';
  const seed = seedField(ctx, key);
  const depth = select([1, 2, 3, 4, 5].map((d) => ({ value: d, label: d + ' 层' })), 3);
  const windowHours = h('input', { class: 'input', value: mode === 'backward' ? 720 : 72, style: { width: '90px' } });
  const minAmount = h('input', { class: 'input', placeholder: '0', value: '', style: { width: '100px' } });
  const result = h('div', { style: { marginTop: '14px' } });

  const bar = h('div', { class: 'card' },
    h('div', { class: 'card-body' },
      h('div', { class: 'filters' },
        h('div', { class: 'field' }, h('label', {}, '起点对象'), seed.el),
        h('div', { class: 'field' }, h('label', {}, '追踪层级'), depth),
        h('div', { class: 'field' }, h('label', {}, '每跳时间窗口(小时)'), windowHours),
        h('div', { class: 'field' }, h('label', {}, '单笔金额≥'), minAmount),
        h('div', { class: 'actions' },
          h('button', {
            class: 'btn primary',
            onclick: () => run(),
          }, '开始追踪'))),
      h('div', { class: 'page-sub', style: { marginTop: '8px' } },
        mode === 'backward'
          ? '逆向沿时间回溯：找出资金在到达该账户之前，是从哪些账户、在哪一时刻流入的。'
          : '正向沿时间追踪：找出该账户在某个时刻把资金转给谁，以及下一跳又流向何处。')));

  async function run() {
    const value = seed.value();
    if (!value) { toast('请先选择起点对象', 'error'); return; }
    result.innerHTML = '';
    result.appendChild(loadingBox());
    try {
      const data = await api.trace({
        case_id: ctx.caseId, seed: value, mode,
        depth: Number(depth.value), window_hours: Number(windowHours.value) || (mode === 'backward' ? 720 : 72),
        min_amount: minAmount.value.trim() || 0,
      });
      result.innerHTML = '';
      if (!data.layers || data.layers.length <= 1) {
        result.appendChild(h('div', { class: 'card' }, h('div', { class: 'card-body' },
          h('div', { class: 'page-sub' }, '未发现更进一步的资金路径，可尝试放宽时间窗口或降低金额门槛。'))));
        return;
      }
      const nodeTotal = data.layers.reduce((sum, layer) => sum + layer.nodes.length, 0);
      result.appendChild(h('div', { class: 'metrics', style: { marginBottom: '14px' } },
        metric('层级', data.layers.length, '', true),
        metric('涉及账户', nodeTotal),
        metric('路径段', data.edges.length),
        metric(mode === 'backward' ? '最远溯源层' : '最远追踪层', `第 ${data.stats.max_level} 层`)));

      const canvasHolder = h('div', { class: 'graph-canvas', style: { height: '440px', marginBottom: '14px' } });
      result.appendChild(canvasHolder);
      const canvas = createGraphCanvas(canvasHolder);
      const nodes = [];
      data.layers.forEach((layer) => layer.nodes.forEach((node) => nodes.push({ ...node, level: layer.level })));
      try {
        const smap = (await api.subjectMap(ctx.caseId)).map || {};
        nodes.forEach((node) => {
          const m = smap[node.account || node.id];
          if (m) { node.role = m.role; node.role_label = m.role_label; }
        });
      } catch (err) { /* 角色标注失败不影响主流程 */ }
      canvas.setData({
        nodes,
        edges: data.edges,
      }, {
        centerId: data.seed?.id,
        onNodeClick: (node) => openAccountDrawer(ctx, node.account || node.id, node.name),
      });

      result.appendChild(tableCard(
        mode === 'backward' ? '溯源路径明细' : '追踪路径明细',
        [
          { title: '层级', align: 'right', render: (row) => row.level },
          {
            title: '路径',
            render: (row) => h('div', { class: 'mono', style: { fontSize: '12px' } },
              `${row.source} → ${row.target}`),
          },
          { title: '金额(元)', align: 'right', render: (row) => money(row.amount) },
          { title: '笔数', align: 'right', render: (row) => int(row.count) },
          { title: '最早时间', render: (row) => row.first_time || '-' },
        ],
        data.edges,
        { note: '路径按时间递增串联，同一时刻的多次转账已合并。点击图中节点可查看账户画像。' }));
    } catch (err) {
      result.innerHTML = '';
      result.appendChild(h('div', { class: 'warn-box' }, '计算失败：' + err.message));
    }
  }

  main.appendChild(bar);
  main.appendChild(result);
  if (state.seeds[key]) run();
}

/* ---------------------------------------------------------------- 资金回流 */
async function renderBackflow(main, ctx) {
  main.innerHTML = '';
  const seed = seedField(ctx, 'backflow');
  const depth = select([2, 3, 4, 5, 6, 7, 8].map((d) => ({ value: d, label: `${d} 跳以内` })), 6);
  const windowDays = h('input', { class: 'input', value: 60, style: { width: '90px' } });
  const result = h('div', { style: { marginTop: '14px' } });

  const bar = h('div', { class: 'card' },
    h('div', { class: 'card-body' },
      h('div', { class: 'filters' },
        h('div', { class: 'field' }, h('label', {}, '起点对象'), seed.el),
        h('div', { class: 'field' }, h('label', {}, '最大跳数'), depth),
        h('div', { class: 'field' }, h('label', {}, '回环时间窗口(天)'), windowDays),
        h('div', { class: 'actions' },
          h('button', { class: 'btn primary', onclick: () => run() }, '检测回流'),
          h('button', {
            class: 'btn',
            onclick: async (event) => {
              const value = seed.value();
              if (!value) { toast('请先选择起点对象', 'error'); return; }
              event.target.disabled = true;
              try {
                await api.createReport({
                  case_id: ctx.caseId, kind: 'backflow',
                  params: { subject: value, depth: Number(depth.value), window_days: Number(windowDays.value) },
                });
                toast('回流分析报告已生成', 'success');
                ctx.navigate('reports');
              } catch (err) {
                toast(err.message, 'error');
              } finally {
                event.target.disabled = false;
              }
            },
          }, '生成报告'))),
      h('div', { class: 'page-sub', style: { marginTop: '8px' } },
        '回流指资金“出去后又在时间上回到同一账户”，常见于虚假交易、洗钱返点与非法集资。要求路径时间严格递增。')));

  async function run() {
    const value = seed.value();
    if (!value) { toast('请先选择起点对象', 'error'); return; }
    result.innerHTML = '';
    result.appendChild(loadingBox());
    try {
      const data = await api.backflow({
        case_id: ctx.caseId, seed: value,
        depth: Number(depth.value), window_days: Number(windowDays.value),
      });
      result.innerHTML = '';
      const st = data.stats || {};
      result.appendChild(h('div', { class: 'metrics', style: { marginBottom: '14px' } },
        metric('回流路径数', int(st.path_count), '', true),
        metric('回流金额(元)', shortMoney(st.back_amount), `流出 ${shortMoney(st.out_amount)} 元`),
        metric('回流占比', `${st.back_ratio ?? 0}%`, '相对该账户流出总额'),
        metric('检测参数', `${st.depth} 跳`, `${st.window_days} 天窗口`)));

      if (!data.paths || !data.paths.length) {
        result.appendChild(h('div', { class: 'card' }, h('div', { class: 'card-body' },
          h('div', { class: 'page-sub' }, '没有检测到时间递增的回流闭环。可尝试增加跳数或放宽时间窗口。'))));
        return;
      }

      const list = h('div', { class: 'path-list' });
      data.paths.forEach((path, index) => {
        const chain = h('div', { class: 'chain' });
        path.node_names.forEach((name, i) => {
          if (i) chain.appendChild(h('span', { class: 'arrow' }, '→'));
          chain.appendChild(h('span', { class: 'node' }, name));
        });
        list.appendChild(h('div', { class: 'path-item' },
          h('div', { style: { display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '4px' } },
            h('b', {}, `路径 ${index + 1}`),
            pill(`${path.depth} 跳`, 'blue'),
            pill(`回流 ${shortMoney(path.amount)} 元`, 'amber')),
          chain,
          h('div', { class: 'meta' },
            h('span', {}, `开始 ${path.start_time}`),
            h('span', {}, `结束 ${path.end_time}`),
            h('span', {}, `金额 ${money(path.amount)} 元`))));
      });
      result.appendChild(card('回流路径', list));
    } catch (err) {
      result.innerHTML = '';
      result.appendChild(h('div', { class: 'warn-box' }, '计算失败：' + err.message));
    }
  }

  main.appendChild(bar);
  main.appendChild(result);
  if (state.seeds.backflow) run();
}

/* ---------------------------------------------------------------- 过桥 */
async function renderBridge(main, ctx) {
  main.innerHTML = '';
  const minIn = h('input', { class: 'input', value: 50000, style: { width: '110px' } });
  const keepRatio = h('input', { class: 'input', value: 15, style: { width: '80px' } });
  const windowHours = h('input', { class: 'input', value: 48, style: { width: '80px' } });
  const result = h('div', { style: { marginTop: '14px' } });

  const bar = h('div', { class: 'card' },
    h('div', { class: 'card-body' },
      h('div', { class: 'filters' },
        h('div', { class: 'field' }, h('label', {}, '流入金额≥(元)'), minIn),
        h('div', { class: 'field' }, h('label', {}, '留存率≤(%)'), keepRatio),
        h('div', { class: 'field' }, h('label', {}, '资金停留≤(小时)'), windowHours),
        h('div', { class: 'actions' },
          h('button', { class: 'btn primary', onclick: () => run() }, '开始分析'),
          h('button', {
            class: 'btn',
            onclick: async (event) => {
              event.target.disabled = true;
              try {
                await api.createReport({
                  case_id: ctx.caseId, kind: 'bridge',
                  params: { min_in: Number(minIn.value), max_keep_ratio: Number(keepRatio.value) / 100 },
                });
                toast('过桥分析报告已生成', 'success');
                ctx.navigate('reports');
              } catch (err) { toast(err.message, 'error'); } finally { event.target.disabled = false; }
            },
          }, '生成报告'))),
      h('div', { class: 'page-sub', style: { marginTop: '8px' } },
        '过桥账户特征：大额进、几乎等额出、留存极低；资金按 FIFO 配对计算停留时长。')));

  async function run() {
    result.innerHTML = '';
    result.appendChild(loadingBox());
    try {
      const data = await api.bridge({
        case_id: ctx.caseId,
        min_in: Number(minIn.value) || 0,
        max_keep_ratio: (Number(keepRatio.value) || 0) / 100,
        window_hours: Number(windowHours.value) || 48,
        limit: 50,
      });
      result.innerHTML = '';
      result.appendChild(tableCard(
        `过桥中转账户（命中 ${data.total} 个）`,
        [
          {
            title: '账户', render: (row) => h('div', {},
              h('div', { style: { fontWeight: '600' } }, row.name || '-'),
              h('div', { class: 'mono page-sub', style: { fontSize: '11px' } }, row.account)),
          },
          { title: '流入(元)', align: 'right', render: (row) => money(row.in_amount) },
          { title: '流出(元)', align: 'right', render: (row) => money(row.out_amount) },
          { title: '留存率', align: 'right', render: (row) => `${row.keep_ratio}%` },
          { title: '过账率', align: 'right', render: (row) => `${row.throughput}%` },
          { title: '停留(小时)', align: 'right', render: (row) => row.hours ?? '-' },
          {
            title: '评分', align: 'right',
            render: (row) => h('div', { style: { display: 'flex', alignItems: 'center', gap: '6px', justifyContent: 'flex-end' } },
              h('div', { style: { width: '48px', height: '6px', background: '#eef2f8', borderRadius: '4px', overflow: 'hidden' } },
                h('div', { style: { width: Math.min(100, row.score) + '%', height: '100%', background: row.score >= 70 ? '#dc2626' : (row.score >= 45 ? '#f59e0b' : '#3b82f6') } })),
              h('span', {}, String(row.score))),
          },
          {
            title: '等级', render: (row) => pill(
              row.level === 'high' ? '高' : (row.level === 'mid' ? '中' : '低'),
              row.level === 'high' ? 'red' : (row.level === 'mid' ? 'amber' : 'blue')),
          },
        ],
        data.items,
        { note: '评分 =（1-留存率）× 过账率 × 周转速度，满分 100。点击账户行可查看画像。' }));
      result.querySelectorAll('tbody tr').forEach((tr, index) => {
        tr.style.cursor = 'pointer';
        tr.addEventListener('click', () => {
          const item = data.items[index];
          if (item) openAccountDrawer(ctx, item.account, item.name);
        });
      });
    } catch (err) {
      result.innerHTML = '';
      result.appendChild(h('div', { class: 'warn-box' }, '计算失败：' + err.message));
    }
  }

  main.appendChild(bar);
  main.appendChild(result);
  run();
}

/* ---------------------------------------------------------------- 高频高额 */
async function renderFrequency(main, ctx) {
  main.innerHTML = '';
  const metric = select([{ value: 'count', label: '按笔数' }, { value: 'amount', label: '按金额' }], 'count');
  const limit = select([20, 50, 100].map((n) => ({ value: n, label: `前 ${n} 名` })), 50);
  const result = h('div', { style: { marginTop: '14px' } });

  const bar = h('div', { class: 'card' },
    h('div', { class: 'card-body' },
      h('div', { class: 'filters' },
        h('div', { class: 'field' }, h('label', {}, '排序口径'), metric),
        h('div', { class: 'field' }, h('label', {}, '数量'), limit),
        h('div', { class: 'actions' },
          h('button', { class: 'btn primary', onclick: () => run() }, '开始分析'),
          h('button', {
            class: 'btn',
            onclick: async (event) => {
              event.target.disabled = true;
              try {
                await api.createReport({ case_id: ctx.caseId, kind: 'frequency', params: {} });
                toast('高频高额报告已生成', 'success');
                ctx.navigate('reports');
              } catch (err) { toast(err.message, 'error'); } finally { event.target.disabled = false; }
            },
          }, '生成报告'))),
      h('div', { class: 'page-sub', style: { marginTop: '8px' } },
        '以全案账户交易笔数与金额的 95 分位作为「高频 / 高额」判定阈值。')));

  async function run() {
    result.innerHTML = '';
    result.appendChild(loadingBox());
    try {
      const data = await api.frequency({
        case_id: ctx.caseId, metric: metric.value, limit: Number(limit.value),
      });
      result.innerHTML = '';
      result.appendChild(h('div', { class: 'hint-box', style: { marginBottom: '12px' } },
        `判定阈值：笔数 ≥ ${int(data.thresholds.count)} 记为「高频」，金额 ≥ ${shortMoney(data.thresholds.amount)} 元记为「高额」（共 ${int(data.thresholds.account_count)} 个账户参与统计）。`));
      result.appendChild(tableCard(
        '账户交易排行',
        [
          { title: '#', align: 'right', width: 44, render: (row, i) => i + 1 },
          {
            title: '账户', render: (row) => h('div', {},
              h('div', { style: { fontWeight: '600' } }, row.name || '-'),
              h('div', { class: 'mono page-sub', style: { fontSize: '11px' } }, row.account)),
          },
          { title: '交易笔数', align: 'right', render: (row) => int(row.count) },
          { title: '交易总额(元)', align: 'right', render: (row) => money(row.total) },
          { title: '单笔最大', align: 'right', render: (row) => shortMoney(row.max_amount) },
          { title: '平均金额', align: 'right', render: (row) => shortMoney(row.avg_amount) },
          { title: '活跃天数', align: 'right', render: (row) => int(row.days) },
          {
            title: '标签', render: (row) => h('div', { style: { display: 'flex', gap: '4px' } },
              ...(row.tags || []).map((tag) => pill(tag, tag === '高频' ? 'amber' : 'red'))),
          },
        ],
        data.items,
        { empty: '没有统计数据' }));
    } catch (err) {
      result.innerHTML = '';
      result.appendChild(h('div', { class: 'warn-box' }, '计算失败：' + err.message));
    }
  }
  main.appendChild(bar);
  main.appendChild(result);
  run();
}

/* ---------------------------------------------------------------- 打散 / 归集 */
async function renderSplit(main, ctx, mode) {
  main.innerHTML = '';
  const windowDays = h('input', { class: 'input', value: 7, style: { width: '80px' } });
  const minFanout = h('input', { class: 'input', value: 5, style: { width: '80px' } });
  const minAmount = h('input', { class: 'input', value: 1000, style: { width: '110px' } });
  const result = h('div', { style: { marginTop: '14px' } });

  const bar = h('div', { class: 'card' },
    h('div', { class: 'card-body' },
      h('div', { class: 'filters' },
        h('div', { class: 'field' }, h('label', {}, '时间窗口(天)'), windowDays),
        h('div', { class: 'field' }, h('label', {}, '对手账户数≥'), minFanout),
        h('div', { class: 'field' }, h('label', {}, '单笔金额≥(元)'), minAmount),
        h('div', { class: 'actions' },
          h('button', { class: 'btn primary', onclick: () => run() }, '开始分析'),
          h('button', {
            class: 'btn',
            onclick: async (event) => {
              event.target.disabled = true;
              try {
                await api.createReport({ case_id: ctx.caseId, kind: 'split', params: {} });
                toast('打散归集报告已生成', 'success');
                ctx.navigate('reports');
              } catch (err) { toast(err.message, 'error'); } finally { event.target.disabled = false; }
            },
          }, '生成报告'))),
      h('div', { class: 'page-sub', style: { marginTop: '8px' } },
        mode === 'split'
          ? '识别「一个账户在同一时间窗口内，向多个不同账户转出金额接近的款项」——典型的拆分转移。'
          : '识别「多个账户在同一时间窗口内，向同一账户转入金额接近的款项」——典型的归集收款。')));

  async function run() {
    result.innerHTML = '';
    result.appendChild(loadingBox());
    try {
      const data = await api.split({
        case_id: ctx.caseId, mode,
        window_days: Number(windowDays.value) || 7,
        min_fanout: Number(minFanout.value) || 5,
        min_amount: Number(minAmount.value) || 0,
        limit: 30,
      });
      result.innerHTML = '';
      if (!data.items.length) {
        result.appendChild(h('div', { class: 'card' }, h('div', { class: 'card-body' },
          h('div', { class: 'page-sub' }, '没有发现符合条件的' + (mode === 'split' ? '打散' : '归集') + '行为，可降低对手数要求。'))));
        return;
      }
      result.appendChild(tableCard(
        `${mode === 'split' ? '打散转出' : '归集入账'}账户（${data.total} 个）`,
        [
          { title: '#', align: 'right', width: 44, render: (row, i) => i + 1 },
          {
            title: '核心账户', render: (row) => h('div', {},
              h('div', { style: { fontWeight: '600' } }, row.name || '-'),
              h('div', { class: 'mono page-sub', style: { fontSize: '11px' } }, row.hub)),
          },
          { title: '对手数', align: 'right', render: (row) => int(row.peer_count) },
          { title: '笔数', align: 'right', render: (row) => int(row.count) },
          { title: '合计(元)', align: 'right', render: (row) => money(row.total) },
          { title: '平均(元)', align: 'right', render: (row) => shortMoney(row.avg) },
          {
            title: '时间窗口', render: (row) => h('span', { class: 'mono', style: { fontSize: '11.5px' } },
              `${(row.start || '').slice(5, 16)} ~ ${(row.end || '').slice(5, 16)}`),
          },
          {
            title: '查看', render: (row) => h('button', {
              class: 'btn sm',
              onclick: (event) => {
                event.stopPropagation();
                const list = h('div', { class: 'path-list' });
                row.peers.forEach((peer) => {
                  list.appendChild(h('div', {
                    class: 'path-item',
                    style: { cursor: 'pointer' },
                    onclick: () => { openAccountDrawer(ctx, peer.peer); },
                  }, h('div', { class: 'mono' }, peer.peer),
                    h('div', { class: 'meta' }, `金额 ${money(peer.amount)} 元 · ${peer.count} 笔`)));
                });
                openDrawer({ title: `${row.name || row.hub} 的对手账户`, subtitle: `共 ${row.peer_count} 个`, body: list });
              },
            }, '对手明细'),
          },
        ],
        data.items));
    } catch (err) {
      result.innerHTML = '';
      result.appendChild(h('div', { class: 'warn-box' }, '计算失败：' + err.message));
    }
  }
  main.appendChild(bar);
  main.appendChild(result);
  run();
}

/* ---------------------------------------------------------------- 现金对敲 */
async function renderCash(main, ctx) {
  main.innerHTML = '';
  const windowHours = h('input', { class: 'input', value: 72, style: { width: '80px' } });
  const tolerance = h('input', { class: 'input', value: 5, style: { width: '70px' } });
  const minAmount = h('input', { class: 'input', value: 5000, style: { width: '110px' } });
  const result = h('div', { style: { marginTop: '14px' } });

  const bar = h('div', { class: 'card' },
    h('div', { class: 'card-body' },
      h('div', { class: 'filters' },
        h('div', { class: 'field' }, h('label', {}, '时间差≤(小时)'), windowHours),
        h('div', { class: 'field' }, h('label', {}, '金额偏差≤(%)'), tolerance),
        h('div', { class: 'field' }, h('label', {}, '单笔金额≥(元)'), minAmount),
        h('div', { class: 'actions' },
          h('button', { class: 'btn primary', onclick: () => run() }, '开始分析'),
          h('button', {
            class: 'btn',
            onclick: async (event) => {
              event.target.disabled = true;
              try {
                await api.createReport({ case_id: ctx.caseId, kind: 'cashmatch', params: {} });
                toast('对敲分析报告已生成', 'success');
                ctx.navigate('reports');
              } catch (err) { toast(err.message, 'error'); } finally { event.target.disabled = false; }
            },
          }, '生成报告'))),
      h('div', { class: 'page-sub', style: { marginTop: '8px' } },
        '同一对账户之间方向相反、金额接近、时间相近的两笔流水，常对应虚假贸易、走账对敲。')));

  async function run() {
    result.innerHTML = '';
    result.appendChild(loadingBox());
    try {
      const data = await api.cashmatch({
        case_id: ctx.caseId,
        window_hours: Number(windowHours.value) || 72,
        tolerance: (Number(tolerance.value) || 0) / 100,
        min_amount: Number(minAmount.value) || 0,
        limit: 50,
      });
      result.innerHTML = '';
      result.appendChild(h('div', { class: 'metrics', style: { marginBottom: '12px' } },
        metric('疑似对敲组数', int(data.total), '', true),
        metric('时间窗口', `${data.window_hours} 小时`),
        metric('金额偏差阈值', `${(data.tolerance * 100).toFixed(1)}%`)));
      result.appendChild(tableCard(
        '等额反向交易',
        [
          { title: '#', align: 'right', width: 44, render: (row, i) => i + 1 },
          {
            title: 'A 方', render: (row) => h('div', {},
              h('div', {}, row.name_a || '-'),
              h('div', { class: 'mono page-sub', style: { fontSize: '11px' } }, row.account_a)),
          },
          {
            title: 'B 方', render: (row) => h('div', {},
              h('div', {}, row.name_b || '-'),
              h('div', { class: 'mono page-sub', style: { fontSize: '11px' } }, row.account_b)),
          },
          { title: 'A→B(元)', align: 'right', render: (row) => money(row.out_amount) },
          { title: 'B→A(元)', align: 'right', render: (row) => money(row.in_amount) },
          { title: '偏差', align: 'right', render: (row) => `${row.diff_ratio}%` },
          { title: '时间差(小时)', align: 'right', render: (row) => row.hours },
          {
            title: '时间', render: (row) => h('div', { class: 'mono', style: { fontSize: '11px' } },
              h('div', {}, row.out_time), h('div', {}, row.in_time)),
          },
        ],
        data.items,
        { empty: '没有发现等额反向交易' }));
    } catch (err) {
      result.innerHTML = '';
      result.appendChild(h('div', { class: 'warn-box' }, '计算失败：' + err.message));
    }
  }
  main.appendChild(bar);
  main.appendChild(result);
  run();
}

/* ---------------------------------------------------------------- 辅助数据导入 */
function openAuxImportModal(ctx, kind, label, onDone) {
  const fileInput = h('input', { type: 'file', accept: '.csv,.tsv,.txt,.xlsx,.xlsm' });
  const detail = h('div', {});
  const dialog = modal({
    title: `导入${label}`,
    wide: true,
    body: h('div', {},
      fileInput,
      h('div', { class: 'page-sub', style: { margin: '8px 0' } },
        '支持 CSV / Excel；按表头自动匹配字段，未识别列存入扩展字段。'),
      detail),
  });
  let token = null;

  fileInput.addEventListener('change', async () => {
    const file = fileInput.files && fileInput.files[0];
    if (!file) return;
    detail.innerHTML = '';
    detail.appendChild(h('div', { class: 'page-sub' }, '正在解析…'));
    try {
      const up = await api.auxUpload(file, file.name);
      token = up.token;
      const prev = await api.auxPreview({ token, kind });
      detail.innerHTML = '';
      const mappingRows = (prev.fields || []).map((f) => ({
        label: f.label, required: f.required,
        header: prev.mapping[f.key] != null ? prev.headers[prev.mapping[f.key]] : null,
      }));
      detail.appendChild(h('div', { class: 'result-title', style: { marginTop: '8px' } }, '字段匹配'));
      detail.appendChild(dataTable({
        columns: [
          { title: '字段', render: (r) => `${r.label}${r.required ? ' *' : ''}` },
          { title: '来源列', render: (r) => (r.header ? r.header : pill('未识别', 'amber')) },
        ],
        rows: mappingRows,
      }));
      if (prev.missing && prev.missing.length) {
        detail.appendChild(h('div', { class: 'warn-box', style: { marginTop: '8px' } },
          `缺少必填字段：${prev.missing.join('、')}，这些行将被跳过`));
      }
      detail.appendChild(h('div', { class: 'result-title', style: { marginTop: '8px' } }, '数据预览（前几行）'));
      detail.appendChild(dataTable({
        columns: (prev.headers || []).map((hd) => ({ title: hd, render: (r) => (r != null ? String(r) : '') })),
        rows: prev.samples || [],
        empty: '无数据行',
      }));
    } catch (err) {
      detail.innerHTML = '';
      detail.appendChild(h('div', { class: 'warn-box', style: { marginTop: '8px' } }, '解析失败：' + err.message));
    }
  });

  const foot = dialog.querySelector('.modal-foot');
  if (foot) {
    foot.innerHTML = '';
    foot.appendChild(h('button', { class: 'btn sm', onclick: () => dialog.close() }, '取消'));
    foot.appendChild(h('button', {
      class: 'btn sm primary',
      onclick: async (event) => {
        if (!token) { toast('请先选择文件', 'error'); return; }
        event.target.disabled = true;
        try {
          const res = await api.auxCommit({ token, kind, case_id: ctx.caseId });
          toast(`已导入 ${res.imported} 条${label}`, 'success');
          dialog.close();
          onDone && onDone();
        } catch (err) {
          toast(err.message, 'error');
        } finally {
          event.target.disabled = false;
        }
      },
    }, '确认导入'));
  }
}

function auxStatusBar(ctx, kind, label, onDone) {
  const stat = h('span', { class: 'page-sub' }, '读取中…');
  const bar = h('div', { class: 'card' },
    h('div', { class: 'card-body' },
      h('div', { class: 'filters' },
        h('div', { class: 'field' }, h('label', {}, '已导入'), stat),
        h('div', { class: 'actions' },
          h('button', { class: 'btn', onclick: () => openAuxImportModal(ctx, kind, label, () => { refresh(); onDone && onDone(); }) }, `导入${label}`),
          h('button', {
            class: 'btn',
            onclick: async () => {
              await api.auxClear({ case_id: ctx.caseId, kind });
              toast(`已清空${label}`, 'success');
              refresh();
              onDone && onDone();
            },
          }, '清空')))));
  function refresh() {
    api.auxStatus(ctx.caseId).then((res) => {
      const c = (res.kinds && res.kinds[kind] && res.kinds[kind].count) || 0;
      stat.textContent = `${c} 条`;
    }).catch(() => { stat.textContent = '-'; });
  }
  refresh();
  return bar;
}

/* ---------------------------------------------------------------- 佣金抽成 */
async function renderCommission(main, ctx) {
  main.innerHTML = '';
  const windowHours = h('input', { class: 'input', value: 24, style: { width: '70px' } });
  const minSamples = h('input', { class: 'input', value: 3, style: { width: '70px' } });
  const ratioTolerance = h('input', { class: 'input', value: 10, style: { width: '70px' } });
  const minInflow = h('input', { class: 'input', value: 1000, style: { width: '110px' } });
  const result = h('div', { style: { marginTop: '14px' } });

  const bar = h('div', { class: 'card' },
    h('div', { class: 'card-body' },
      h('div', { class: 'filters' },
        h('div', { class: 'field' }, h('label', {}, '时间窗≤(小时)'), windowHours),
        h('div', { class: 'field' }, h('label', {}, '最少样本数'), minSamples),
        h('div', { class: 'field' }, h('label', {}, '比例波动≤(%)'), ratioTolerance),
        h('div', { class: 'field' }, h('label', {}, '单笔入账≥(元)'), minInflow),
        h('div', { class: 'actions' }, h('button', { class: 'btn primary', onclick: () => run() }, '开始分析'))),
      h('div', { class: 'page-sub', style: { marginTop: '8px' } },
        '佣金/抽成卡：收到资金后，在时间窗内按稳定比例转出、抽留固定比例（如入 1 万、随即转出 8 千、抽留 2 成），是跑分、代收代付、抽水的典型特征。')));

  async function run() {
    result.innerHTML = '';
    result.appendChild(loadingBox());
    try {
      const data = await api.commission({
        case_id: ctx.caseId,
        window_hours: Number(windowHours.value) || 24,
        min_samples: Number(minSamples.value) || 3,
        ratio_tolerance: (Number(ratioTolerance.value) || 0) / 100,
        min_inflow: Number(minInflow.value) || 0,
        limit: 50,
      });
      result.innerHTML = '';
      result.appendChild(h('div', { class: 'metrics', style: { marginBottom: '12px' } },
        metric('疑似佣金卡', int(data.total), '', true),
        metric('时间窗', `${data.window_hours} 小时`),
        metric('比例波动阈值', `${(data.ratio_tolerance * 100).toFixed(1)}%`)));
      result.appendChild(tableCard(
        '佣金抽成账户',
        [
          { title: '账户', render: (row) => h('div', {}, h('div', {}, row.name || '-'), h('div', { class: 'mono page-sub', style: { fontSize: '11px' } }, row.account)) },
          { title: '样本数', align: 'right', render: (row) => int(row.samples) },
          { title: '平均转出比例', align: 'right', render: (row) => `${(row.avg_ratio * 100).toFixed(1)}%` },
          { title: '佣金比例', align: 'right', render: (row) => pill(`${row.commission_rate}%`, 'amber') },
          { title: '入账合计(元)', align: 'right', render: (row) => money(row.total_in) },
          { title: '转出合计(元)', align: 'right', render: (row) => money(row.total_out) },
          { title: '抽留(元)', align: 'right', render: (row) => money(row.retained) },
          { title: '操作', render: (row) => h('button', {
            class: 'btn sm',
            onclick: () => {
              openDrawer({
                title: `${row.name || row.account} 的抽成样本`,
                subtitle: `佣金比例约 ${row.commission_rate}%`,
                body: dataTable({
                  columns: [
                    { title: '时间', render: (s) => h('span', { class: 'mono' }, s.time) },
                    { title: '入账', align: 'right', render: (s) => money(s.in) },
                    { title: '转出', align: 'right', render: (s) => money(s.out) },
                    { title: '比例', align: 'right', render: (s) => `${s.ratio}%` },
                  ],
                  rows: row.detail || [],
                }),
              });
            },
          }, '样本') },
        ],
        data.items,
        { empty: '没有发现稳定比例的抽成账户', onRowClick: (row) => openAccountDrawer(ctx, row.account, row.name) }));
    } catch (err) {
      result.innerHTML = '';
      result.appendChild(h('div', { class: 'warn-box' }, '计算失败：' + err.message));
    }
  }
  main.appendChild(bar);
  main.appendChild(result);
  run();
}

/* ---------------------------------------------------------------- 海外消费 */
async function renderForeign(main, ctx) {
  main.innerHTML = '';
  const minForeignCount = h('input', { class: 'input', value: 2, style: { width: '70px' } });
  const minForeignCountries = h('input', { class: 'input', value: 1, style: { width: '70px' } });
  const minForeignRatio = h('input', { class: 'input', value: 5, style: { width: '70px' } });
  const result = h('div', { style: { marginTop: '14px' } });

  const bar = h('div', { class: 'card' },
    h('div', { class: 'card-body' },
      h('div', { class: 'filters' },
        h('div', { class: 'field' }, h('label', {}, '最少境外笔数'), minForeignCount),
        h('div', { class: 'field' }, h('label', {}, '最少涉及国家/地区'), minForeignCountries),
        h('div', { class: 'field' }, h('label', {}, '境外占比≥(%)'), minForeignRatio),
        h('div', { class: 'actions' }, h('button', { class: 'btn primary', onclick: () => run() }, '开始分析'))),
      h('div', { class: 'page-sub', style: { marginTop: '8px' } },
        '按摘要/商户/渠道中的境外、外币、国家地区关键词识别海外消费；多笔、多地、高占比的账户列为异常。')));

  async function run() {
    result.innerHTML = '';
    result.appendChild(loadingBox());
    try {
      const data = await api.foreign({
        case_id: ctx.caseId,
        min_foreign_count: Number(minForeignCount.value) || 2,
        min_foreign_countries: Number(minForeignCountries.value) || 1,
        min_foreign_ratio: Number(minForeignRatio.value) || 0,
        limit: 50,
      });
      result.innerHTML = '';
      result.appendChild(h('div', { class: 'metrics', style: { marginBottom: '12px' } },
        metric('疑似海外消费账户', int(data.total), '', true),
        metric('最少境外笔数', int(data.min_foreign_count)),
        metric('最少涉及国家', int(data.min_foreign_countries))));
      result.appendChild(tableCard(
        '海外消费异常账户',
        [
          { title: '账户', render: (row) => h('div', {}, h('div', {}, row.name || '-'), h('div', { class: 'mono page-sub', style: { fontSize: '11px' } }, row.account)) },
          { title: '境外笔数', align: 'right', render: (row) => int(row.foreign_count) },
          { title: '涉及国家/地区', render: (row) => h('div', {}, ...(row.countries || []).map((c) => pill(c, 'blue'))) },
          { title: '境外金额(元)', align: 'right', render: (row) => money(row.foreign_amount) },
          { title: '总转出(元)', align: 'right', render: (row) => money(row.total_out_amount) },
          { title: '占比', align: 'right', render: (row) => `${row.ratio_pct}%` },
          { title: '明细', render: (row) => h('button', {
            class: 'btn sm',
            onclick: () => openDrawer({
              title: `${row.name || row.account} 的境外交易`,
              subtitle: `共 ${row.foreign_count} 笔`,
              body: dataTable({
                columns: [
                  { title: '时间', render: (s) => h('span', { class: 'mono' }, s.time) },
                  { title: '金额', align: 'right', render: (s) => money(s.amount) },
                  { title: '国家/地区', render: (s) => (s.countries || []).map((c) => pill(c, 'blue')).concat(s.generic ? [pill('境外', 'amber')] : []) },
                  { title: '摘要/商户', render: (s) => s.text || '-' },
                ],
                rows: row.samples || [],
              }),
            }),
          }, '明细') },
        ],
        data.items,
        { empty: '没有发现海外消费异常', onRowClick: (row) => openAccountDrawer(ctx, row.account, row.name) }));
    } catch (err) {
      result.innerHTML = '';
      result.appendChild(h('div', { class: 'warn-box' }, '计算失败：' + err.message));
    }
  }
  main.appendChild(bar);
  main.appendChild(result);
  run();
}

/* ---------------------------------------------------------------- 开户测卡 */
async function renderCardProbe(main, ctx) {
  main.innerHTML = '';
  const probeMax = h('input', { class: 'input', value: 1, style: { width: '80px' } });
  const windowHours = h('input', { class: 'input', value: 72, style: { width: '80px' } });
  const minFollow = h('input', { class: 'input', value: 5000, style: { width: '110px' } });
  const result = h('div', { style: { marginTop: '14px' } });

  const bar = h('div', { class: 'card' },
    h('div', { class: 'card-body' },
      h('div', { class: 'filters' },
        h('div', { class: 'field' }, h('label', {}, '试探金额≤(元)'), probeMax),
        h('div', { class: 'field' }, h('label', {}, '时间窗≤(小时)'), windowHours),
        h('div', { class: 'field' }, h('label', {}, '大额交易≥(元)'), minFollow),
        h('div', { class: 'actions' }, h('button', { class: 'btn primary', onclick: () => run() }, '开始分析'))),
      h('div', { class: 'page-sub', style: { marginTop: '8px' } },
        '测卡/探卡：账户先出现 0.01 元、1 元等试探性小额交易，随后/前后短时间内出现大额进出，疑为开卡后先试卡再使用。')));

  async function run() {
    result.innerHTML = '';
    result.appendChild(loadingBox());
    try {
      const data = await api.cardprobe({
        case_id: ctx.caseId,
        probe_max: Number(probeMax.value) || 0,
        window_hours: Number(windowHours.value) || 72,
        min_follow_amount: Number(minFollow.value) || 0,
        limit: 50,
      });
      result.innerHTML = '';
      result.appendChild(h('div', { class: 'metrics', style: { marginBottom: '12px' } },
        metric('疑似测卡账户', int(data.total), '', true),
        metric('试探金额上限', `${data.probe_max} 元`),
        metric('时间窗', `${data.window_hours} 小时`)));
      result.appendChild(tableCard(
        '测卡账户',
        [
          { title: '账户', render: (row) => h('div', {}, h('div', {}, row.name || '-'), h('div', { class: 'mono page-sub', style: { fontSize: '11px' } }, row.account)) },
          { title: '试探笔数', align: 'right', render: (row) => int(row.probe_count) },
          { title: '最大试探金额', align: 'right', render: (row) => money(row.max_probe) },
          { title: '关联大额笔数', align: 'right', render: (row) => int(row.follow_count) },
          { title: '关联大额金额(元)', align: 'right', render: (row) => money(row.follow_amount) },
          { title: '首次试探时间', render: (row) => h('span', { class: 'mono' }, row.first_probe) },
        ],
        data.items,
        { empty: '没有发现测卡账户', onRowClick: (row) => openAccountDrawer(ctx, row.account, row.name) }));
    } catch (err) {
      result.innerHTML = '';
      result.appendChild(h('div', { class: 'warn-box' }, '计算失败：' + err.message));
    }
  }
  main.appendChild(bar);
  main.appendChild(result);
  run();
}

/* ---------------------------------------------------------------- 电商交叉 */
async function renderEcommerce(main, ctx) {
  main.innerHTML = '';
  const addressMin = h('input', { class: 'input', value: 3, style: { width: '70px' } });
  const result = h('div', { style: { marginTop: '14px' } });
  const status = auxStatusBar(ctx, 'ecommerce_shop', '电商店铺', () => run());

  const bar = h('div', { class: 'card' },
    h('div', { class: 'card-body' },
      h('div', { class: 'filters' },
        h('div', { class: 'field' }, h('label', {}, '撞车最少订单数'), addressMin),
        h('div', { class: 'actions' },
          h('button', { class: 'btn', onclick: () => openAuxImportModal(ctx, 'ecommerce_trade', '电商订单', () => run()) }, '导入电商订单'),
          h('button', { class: 'btn primary', onclick: () => run() }, '开始分析'))),
      h('div', { class: 'page-sub', style: { marginTop: '8px' } },
        '将电商店铺、订单与资金流水交叉：空壳/仿品牌店、收货电话地址撞车（刷单/虚假交易）、订单与流水订单号匹配情况。')));

  async function run() {
    result.innerHTML = '';
    result.appendChild(loadingBox());
    try {
      const data = await api.ecommerce({ case_id: ctx.caseId, address_min_orders: Number(addressMin.value) || 3, limit: 50 });
      result.innerHTML = '';
      result.appendChild(h('div', { class: 'metrics', style: { marginBottom: '12px' } },
        metric('店铺总数', int(data.shop_total), '', true),
        metric('空壳/裸店', int(data.empty_shells)),
        metric('仿品牌店', int(data.brand_like)),
        metric('订单匹配', `${data.order_match.matched}/${data.order_match.total}`)));

      result.appendChild(tableCard('店铺画像（空壳 / 仿品牌 / 流水命中）', [
        { title: '店铺', render: (row) => h('div', {}, h('div', {}, row.shop_name || '-'), h('div', { class: 'page-sub', style: { fontSize: '11px' } }, row.platform || '-')) },
        { title: '店主', render: (row) => h('div', {}, row.owner_name || '-', row.owner_type ? h('div', { class: 'page-sub' }, row.owner_type) : null) },
        { title: '完善度', render: (row) => pill(row.shop_complete || '未知', (row.shell ? 'red' : '')) },
        { title: '仿品牌', render: (row) => (row.brand_like ? pill('仿品牌', 'amber') : '-') },
        { title: '流水命中', render: (row) => (row.matched && row.matched.length ? h('div', {}, ...row.matched.map((m) => pill(m, 'green'))) : '-') },
      ], data.shops, { empty: '尚未导入电商店铺' }));

      result.appendChild(h('div', { style: { height: '14px' } }));
      result.appendChild(h('div', { class: 'chart-row' },
        tableCard('收货电话撞车', [
          { title: '电话', render: (row) => h('span', { class: 'mono' }, row.key) },
          { title: '订单数', align: 'right', render: (row) => int(row.orders) },
          { title: '店铺数', align: 'right', render: (row) => int(row.shop_count) },
          { title: '收货人数', align: 'right', render: (row) => int(row.receiver_count) },
          { title: '金额(元)', align: 'right', render: (row) => money(row.amount) },
        ], data.phone_clusters, { empty: '无撞车' }),
        tableCard('收货地址撞车', [
          { title: '地址', render: (row) => h('span', {}, row.key) },
          { title: '订单数', align: 'right', render: (row) => int(row.orders) },
          { title: '店铺数', align: 'right', render: (row) => int(row.shop_count) },
          { title: '金额(元)', align: 'right', render: (row) => money(row.amount) },
        ], data.address_clusters, { empty: '无撞车' })));

      result.appendChild(h('div', { style: { height: '14px' } }));
      result.appendChild(tableCard(
        `订单与流水匹配（未匹配 ${data.order_match.unmatched} 笔，疑虚假交易）`,
        [
          { title: '订单号', render: (row) => h('span', { class: 'mono' }, row.order_no || '-') },
          { title: '店铺', render: (row) => row.shop_name || '-' },
          { title: '付款人', render: (row) => row.payer_name || '-' },
          { title: '收货人/电话', render: (row) => h('div', {}, row.receiver || '-', h('div', { class: 'page-sub', style: { fontSize: '11px' } }, row.phone || '')) },
          { title: '金额(元)', align: 'right', render: (row) => money(row.amount) },
          { title: '时间', render: (row) => h('span', { class: 'mono' }, row.time) },
        ],
        data.order_match.samples,
        { empty: '订单均能在流水中匹配到', note: '匹配依据：订单号（微信支付订单号）或关联流水ID。' }));
    } catch (err) {
      result.innerHTML = '';
      result.appendChild(h('div', { class: 'warn-box' }, '计算失败：' + err.message));
    }
  }
  main.appendChild(status);
  main.appendChild(bar);
  main.appendChild(result);
  run();
}

/* ---------------------------------------------------------------- 账户登录 */
async function renderLogin(main, ctx) {
  main.innerHTML = '';
  const minIpAccounts = h('input', { class: 'input', value: 3, style: { width: '70px' } });
  const minAccountIps = h('input', { class: 'input', value: 3, style: { width: '70px' } });
  const result = h('div', { style: { marginTop: '14px' } });
  const status = auxStatusBar(ctx, 'login', '账户登录日志', () => run());

  const bar = h('div', { class: 'card' },
    h('div', { class: 'card-body' },
      h('div', { class: 'filters' },
        h('div', { class: 'field' }, h('label', {}, '一IP最少账号数'), minIpAccounts),
        h('div', { class: 'field' }, h('label', {}, '一账号最少IP数'), minAccountIps),
        h('div', { class: 'actions' }, h('button', { class: 'btn primary', onclick: () => run() }, '开始分析'))),
      h('div', { class: 'page-sub', style: { marginTop: '8px' } },
        '登录日志异常：同一 IP 登录多账号（共享设备/批量操作）、同一账号多地多 IP 登录（盗号/异地）、深夜异常时段登录。')));

  async function run() {
    result.innerHTML = '';
    result.appendChild(loadingBox());
    try {
      const data = await api.login({
        case_id: ctx.caseId,
        min_ip_accounts: Number(minIpAccounts.value) || 3,
        min_account_ips: Number(minAccountIps.value) || 3,
        limit: 50,
      });
      if (data.note) {
        result.innerHTML = '';
        result.appendChild(h('div', { class: 'warn-box' }, data.note));
        return;
      }
      result.innerHTML = '';
      result.appendChild(h('div', { class: 'metrics', style: { marginBottom: '12px' } },
        metric('登录日志总数', int(data.total), '', true),
        metric('一IP多账号群组', int(data.ip_cluster_total)),
        metric('一账号多IP群组', int(data.account_cluster_total)),
        metric('深夜登录账户', int(data.night_total))));

      result.appendChild(h('div', { class: 'chart-row' },
        tableCard('一 IP 登录多账号', [
          { title: 'IP', render: (row) => h('span', { class: 'mono' }, row.ip) },
          { title: '账号数', align: 'right', render: (row) => int(row.account_count) },
          { title: '登录次数', align: 'right', render: (row) => int(row.count) },
          { title: '平台', render: (row) => (row.platforms || []).join(' / ') || '-' },
          { title: '账号', render: (row) => h('div', {}, ...(row.accounts || []).slice(0, 8).map((a) => pill(a, 'blue'))) },
        ], data.ip_clusters, { empty: '无异常' }),
        tableCard('一账号多地 / 多 IP 登录', [
          { title: '账号', render: (row) => h('div', {}, row.name || '-', h('div', { class: 'mono page-sub', style: { fontSize: '11px' } }, row.account)) },
          { title: 'IP 数', align: 'right', render: (row) => int(row.ip_count) },
          { title: '登录次数', align: 'right', render: (row) => int(row.count) },
          { title: 'IP', render: (row) => h('div', {}, ...(row.ips || []).slice(0, 8).map((ip) => pill(ip, 'amber'))) },
        ], data.account_clusters, { empty: '无异常' })));

      result.appendChild(h('div', { style: { height: '14px' } }));
      result.appendChild(tableCard('深夜异常时段登录（0~6 点）', [
        { title: '账号', render: (row) => h('div', {}, row.name || '-', h('div', { class: 'mono page-sub', style: { fontSize: '11px' } }, row.account)) },
        { title: '深夜登录次数', align: 'right', render: (row) => int(row.night_count) },
      ], data.night, { empty: '无深夜登录' }));
    } catch (err) {
      result.innerHTML = '';
      result.appendChild(h('div', { class: 'warn-box' }, '计算失败：' + err.message));
    }
  }
  main.appendChild(status);
  main.appendChild(bar);
  main.appendChild(result);
  run();
}

/* ---------------------------------------------------------------- 外壳 */
function renderType(main, ctx, type) {
  switch (type) {
    case 'overview': return renderOverview(main, ctx);
    case 'trace': return renderTrace(main, ctx, 'forward');
    case 'backtrace': return renderTrace(main, ctx, 'backward');
    case 'backflow': return renderBackflow(main, ctx);
    case 'bridge': return renderBridge(main, ctx);
    case 'freq': return renderFrequency(main, ctx);
    case 'split': return renderSplit(main, ctx, 'split');
    case 'aggregate': return renderSplit(main, ctx, 'aggregate');
    case 'cash': return renderCash(main, ctx);
    case 'commission': return renderCommission(main, ctx);
    case 'foreign': return renderForeign(main, ctx);
    case 'cardprobe': return renderCardProbe(main, ctx);
    case 'ecommerce': return renderEcommerce(main, ctx);
    case 'login': return renderLogin(main, ctx);
    default: return renderOverview(main, ctx);
  }
}

function render(root, ctx) {
  root.innerHTML = '';
  if (!ctx.caseId) { noCase(root, ctx); return; }
  const query = ctx.query || {};
  if (query.type && TYPES.some((t) => t.key === query.type)) state.type = query.type;
  if (query.seed) {
    const key = state.type === 'backflow' ? 'backflow' : (state.type === 'backtrace' ? 'backtrace' : 'trace');
    state.seeds[key] = query.seed;
  }
  root.appendChild(pageHead('可疑特征分析', `${ctx.caseItem?.name || ''} · 选择左侧方法开始分析`));

  const aside = h('div', { class: 'analysis-side' });
  TYPES.forEach((type) => {
    const btn = h('button', {
      class: 'btn',
      style: { justifyContent: 'flex-start', height: 'auto', padding: '9px 12px' },
      onclick: () => {
        state.type = type.key;
        [...aside.querySelectorAll('button')].forEach((el) => el.classList.remove('primary'));
        btn.classList.add('primary');
        main.innerHTML = '';
        renderType(main, ctx, type.key);
      },
    },
      h('span', { style: { marginRight: '8px' } }, type.icon),
      h('span', {},
        h('div', { style: { fontWeight: '600' } }, type.label),
        h('div', { style: { fontSize: '11px', opacity: '.75', fontWeight: '400' } }, type.desc)));
    if (type.key === state.type) btn.classList.add('primary');
    aside.appendChild(btn);
  });

  const main = h('div', { class: 'analysis-main' });
  root.appendChild(h('div', { class: 'analysis-layout' },
    h('aside', { class: 'analysis-side card' }, h('div', { class: 'card-body' }, aside)),
    main));

  renderType(main, ctx, state.type);
}

export default { title: '可疑特征分析', render };
