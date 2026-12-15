/* 流水查询：组合筛选、批量标注/排除、导出 */
import { api } from '../api.js';
import {
  h, toast, dataTable, pager, money, shortMoney, int, timeText, download, pill, select, modal, field,
} from '../ui.js';
import { pageHead, noCase, openFlowDrawer } from './shared.js';

const FLAG_LABEL = { suspicious: '可疑', key: '重点', verified: '已核实' };
const FLAG_PILL = { suspicious: 'red', key: 'amber', verified: 'green' };
const SOURCE_LABEL = { wechat: '微信', bank: '银行', generic: '通用' };
const SOURCE_PILL = { wechat: 'green', bank: 'blue', generic: '' };

function render(root, ctx) {
  root.innerHTML = '';
  if (!ctx.caseId) { noCase(root, ctx); return; }
  root.appendChild(pageHead('流水查询', `${ctx.caseItem?.name || ''} · 组合筛选、批量标注与排除，支持导出`));

  const filters = {
    q: '', account: '', direction: '', source_type: '', batch_id: '', excluded: '',
    flag: '', channel: '', min_amount: '', max_amount: '', start: '', end: '', sort: 'time_desc',
    payer_account: '', payer_accounts: '', payee_account: '', payee_accounts: '', text: '',
  };
  const state = { page: 1, size: 50, selected: new Set(), payload: null };
  const query = ctx.query || {};
  filters.payer_account = query.payer_account || '';
  filters.payer_accounts = query.payer_accounts || '';
  filters.payee_account = query.payee_account || '';
  filters.payee_accounts = query.payee_accounts || '';
  filters.text = query.text || '';
  filters.batch_id = query.batch_id || '';

  const keyword = h('input', { class: 'input', placeholder: '姓名/账号/摘要/流水号/订单号', style: { width: '230px' }, value: query.q || '' });
  const account = h('input', { class: 'input', placeholder: '账号或姓名', style: { width: '150px' }, value: query.account || '' });
  const direction = select([
    { value: '', label: '全部方向' }, { value: '进', label: '进' }, { value: '出', label: '出' },
  ], query.direction || '');
  const source = select([
    { value: '', label: '全部来源' }, { value: 'wechat', label: '微信/财付通' },
    { value: 'bank', label: '银行' }, { value: 'generic', label: '通用' },
  ], query.source_type || '');
  const batch = select([{ value: '', label: '全部批次' }], query.batch_id || '');
  const excludedSel = select([
    { value: '', label: '全部(含排除)' }, { value: '0', label: '未排除' }, { value: '1', label: '已排除' },
  ], query.excluded || '');
  const flagSel = select([
    { value: '', label: '全部标记' }, { value: 'any', label: '有标记' },
    { value: 'suspicious', label: '可疑' }, { value: 'key', label: '重点' }, { value: 'verified', label: '已核实' },
  ], query.flag || '');
  const channel = h('input', { class: 'input', placeholder: '交易类型/渠道', style: { width: '140px' }, value: query.channel || '' });
  const minAmount = h('input', { class: 'input', placeholder: '最低', style: { width: '90px' }, value: query.min_amount || '' });
  const maxAmount = h('input', { class: 'input', placeholder: '最高', style: { width: '90px' }, value: query.max_amount || '' });
  const start = h('input', { class: 'input', type: 'date', value: query.start || '' });
  const end = h('input', { class: 'input', type: 'date', value: query.end || '' });
  const sort = select([
    { value: 'time_desc', label: '时间倒序' }, { value: 'time_asc', label: '时间正序' },
    { value: 'amount_desc', label: '金额从大到小' }, { value: 'amount_asc', label: '金额从小到大' },
  ], query.sort || 'time_desc');

  api.batches(ctx.caseId).then((res) => {
    (res.items || []).forEach((b) => {
      batch.appendChild(h('option', { value: String(b.id) },
        `${b.filename}${b.source_org ? ' · ' + b.source_org : ''} (#${b.id})`));
    });
    if (filters.batch_id) batch.value = String(filters.batch_id);
  }).catch(() => {});

  function collect() {
    filters.q = keyword.value.trim();
    filters.account = account.value.trim();
    filters.direction = direction.value;
    filters.source_type = source.value;
    filters.batch_id = batch.value;
    filters.excluded = excludedSel.value;
    filters.flag = flagSel.value;
    filters.channel = channel.value.trim();
    filters.min_amount = minAmount.value.trim();
    filters.max_amount = maxAmount.value.trim();
    filters.start = start.value;
    filters.end = end.value;
    filters.sort = sort.value;
  }

  function resetFilters() {
    keyword.value = ''; account.value = ''; direction.value = ''; source.value = '';
    batch.value = ''; excludedSel.value = ''; flagSel.value = ''; channel.value = '';
    minAmount.value = ''; maxAmount.value = ''; start.value = ''; end.value = ''; sort.value = 'time_desc';
    filters.payer_account = ''; filters.payer_accounts = '';
    filters.payee_account = ''; filters.payee_accounts = ''; filters.text = '';
    collect();
  }

  const filtersCard = h('div', { class: 'card', style: { marginBottom: '14px' } },
    h('div', { class: 'card-body' },
      h('div', { class: 'filters' },
        h('div', { class: 'field' }, h('label', {}, '关键词'), keyword),
        h('div', { class: 'field' }, h('label', {}, '相关账号/人'), account),
        h('div', { class: 'field' }, h('label', {}, '方向'), direction),
        h('div', { class: 'field' }, h('label', {}, '来源'), source),
        h('div', { class: 'field' }, h('label', {}, '批次'), batch),
        h('div', { class: 'field' }, h('label', {}, '排除分析'), excludedSel),
        h('div', { class: 'field' }, h('label', {}, '办案标记'), flagSel),
        h('div', { class: 'field' }, h('label', {}, '交易类型'), channel),
        h('div', { class: 'field' }, h('label', {}, '金额区间'), h('div', { style: { display: 'flex', gap: '6px' } }, minAmount, maxAmount)),
        h('div', { class: 'field' }, h('label', {}, '开始日期'), start),
        h('div', { class: 'field' }, h('label', {}, '截至日期'), end),
        h('div', { class: 'field' }, h('label', {}, '排序'), sort),
        h('div', { class: 'actions' },
          h('button', { class: 'btn', onclick: () => { resetFilters(); state.page = 1; reload(); } }, '重置'),
          h('button', {
            class: 'btn primary',
            onclick: () => { collect(); state.page = 1; reload(); },
          }, '查询')))));
  root.appendChild(filtersCard);

  const holder = h('div', {});
  root.appendChild(holder);

  [keyword, account, channel].forEach((el) => {
    el.addEventListener('keydown', (event) => {
      if (event.key === 'Enter') { collect(); state.page = 1; reload(); }
    });
  });

  async function exportData(format) {
    try {
      toast('正在生成导出文件…');
      collect();
      const res = await api.exportFlows({ case_id: ctx.caseId, format, ...filters });
      download(res.url);
      toast(`已导出 ${int(res.count)} 条流水`, 'success');
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  function noteModal() {
    const input = h('textarea', { class: 'input', rows: 3, placeholder: '填写办案备注（留空表示清除备注）' });
    const dialog = modal({
      title: `批量备注（已选 ${state.selected.size} 笔）`,
      body: input,
      footer: [
        h('button', { class: 'btn', onclick: () => dialog.close() }, '取消'),
        h('button', {
          class: 'btn primary',
          onclick: () => { dialog.close(); annotate({ note: input.value.trim() }); },
        }, '保存'),
      ],
    });
    setTimeout(() => input.focus(), 30);
  }

  function smallRuleModal() {
    const input = h('input', { class: 'input', type: 'number', min: 0, step: 100, placeholder: '例如 1000' });
    const dialog = modal({
      title: '排除小额流水',
      body: field('金额小于（元）的流水不参与统计与分析', input, { hint: '不删除数据，可随时「恢复全部排除」' }),
      footer: [
        h('button', { class: 'btn', onclick: () => dialog.close() }, '取消'),
        h('button', {
          class: 'btn primary',
          onclick: () => {
            const value = Number(input.value);
            if (!(value > 0)) { toast('请输入正确金额', 'error'); return; }
            dialog.close();
            runRule('small', value);
          },
        }, '确定'),
      ],
    });
    setTimeout(() => input.focus(), 30);
  }

  async function annotate(patch, label) {
    if (!state.selected.size) { toast('请先勾选流水', 'error'); return; }
    try {
      const res = await api.annotateFlows({ case_id: ctx.caseId, ids: [...state.selected], ...patch });
      toast(`${label || '已更新'} ${res.updated} 笔`, 'success');
      state.selected.clear();
      reload();
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  async function runRule(rule, value) {
    try {
      const res = await api.excludeRule({ case_id: ctx.caseId, rule, value });
      toast(`已处理 ${res.updated} 笔`, 'success');
      reload();
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  function renderBulkBar(payload) {
    const count = state.selected.size;
    if (!count) {
      return h('div', { class: 'bulk-bar' },
        h('span', { class: 'page-sub' }, '批量：'),
        h('button', { class: 'btn sm', onclick: () => runRule('fee') }, '排除手续费流水'),
        h('button', { class: 'btn sm', onclick: () => smallRuleModal() }, '排除小额流水…'),
        h('button', {
          class: 'btn sm',
          onclick: async () => {
            try {
              const res = await api.excludeRule({ case_id: ctx.caseId, rule: 'reset' });
              toast(`已恢复 ${res.updated} 笔`, 'success');
              reload();
            } catch (err) { toast(err.message, 'error'); }
          },
        }, '恢复全部排除'),
        h('span', { class: 'page-sub' }, '勾选流水后可批量标记、备注、排除（排除的流水保留但不参与统计与分析）'));
    }
    return h('div', { class: 'bulk-bar' },
      h('b', {}, `已选 ${count} 笔`),
      h('button', { class: 'btn sm', onclick: () => annotate({ flag: 'suspicious' }, '已标记可疑') }, '标记可疑'),
      h('button', { class: 'btn sm', onclick: () => annotate({ flag: 'key' }, '已标记重点') }, '标记重点'),
      h('button', { class: 'btn sm', onclick: () => annotate({ flag: 'verified' }, '已标记已核实') }, '标记已核实'),
      h('button', { class: 'btn sm', onclick: () => annotate({ flag: '' }, '已清除标记') }, '清除标记'),
      h('button', { class: 'btn sm', onclick: () => annotate({ excluded: true }, '已排除分析') }, '排除分析'),
      h('button', { class: 'btn sm', onclick: () => annotate({ excluded: false }, '已恢复分析') }, '恢复分析'),
      h('button', { class: 'btn sm', onclick: () => noteModal() }, '添加备注'),
      h('div', { class: 'spacer', style: { flex: '1' } }),
      h('button', { class: 'btn sm ghost', onclick: () => { state.selected.clear(); renderResult(); } }, '取消选择'));
  }

  function renderResult() {
    const payload = state.payload;
    if (!payload) return;
    holder.innerHTML = '';

    const pageIds = payload.items.map((row) => row.id);
    const allChecked = pageIds.length > 0 && pageIds.every((id) => state.selected.has(id));
    const selectAll = h('input', { type: 'checkbox', checked: allChecked, style: { cursor: 'pointer' } });
    selectAll.addEventListener('change', () => {
      if (selectAll.checked) pageIds.forEach((id) => state.selected.add(id));
      else pageIds.forEach((id) => state.selected.delete(id));
      renderResult();
    });

    const card = h('div', { class: 'card' });
    card.appendChild(h('div', { class: 'card-head' },
      h('h3', {}, '流水明细'),
      h('span', { class: 'page-sub' }, `合计 ${int(payload.total)} 笔 · ${shortMoney(payload.sum_amount)} 元`),
      h('div', { class: 'spacer' }),
      h('button', { class: 'btn sm', onclick: () => exportData('csv') }, '导出 CSV'),
      h('button', { class: 'btn sm', onclick: () => exportData('xlsx') }, '导出 Excel')));

    const hiddenBits = [];
    if (filters.payer_account) hiddenBits.push('付款账号=' + filters.payer_account);
    if (filters.payer_accounts) hiddenBits.push('付款账号∈[' + filters.payer_accounts + ']');
    if (filters.payee_account) hiddenBits.push('收款账号=' + filters.payee_account);
    if (filters.payee_accounts) hiddenBits.push('收款账号∈[' + filters.payee_accounts + ']');
    if (filters.text) hiddenBits.push('摘要关键词=' + filters.text);
    if (hiddenBits.length) {
      card.appendChild(h('div', { class: 'bulk-bar' },
        h('span', { class: 'page-sub' }, '来自资金流图的筛选：'),
        ...hiddenBits.map((t) => pill(t, 'blue')),
        h('button', {
          class: 'btn sm',
          onclick: () => {
            filters.payer_account = ''; filters.payer_accounts = '';
            filters.payee_account = ''; filters.payee_accounts = ''; filters.text = '';
            state.page = 1;
            reload();
          },
        }, '清除')));
    }
    card.appendChild(renderBulkBar(payload));
    card.appendChild(dataTable({
      columns: [
        {
          title: selectAll,
          width: 34,
          render: (row) => {
            const cb = h('input', { type: 'checkbox', checked: state.selected.has(row.id), style: { cursor: 'pointer' } });
            cb.addEventListener('click', (event) => event.stopPropagation());
            cb.addEventListener('change', () => {
              if (cb.checked) state.selected.add(row.id);
              else state.selected.delete(row.id);
              renderResult();
            });
            return cb;
          },
        },
        { title: '交易时间', width: 150, render: (row) => h('span', { class: 'mono', style: { whiteSpace: 'nowrap' } }, timeText(row.tx_time)) },
        {
          title: '金额(元)', align: 'right', width: 128,
          render: (row) => h('div', { style: { display: 'flex', alignItems: 'center', gap: '6px', justifyContent: 'flex-end' } },
            h('b', {}, money(row.amount)),
            row.direction ? pill(row.direction, row.direction === '进' ? 'green' : 'amber') : null),
        },
        {
          title: '付款人 / 账号', render: (row) => h('div', {},
            h('div', {}, row.payer_name || '-'),
            h('div', { class: 'page-sub mono', style: { fontSize: '11px' } }, row.payer_account || '')),
        },
        {
          title: '收款人 / 账号', render: (row) => h('div', {},
            h('div', {}, row.payee_name || '-'),
            h('div', { class: 'page-sub mono', style: { fontSize: '11px' } }, row.payee_account || '')),
        },
        {
          title: '业务标注',
          render: (row) => h('div', {},
            h('div', {}, row.summary || h('span', { class: 'muted' }, '—')),
            h('div', { class: 'page-sub', style: { fontSize: '11px' } },
              [row.channel, row.payment_type, SOURCE_LABEL[row.source_type] || ''].filter(Boolean).join(' · '))),
        },
        {
          title: '标注', width: 110,
          render: (row) => h('div', { style: { display: 'flex', flexDirection: 'column', gap: '3px', alignItems: 'flex-start' } },
            row.flag ? pill(FLAG_LABEL[row.flag] || row.flag, FLAG_PILL[row.flag] || '') : null,
            row.excluded ? pill('已排除', 'amber') : null,
            row.note ? h('span', { class: 'pill', title: row.note }, '备注') : null,
            !row.flag && !row.excluded && !row.note ? h('span', { class: 'page-sub' }, '—') : null),
        },
      ],
      rows: payload.items,
      empty: '没有符合条件的流水',
      onRowClick: (row) => openFlowDrawer(row, ctx, () => reload()),
      rowClass: (row) => (row.excluded ? 'excluded-row' : ''),
    }));
    card.appendChild(pager({
      page: payload.page, pages: payload.pages, total: payload.total, size: payload.size,
      onPage: (page) => { state.page = page; reload(); },
    }));
    holder.appendChild(card);
  }

  async function reload() {
    holder.innerHTML = '<div class="card"><div class="card-body page-sub">加载中…</div></div>';
    state.selected.clear();
    try {
      state.payload = await api.flows({
        case_id: ctx.caseId, page: state.page, size: state.size, ...filters,
      });
      if (state.payload.page > 1 && state.payload.page > state.payload.pages) {
        state.page = Math.max(1, state.payload.pages);
        return reload();
      }
      renderResult();
    } catch (err) {
      holder.innerHTML = '';
      holder.appendChild(h('div', { class: 'card' }, h('div', { class: 'card-body' },
        h('div', { class: 'warn-box' }, '查询失败：' + err.message))));
    }
  }

  renderResult();
  reload();
}

export default { title: '流水查询', render };
