/* 资金流图：账户/主体视角、多维筛选、边下钻、截断提示 */
import { api, qs } from '../api.js';
import {
  h, toast, money, shortMoney, int, debounce, pill, select, dataTable, timeText,
} from '../ui.js';
import {
  pageHead, noCase, openAccountDrawer, openSubjectDrawer, openDrawer, closeDrawer,
  pickEntityModal, pickSubjectModal, setSubjectSeed, takeSubjectSeed, takeSeed, openFlowDrawer,
} from './shared.js';
import { createGraphCanvas } from '../graph.js';

let savedStyle = 'card';
try { savedStyle = localStorage.getItem('fund.graphStyle') === 'circle' ? 'circle' : 'card'; } catch (err) { /* ignore */ }

const state = {
  caseId: null,
  seed: '',
  seedType: 'account',
  view: 'account',
  nodeStyle: savedStyle,
  subjectId: null,
  subjectName: '',
  depth: 2,
  direction: 'both',
  minAmount: '',
  start: '',
  end: '',
  sourceType: '',
  channel: '',
  keyword: '',
  flag: '',
  minEdge: '',
  maxPeers: 40,
  onlySubjects: false,
};

function entityDatalist(input) {
  const listId = 'entity-options';
  let list = document.getElementById(listId);
  if (!list) {
    list = h('datalist', { id: listId });
    document.body.appendChild(list);
  }
  input.setAttribute('list', listId);
  const search = debounce(async (value) => {
    if (!value || value.length < 1) return;
    try {
      const res = await api.entities({ case_id: state.caseId, q: value, kind: 'account', limit: 12 });
      list.innerHTML = '';
      (res.items || []).forEach((item) => {
        list.appendChild(h('option', {
          value: item.account,
          label: `${item.name || ''} · ${shortMoney(item.amount)} 元 · ${item.count} 笔`,
        }));
      });
    } catch (err) { /* ignore */ }
  }, 200);
  input.addEventListener('input', () => search(input.value.trim()));
  return list;
}

function render(root, ctx) {
  root.innerHTML = '';
  if (!ctx.caseId) { noCase(root, ctx); return; }
  if (state.caseId !== ctx.caseId) {
    Object.assign(state, {
      caseId: ctx.caseId, seed: '', seedType: 'account', view: 'account', subjectId: null, subjectName: '',
      depth: 2, direction: 'both', minAmount: '', start: '', end: '', sourceType: '', channel: '',
      keyword: '', flag: '', minEdge: '', maxPeers: 40, onlySubjects: false,
    });
  }
  state.caseId = ctx.caseId;

  root.appendChild(pageHead('资金流图', '以账户或涉案主体为中心，按资金流向展开上下游；点击连线查看往来明细'));

  const query = ctx.query || {};
  const savedSeed = takeSeed();
  const savedSubject = takeSubjectSeed();
  if (query.seed) {
    state.seed = query.seed;
    state.seedType = query.seed_type || 'account';
    state.view = 'account';
  } else if (savedSeed) {
    state.seed = savedSeed.seed;
    state.seedType = savedSeed.seedType || 'account';
    state.view = 'account';
  }
  if (query.view) state.view = query.view;
  if (query.subject_id) {
    state.view = 'subject';
    state.subjectId = Number(query.subject_id) || null;
  }
  if (savedSubject) {
    state.view = 'subject';
    state.subjectId = savedSubject.subjectId;
    state.subjectName = savedSubject.name || '';
  }
  if (query.depth) state.depth = Number(query.depth) || 2;
  if (query.direction) state.direction = query.direction;
  if (query.node_style === 'circle' || query.node_style === 'card') state.nodeStyle = query.node_style;

  /* ---------------- 控件 ---------------- */
  const viewSel = select([
    { value: 'account', label: '按账户' }, { value: 'subject', label: '按主体（合并账户）' },
  ], state.view);

  const styleBtnCard = h('button', {
    class: state.nodeStyle === 'card' ? 'active' : '',
    onclick: () => switchStyle('card'),
  }, '卡片');
  const styleBtnCircle = h('button', {
    class: state.nodeStyle === 'circle' ? 'active' : '',
    onclick: () => switchStyle('circle'),
  }, '圆形');
  const styleSeg = h('div', { class: 'seg' }, styleBtnCard, styleBtnCircle);

  function switchStyle(style) {
    state.nodeStyle = style;
    styleBtnCard.classList.toggle('active', style === 'card');
    styleBtnCircle.classList.toggle('active', style === 'circle');
    try { localStorage.setItem('fund.graphStyle', style); } catch (err) { /* ignore */ }
    if (lastData) paint(lastData);
  }

  const seedInput = h('input', {
    class: 'input', placeholder: '输入账号 / 姓名，如 622848… 或 赵德利',
    value: state.seed, style: { width: '210px' },
  });
  entityDatalist(seedInput);
  const seedType = select([
    { value: 'account', label: '账号' }, { value: 'person', label: '姓名' },
  ], state.seedType);
  const seedTypeField = h('div', { class: 'field' }, h('label', {}, '识别方式'), seedType);
  const seedWrap = h('div', { style: { display: 'flex', gap: '6px' } }, seedInput,
    h('button', {
      class: 'btn',
      onclick: () => pickEntityModal(ctx, {
        onPick: (account, name) => {
          state.seed = account;
          seedInput.value = account;
          statsEl.textContent = `已选择：${name || account}`;
        },
      }),
    }, '选择对象'));

  const subjectName = h('div', {
    class: 'input', style: { display: 'flex', alignItems: 'center', width: '180px', background: '#f8fafc' },
  }, state.subjectName || '未选择主体');
  const subjectWrap = h('div', { style: { display: 'flex', gap: '6px' } }, subjectName,
    h('button', {
      class: 'btn',
      onclick: () => pickSubjectModal(ctx, {
        onPick: (subject) => {
          state.view = 'subject';
          state.subjectId = subject.id;
          state.subjectName = subject.name;
          subjectName.textContent = subject.name;
          viewSel.value = 'subject';
          syncView();
          statsEl.textContent = `已选择主体：${subject.name}（${subject.role_label}）`;
        },
      }),
    }, '选择主体'));

  const depth = select([1, 2, 3, 4].map((d) => ({ value: d, label: `${d} 层` })), state.depth);
  const direction = select([
    { value: 'both', label: '双向展开' }, { value: 'out', label: '仅下游（追去向）' }, { value: 'in', label: '仅上游（追来源）' },
  ], state.direction);
  const minAmount = h('input', { class: 'input', placeholder: '不限', value: state.minAmount, style: { width: '100px' } });
  const start = h('input', { class: 'input', type: 'date', value: state.start });
  const end = h('input', { class: 'input', type: 'date', value: state.end });

  const sourceType = select([
    { value: '', label: '全部来源' }, { value: 'wechat', label: '微信/财付通' },
    { value: 'bank', label: '银行' }, { value: 'generic', label: '通用' },
  ], state.sourceType);
  const channel = h('input', { class: 'input', placeholder: '交易类型/渠道', value: state.channel, style: { width: '140px' } });
  const keyword = h('input', { class: 'input', placeholder: '摘要/备注/商户关键词', value: state.keyword, style: { width: '170px' } });
  const flag = select([
    { value: '', label: '全部标记' }, { value: 'any', label: '有标记' },
    { value: 'suspicious', label: '可疑' }, { value: 'key', label: '重点' }, { value: 'verified', label: '已核实' },
  ], state.flag);
  const minEdge = h('input', { class: 'input', placeholder: '不限', value: state.minEdge, style: { width: '100px' } });
  const maxPeers = select([
    { value: 20, label: '20 个' }, { value: 40, label: '40 个' }, { value: 80, label: '80 个' }, { value: 160, label: '160 个' },
  ], state.maxPeers);
  const onlySubjects = h('input', { type: 'checkbox', checked: state.onlySubjects });

  const canvasHolder = h('div', { class: 'graph-page' });
  const canvas = createGraphCanvas(canvasHolder);
  const statsEl = h('div', { class: 'page-sub', style: { marginLeft: 'auto' } });
  let lastData = null;

  function syncView() {
    const subjectMode = state.view === 'subject';
    seedWrap.style.display = subjectMode ? 'none' : 'flex';
    seedTypeField.style.display = subjectMode ? 'none' : '';
    subjectWrap.style.display = subjectMode ? 'flex' : 'none';
    subjectName.textContent = state.subjectName || '未选择主体';
  }

  function collect() {
    state.view = viewSel.value;
    state.seed = seedInput.value.trim();
    state.seedType = seedType.value;
    state.depth = Number(depth.value);
    state.direction = direction.value;
    state.minAmount = minAmount.value.trim();
    state.start = start.value;
    state.end = end.value;
    state.sourceType = sourceType.value;
    state.channel = channel.value.trim();
    state.keyword = keyword.value.trim();
    state.flag = flag.value;
    state.minEdge = minEdge.value.trim();
    state.maxPeers = Number(maxPeers.value) || 40;
    state.onlySubjects = onlySubjects.checked;
  }

  function clearFilters() {
    minAmount.value = ''; start.value = ''; end.value = '';
    sourceType.value = ''; channel.value = ''; keyword.value = ''; flag.value = '';
    minEdge.value = ''; onlySubjects.checked = false;
    collect();
    run();
  }

  /* ---------------- 往来明细抽屉 ---------------- */
  async function openEdgeDrawer(edge, nodeMap) {
    const a = nodeMap.get(edge.source) || { id: edge.source, name: edge.source, account: edge.source };
    const b = nodeMap.get(edge.target) || { id: edge.target, name: edge.target, account: edge.target };
    const label = (n) => (n.kind === 'subject' ? (n.name || n.id) : (n.name || n.account || n.id));
    const params = {
      case_id: ctx.caseId, size: 100, sort: 'time_desc',
      min_amount: state.minAmount, start: state.start, end: state.end,
      source_type: state.sourceType, channel: state.channel, text: state.keyword, flag: state.flag,
    };
    const payerAccts = a.kind === 'subject' && a.accounts?.length ? a.accounts.map((x) => x.account).join(',') : '';
    const payeeAccts = b.kind === 'subject' && b.accounts?.length ? b.accounts.map((x) => x.account).join(',') : '';
    if (payerAccts) params.payer_accounts = payerAccts; else params.payer_account = edge.source;
    if (payeeAccts) params.payee_accounts = payeeAccts; else params.payee_account = edge.target;
    if (a.kind === 'subject') params.account = '';
    if (b.kind === 'subject') params.account = '';

    const drawer = openDrawer({
      title: `${label(a)} → ${label(b)}`,
      subtitle: '往来明细',
      body: h('div', { class: 'page-sub' }, '加载往来明细…'),
    });
    try {
      const res = await api.flows(params);
      const body = drawer.querySelector('.drawer-body');
      body.innerHTML = '';
      body.appendChild(h('div', { class: 'metrics', style: { gridTemplateColumns: '1fr 1fr', marginBottom: '12px' } },
        h('div', { class: 'metric' }, h('div', { class: 'label' }, '金额合计(元)'),
          h('div', { class: 'value', style: { fontSize: '16px' } }, shortMoney(res.sum_amount))),
        h('div', { class: 'metric' }, h('div', { class: 'label' }, '笔数'),
          h('div', { class: 'value', style: { fontSize: '16px' } }, int(res.total))),
        h('div', { class: 'metric' }, h('div', { class: 'label' }, '首笔'),
          h('div', { class: 'value', style: { fontSize: '12px', marginTop: '8px' } },
            (res.items[res.items.length - 1]?.tx_time || '-').slice(0, 16))),
        h('div', { class: 'metric' }, h('div', { class: 'label' }, '末笔'),
          h('div', { class: 'value', style: { fontSize: '12px', marginTop: '8px' } },
            (res.items[0]?.tx_time || '-').slice(0, 16)))));
      body.appendChild(h('div', { class: 'result-title' },
        `明细（共 ${int(res.total)} 笔${res.total > res.items.length ? `，显示前 ${res.items.length} 笔` : ''}）`));
      body.appendChild(dataTable({
        columns: [
          { title: '交易时间', render: (r) => h('span', { class: 'mono' }, timeText(r.tx_time)) },
          { title: '金额(元)', align: 'right', render: (r) => money(r.amount) },
          { title: '方向', render: (r) => (r.direction ? pill(r.direction, r.direction === '进' ? 'green' : 'amber') : '-') },
          { title: '业务标注', render: (r) => r.summary || r.channel || '-' },
        ],
        rows: res.items,
        empty: '没有匹配的流水',
        onRowClick: (row) => openFlowDrawer(row, ctx, () => openEdgeDrawer(edge, nodeMap)),
      }));
      const foot = drawer.querySelector('.modal-foot');
      if (foot) {
        foot.innerHTML = '';
        foot.appendChild(h('button', {
          class: 'btn sm primary',
          onclick: () => {
            closeDrawer();
            const query = {
              payer_account: payerAccts ? '' : edge.source,
              payer_accounts: payerAccts,
              payee_account: payeeAccts ? '' : edge.target,
              payee_accounts: payeeAccts,
              min_amount: state.minAmount, start: state.start, end: state.end,
              source_type: state.sourceType, channel: state.channel,
              text: state.keyword, flag: state.flag,
            };
            ctx.navigate('flows', qs(query).replace(/^\?/, ''));
          },
        }, '在流水查询中查看全部'));
      }
    } catch (err) {
      drawer.querySelector('.drawer-body').textContent = '加载失败：' + err.message;
    }
  }

  /* ---------------- 生成图 ---------------- */
  async function run() {
    if (state.view === 'subject') {
      if (!state.subjectId) { toast('请先选择涉案主体', 'error'); return; }
    } else if (!state.seed.trim()) {
      toast('请先输入或选择分析对象', 'error'); return;
    }
    statsEl.textContent = '正在计算资金路径…';
    try {
      const data = await api.graph({
        case_id: ctx.caseId,
        seed: state.view === 'subject' ? '' : state.seed,
        seed_type: state.seedType,
        view: state.view,
        subject_id: state.view === 'subject' ? state.subjectId : undefined,
        depth: state.depth,
        direction: state.direction,
        min_amount: state.minAmount,
        start: state.start,
        end: state.end,
        min_edge: state.minEdge,
        source_type: state.sourceType,
        channel: state.channel,
        keyword: state.keyword,
        flag: state.flag,
        only_subjects: state.onlySubjects ? 1 : '',
        max_peers: state.maxPeers,
      });
      if (!data.nodes || !data.nodes.length) {
        statsEl.textContent = '';
        toast(data.note || '没有找到匹配的资金路径', 'error');
        return;
      }
      if (state.view === 'account') {
        // 账户视角：叠加主体角色
        try {
          const smap = (await api.subjectMap(ctx.caseId)).map || {};
          data.nodes.forEach((node) => {
            const m = smap[node.account || node.id];
            if (m) { node.role = m.role; node.role_label = m.role_label; }
          });
        } catch (err) { /* 角色不影响主流程 */ }
      }
      const nodeMap = new Map(data.nodes.map((n) => [n.id, n]));
      lastData = data;
      paint(data, nodeMap);
    } catch (err) {
      statsEl.textContent = '';
      toast(err.message, 'error');
    }
  }

  function paint(data, nodeMapParam) {
    const nodeMap = nodeMapParam || new Map(data.nodes.map((n) => [n.id, n]));
    canvas.setData({ nodes: data.nodes, edges: data.edges }, {
      centerId: data.seed?.id,
      nodeStyle: state.nodeStyle,
      onNodeClick: (node) => {
        if (node.kind === 'subject' && node.subject_id) openSubjectDrawer(ctx, node);
        else openAccountDrawer(ctx, node.account || node.id, node.name);
      },
      onNodeDblClick: (node) => {
        if (node.kind === 'subject' && node.subject_id) {
          state.view = 'subject';
          state.subjectId = node.subject_id;
          state.subjectName = node.name || '';
          viewSel.value = 'subject';
          syncView();
        } else {
          state.view = 'account';
          state.seed = node.account || node.id;
          seedInput.value = state.seed;
          viewSel.value = 'account';
          syncView();
        }
        run();
      },
      onEdgeClick: (edge) => openEdgeDrawer(edge, nodeMap),
    });
    renderStats(data);
  }

  function renderStats(data) {
    statsEl.innerHTML = '';
    statsEl.appendChild(h('span', {},
      `节点 ${data.stats.node_count} 个 · 路径 ${data.stats.edge_count} 条 · 图内合计 ${shortMoney(data.stats.total_amount)} 元`));
    if (data.view === 'subject' && data.stats.internal_transfer_count) {
      statsEl.appendChild(pill(
        `主体内互转 ${data.stats.internal_transfer_count} 笔 · ${shortMoney(data.stats.internal_transfer_amount)} 元（已合并）`, 'blue'));
    }
    if (data.stats.hidden_peer_count) {
      statsEl.appendChild(pill(
        `每节点仅显示前 ${data.stats.max_peers} 个对手，另隐藏 ${data.stats.hidden_peer_count} 个（约 ${shortMoney(data.stats.hidden_peer_amount)} 元）`, 'amber'));
      if (state.maxPeers < 160) {
        statsEl.appendChild(h('button', {
          class: 'btn sm',
          onclick: () => {
            state.maxPeers = state.maxPeers < 80 ? 80 : 160;
            maxPeers.value = String(state.maxPeers);
            run();
          },
        }, state.maxPeers < 80 ? '显示更多对手（每节点 80）' : '显示更多对手（每节点 160）'));
      }
    }
    if (data.truncated && (data.truncated_reasons || []).some((r) => r === 'nodes' || r === 'edges')) {
      statsEl.appendChild(pill('节点或边数量达到上限，已截断', 'amber'));
    }
  }

  /* ---------------- 工具栏 ---------------- */
  const toolbar = h('div', { class: 'card' },
    h('div', { class: 'card-body' },
      h('div', { class: 'graph-toolbar' },
        h('div', { class: 'field' }, h('label', {}, '视角'), viewSel),
        h('div', { class: 'field' }, h('label', {}, '节点样式'), styleSeg),
        h('div', { class: 'field' }, h('label', {}, '分析对象'), seedWrap, subjectWrap),
        seedTypeField,
        h('div', { class: 'field' }, h('label', {}, '展开层级'), depth),
        h('div', { class: 'field' }, h('label', {}, '方向'), direction),
        h('div', { class: 'actions' },
          h('button', { class: 'btn primary', onclick: () => { collect(); run(); } }, '生成资金图'),
          h('button', { class: 'btn', onclick: () => clearFilters() }, '清除筛选'))),
      h('div', { class: 'graph-toolbar', style: { marginTop: '10px', paddingTop: '10px', borderTop: '1px solid #eef2f8' } },
        h('div', { class: 'field' }, h('label', {}, '来源'), sourceType),
        h('div', { class: 'field' }, h('label', {}, '交易类型'), channel),
        h('div', { class: 'field' }, h('label', {}, '关键词'), keyword),
        h('div', { class: 'field' }, h('label', {}, '办案标记'), flag),
        h('div', { class: 'field' }, h('label', {}, '单笔金额≥'), minAmount),
        h('div', { class: 'field' }, h('label', {}, '累计金额≥'), minEdge),
        h('div', { class: 'field' }, h('label', {}, '每节点对手数≤'), maxPeers),
        h('div', { class: 'field' }, h('label', {}, '开始日期'), start),
        h('div', { class: 'field' }, h('label', {}, '截至日期'), end),
        h('label', { style: { display: 'flex', alignItems: 'center', gap: '6px', fontSize: '12px', color: '#4d5f7a', paddingBottom: '8px' } },
          onlySubjects, '仅主体库账户')),
      h('div', { style: { display: 'flex', marginTop: '10px', alignItems: 'center', gap: '8px', flexWrap: 'wrap' } }, statsEl)));
  root.appendChild(toolbar);
  root.appendChild(h('div', { style: { height: '10px' } }));
  root.appendChild(canvasHolder);

  viewSel.addEventListener('change', () => {
    state.view = viewSel.value;
    syncView();
    if ((state.view === 'subject' && state.subjectId) || (state.view === 'account' && state.seed)) {
      collect();
      run();
    }
  });
  seedInput.addEventListener('keydown', (event) => {
    if (event.key === 'Enter') { collect(); run(); }
  });

  syncView();
  if (state.view === 'subject' && state.subjectId && !state.subjectName) {
    api.subject(state.subjectId).then((res) => {
      state.subjectName = res.item.name;
      subjectName.textContent = res.item.name;
    }).catch(() => {});
  }
  if ((state.view === 'account' && state.seed) || (state.view === 'subject' && state.subjectId)) {
    collect();
    run();
  } else if (state.view === 'subject') {
    statsEl.textContent = '请选择涉案主体作为中心';
  } else {
    statsEl.textContent = '输入账号或人名开始；双击图中节点可将其设为中心。';
    api.ranking({ case_id: ctx.caseId, sort: 'amount', limit: 1 }).then((res) => {
      const top = (res.items || [])[0];
      if (!top || state.seed) return;
      state.seed = top.account;
      seedInput.value = top.account;
      statsEl.textContent = `已自动载入金额最大的账户：${top.name || top.account}`;
      run();
    }).catch(() => {});
  }
}

export default { title: '资金流图', render };
