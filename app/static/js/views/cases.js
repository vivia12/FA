/* 案件管理 */
import { api } from '../api.js';
import {
  h, toast, modal, dataTable, emptyState, field, select, money, shortMoney, int,
  timeText, confirmDialog, pill,
} from '../ui.js';

const STATUS_PILL = { analyzing: 'blue', done: 'green', archived: '' };
const STATUS_TEXT = { analyzing: '分析中', done: '分析完成', archived: '已归档' };

function head() {
  return h('div', { class: 'page-head' },
    h('h1', { class: 'page-title' }, '案件管理'),
    h('span', { class: 'page-sub' }, '每个案件独立存储流水与分析结果'));
}

export function createCaseDialog(ctx, { onCreated } = {}) {
  const name = h('input', { class: 'input', placeholder: '例如：2026-0912 冒充公检法诈骗案', maxlength: 40 });
  const caseNo = h('input', { class: 'input', placeholder: '留空自动生成' });
  const type = select((ctx.meta.case_types || ['刑侦']).map((t) => ({ value: t, label: t })), '刑侦');
  const region = h('input', { class: 'input', placeholder: '如：广东省深圳市' });
  const handler = h('input', { class: 'input', placeholder: '主办人 / 办案人' });
  const coHandler = h('input', { class: 'input', placeholder: '协办人 / 专案组' });
  const source = select(['', '报案', '移送', '自侦', '线索移交', '其他'].map((v) => ({
    value: v, label: v || '（未填写）',
  })), '');
  const filedAt = h('input', { class: 'input', type: 'date' });
  const stage = select(['', '初查', '立案', '侦查取证', '审查起诉', '已结案'].map((v) => ({
    value: v, label: v || '（未填写）',
  })), '');
  const remark = h('textarea', { class: 'input', rows: 3, placeholder: '案情摘要（可选）' });

  const dialog = modal({
    title: '新建案件',
    wide: true,
    body: h('div', { class: 'form-grid' },
      h('div', { class: 'full' }, field('案件名称', name, { required: true, hint: '最多 40 个字' })),
      field('案件编号', caseNo, { hint: '可填正式案号，留空则自动生成' }),
      field('案件类型', type),
      field('案件来源', source),
      field('立案时间', filedAt),
      field('地区 / 单位', region),
      field('主办人', handler),
      field('协办人 / 专案组', coHandler),
      field('案件阶段', stage),
      h('div', { class: 'full' }, field('案情摘要', remark))),
    footer: [
      h('button', { class: 'btn', onclick: () => dialog.close() }, '取消'),
      h('button', {
        class: 'btn primary',
        onclick: async (event) => {
          const title = name.value.trim();
          if (!title) { toast('请填写案件名称', 'error'); name.focus(); return; }
          event.target.disabled = true;
          try {
            const res = await api.createCase({
              name: title,
              case_no: caseNo.value.trim(),
              case_type: type.value,
              region: region.value.trim(),
              handler: handler.value.trim(),
              remark: remark.value.trim(),
              source: source.value,
              filed_at: filedAt.value,
              co_handler: coHandler.value.trim(),
              stage: stage.value,
            });
            dialog.close();
            toast('案件已创建', 'success');
            await ctx.refreshCases();
            ctx.setCase(res.item.id);
            onCreated ? onCreated(res.item) : ctx.navigate('workbench');
          } catch (err) {
            toast(err.message, 'error');
          } finally {
            event.target.disabled = false;
          }
        },
      }, '创建'),
    ],
  });
  setTimeout(() => name.focus(), 30);
}

async function load(root, ctx, filters = {}) {
  root.innerHTML = '';
  root.appendChild(head());

  const keyword = h('input', { class: 'input', placeholder: '案件名称 / 编号 / 办案人', value: filters.q || '' });
  const status = select([
    { value: '', label: '全部状态' },
    { value: 'analyzing', label: '分析中' },
    { value: 'done', label: '分析完成' },
    { value: 'archived', label: '已归档' },
  ], filters.status || '');
  const bar = h('div', { class: 'card', style: { marginBottom: '14px' } },
    h('div', { class: 'card-body' },
      h('div', { class: 'filters' },
        h('div', { class: 'field wide' }, h('label', {}, '关键词'), keyword),
        h('div', { class: 'field' }, h('label', {}, '状态'), status),
        h('div', { class: 'actions' },
          h('button', { class: 'btn', onclick: () => load(root, ctx, {}) }, '重置'),
          h('button', { class: 'btn', onclick: () => load(root, ctx, { q: keyword.value.trim(), status: status.value }) }, '查询'),
          h('button', { class: 'btn primary', onclick: () => createCaseDialog(ctx) }, '＋ 新建案件')))));
  root.appendChild(bar);

  let items = [];
  try {
    const res = await api.cases({ q: filters.q || '', status: filters.status || '' });
    items = res.items || [];
  } catch (err) {
    root.appendChild(h('div', { class: 'card' }, h('div', { class: 'card-body' },
      h('div', { class: 'warn-box' }, '加载失败：' + err.message))));
    return;
  }

  const card = h('div', { class: 'card' });
  card.appendChild(h('div', { class: 'card-head' },
    h('h3', {}, '案件列表'), h('span', { class: 'page-sub' }, `${items.length} 个案件`),
    h('div', { class: 'spacer' }),
    h('button', { class: 'btn sm', onclick: () => load(root, ctx, filters) }, '刷新')));

  if (!items.length && !filters.q && !filters.status) {
    card.appendChild(emptyState('▤', '还没有任何案件',
      '先新建一个案件，或载入内置演示数据快速体验完整分析流程（约 700 笔流水）。',
      h('div', { style: { display: 'flex', gap: '10px' } },
        h('button', { class: 'btn primary', onclick: () => createCaseDialog(ctx) }, '新建案件'),
        h('button', {
          class: 'btn',
          onclick: async (event) => {
            event.target.disabled = true;
            event.target.textContent = '正在生成…';
            try {
              const res = await api.loadDemo(true);
              await ctx.refreshCases();
              ctx.setCase(res.case_id);
              toast(`演示案件已载入：${res.flows} 笔流水`, 'success');
              ctx.navigate('analysis');
            } catch (err) {
              toast(err.message, 'error');
              event.target.disabled = false;
              event.target.textContent = '载入演示案件';
            }
          },
        }, '载入演示案件'))));
    root.appendChild(card);
    return;
  }

  card.appendChild(dataTable({
    columns: [
      {
        title: '案件名称', render: (row) => h('div', {},
          h('div', { style: { fontWeight: '600' } }, row.name),
          h('div', { class: 'page-sub', style: { fontSize: '11px' } }, row.remark || '—')),
      },
      { title: '案件编号', className: 'mono', render: (row) => row.case_no },
      { title: '类型', render: (row) => pill(row.case_type, 'blue') },
      { title: '有效流水', align: 'right', render: (row) => int(row.flow_count) },
      { title: '流入(元)', align: 'right', render: (row) => shortMoney(row.in_amount) },
      { title: '流出(元)', align: 'right', render: (row) => shortMoney(row.out_amount) },
      {
        title: '净额(元)', align: 'right',
        render: (row) => h('span', { class: row.net_amount >= 0 ? 'money-pos' : 'money-neg' }, shortMoney(row.net_amount)),
      },
      { title: '主体', align: 'right', render: (row) => int(row.subject_count) },
      { title: '状态', render: (row) => pill(STATUS_TEXT[row.status] || row.status, STATUS_PILL[row.status] || '') },
      { title: '创建时间', render: (row) => timeText(row.created_at) },
      {
        title: '操作',
        render: (row) => h('div', { style: { display: 'flex', gap: '6px' } },
          h('button', {
            class: 'btn sm primary',
            onclick: (event) => { event.stopPropagation(); ctx.setCase(row.id); ctx.navigate('workbench'); },
          }, '进入'),
          h('button', {
            class: 'btn sm',
            onclick: async (event) => {
              event.stopPropagation();
              const ok = await confirmDialog(`确定删除案件「${row.name}」及其全部流水与报告？此操作不可恢复。`, { danger: true });
              if (!ok) return;
              try {
                await api.deleteCase(row.id);
                toast('案件已删除', 'success');
                if (Number(ctx.caseId) === Number(row.id)) ctx.setCase(null);
                await ctx.refreshCases();
                load(root, ctx, filters);
              } catch (err) { toast(err.message, 'error'); }
            },
          }, '删除')),
      },
    ],
    rows: items,
    empty: '没有符合条件的案件',
    onRowClick: (row) => { ctx.setCase(row.id); ctx.navigate('workbench'); },
  }));
  root.appendChild(card);
}

export default {
  title: '案件管理',
  render(root, ctx) {
    load(root, ctx, {});
    if (ctx.query && ctx.query.new) {
      setTimeout(() => createCaseDialog(ctx), 60);
    }
  },
};
