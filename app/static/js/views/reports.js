/* 分析报告：生成、预览、导出 */
import { api } from '../api.js';
import { h, toast, dataTable, timeText, pill, field, select, confirmDialog } from '../ui.js';
import { pageHead, noCase, pickEntityModal } from './shared.js';

const KINDS = [
  { value: 'case', label: '案件综合分析报告', needSubject: false },
  { value: 'trace', label: '资金去向追踪报告', needSubject: true },
  { value: 'backflow', label: '资金回流分析报告', needSubject: true },
  { value: 'bridge', label: '过桥中转分析报告', needSubject: false },
  { value: 'frequency', label: '高频高额分析报告', needSubject: false },
  { value: 'split', label: '打散归集分析报告', needSubject: false },
  { value: 'cashmatch', label: '现金对敲分析报告', needSubject: false },
];

const state = { currentId: 0, subject: '', traceMode: 'forward' };

async function generate(ctx, kind, subject, extra = {}) {
  const res = await api.createReport({ case_id: ctx.caseId, kind, params: { subject, ...extra } });
  return res.id;
}

function previewPanel(ctx, reportId) {
  if (!reportId) {
    return h('div', { class: 'card' },
      h('div', { class: 'empty-state' },
        h('div', { class: 'icon' }, '▦'),
        h('div', { class: 'title' }, '选择一份报告查看'),
        h('div', { class: 'desc' }, '左侧可一键生成各类分析报告，报告内容包含案件概况、可疑特征与分析结论。')));
  }
  return h('div', { class: 'card' },
    h('div', { class: 'card-head' },
      h('h3', {}, '报告预览'), h('div', { class: 'spacer' }),
      h('a', { class: 'btn sm', href: `/api/reports/${reportId}/html`, target: '_blank' }, '新窗口打开'),
      h('a', { class: 'btn sm primary', href: `/api/reports/${reportId}/html`, download: `报告_${reportId}.html` }, '下载 HTML'),
      h('button', {
        class: 'btn sm',
        onclick: () => {
          const win = window.open(`/api/reports/${reportId}/html`, '_blank');
          if (win) setTimeout(() => { try { win.print(); } catch (err) { /* ignore */ } }, 600);
        },
      }, '打印 / 另存 PDF'),
      h('button', {
        class: 'btn sm danger',
        onclick: async () => {
          const ok = await confirmDialog('确定删除这份报告？', { danger: true });
          if (!ok) return;
          try {
            await api.deleteReport(reportId);
            state.currentId = 0;
            toast('报告已删除', 'success');
            ctx.renderRoute();
          } catch (err) { toast(err.message, 'error'); }
        },
      }, '删除')),
    h('iframe', { class: 'report-frame', src: `/api/reports/${reportId}/html`, title: '报告预览' }));
}

function render(root, ctx) {
  root.innerHTML = '';
  if (!ctx.caseId) { noCase(root, ctx); return; }
  root.appendChild(pageHead('分析报告', `${ctx.caseItem?.name || ''} · 自动生成可归档的分析报告`));

  const layout = h('div', { class: 'analysis-layout', style: { gridTemplateColumns: '290px 1fr' } });
  const side = h('div', { class: 'card' });
  const main = h('div');

  const kindSelect = select(KINDS.map((k) => ({ value: k.value, label: k.label })), 'case');
  const subjectInput = h('input', { class: 'input', placeholder: '账号或姓名', value: state.subject });
  const modeSelect = select([
    { value: 'forward', label: '向下追踪（资金去向）' },
    { value: 'backward', label: '向上溯源（资金来源）' },
  ], state.traceMode);
  const subjectBox = h('div', { class: 'field' }, h('label', {}, '分析对象'), subjectInput);
  const modeBox = h('div', { class: 'field' }, h('label', {}, '追踪方向'), modeSelect);
  const picker = h('button', {
    class: 'btn',
    style: { width: '100%' },
    onclick: () => pickEntityModal(ctx, {
      onPick: (account) => { subjectInput.value = account; state.subject = account; },
    }),
  }, '从账户列表选择');

  const syncFields = () => {
    const kind = KINDS.find((k) => k.value === kindSelect.value);
    subjectBox.style.display = kind.needSubject ? '' : 'none';
    picker.style.display = kind.needSubject ? '' : 'none';
    modeBox.style.display = kind.value === 'trace' ? '' : 'none';
  };
  kindSelect.addEventListener('change', syncFields);

  side.appendChild(h('div', { class: 'card-body', style: { display: 'flex', flexDirection: 'column', gap: '10px' } },
    field('报告类型', kindSelect),
    subjectBox,
    picker,
    modeBox,
    h('button', {
      class: 'btn primary',
      onclick: async (event) => {
        const kind = kindSelect.value;
        const needSubject = KINDS.find((k) => k.value === kind).needSubject;
        const subject = subjectInput.value.trim();
        if (needSubject && !subject) { toast('请先填写分析对象', 'error'); return; }
        event.target.disabled = true;
        event.target.textContent = '生成中…';
        try {
          const extra = kind === 'trace' ? { mode: modeSelect.value, depth: 3, window_hours: 72 } : {};
          const id = await generate(ctx, kind, subject, extra);
          state.currentId = id;
          toast('报告已生成', 'success');
          ctx.renderRoute();
        } catch (err) {
          toast(err.message, 'error');
        } finally {
          event.target.disabled = false;
          event.target.textContent = '生成报告';
        }
      },
    }, '生成报告'),
    h('div', { class: 'hint-box' }, '报告由当前案件数据实时计算生成，包含指标、可疑账户清单与结论建议，可直接打印或导出 PDF。')));

  const listCard = h('div', { class: 'card', style: { marginTop: '14px' } });
  listCard.appendChild(h('div', { class: 'card-head' }, h('h3', {}, '历史报告')));
  const listBody = h('div', { class: 'card-body tight', style: { maxHeight: '260px', overflow: 'auto' } }, h('div', { class: 'page-sub', style: { padding: '12px' } }, '加载中…'));
  listCard.appendChild(listBody);
  side.appendChild(listCard);

  layout.appendChild(side);
  layout.appendChild(main);
  root.appendChild(layout);

  (async () => {
    try {
      const data = await api.reports(ctx.caseId);
      const items = data.items || [];
      listBody.innerHTML = '';
      if (!items.length) {
        listBody.appendChild(h('div', { class: 'page-sub', style: { padding: '12px' } }, '还没有生成报告'));
      }
      items.forEach((item) => {
        const active = Number(item.id) === Number(state.currentId);
        listBody.appendChild(h('div', {
          style: {
            padding: '9px 12px', borderBottom: '1px solid #eef2f8', cursor: 'pointer',
            background: active ? '#f2f7ff' : '',
          },
          onclick: () => { state.currentId = item.id; ctx.renderRoute(); },
        },
          h('div', { style: { fontSize: '12.5px', fontWeight: active ? '600' : '400' } }, item.title),
          h('div', { class: 'page-sub', style: { fontSize: '11px' } },
            `${timeText(item.created_at)}${item.subject ? ' · ' + item.subject : ''}`)));
      });
      if (!state.currentId && items.length) {
        state.currentId = items[0].id;
        ctx.renderRoute();
        return;
      }
      main.appendChild(previewPanel(ctx, state.currentId));
    } catch (err) {
      listBody.innerHTML = '';
      listBody.appendChild(h('div', { class: 'warn-box', style: { margin: '10px' } }, '加载失败：' + err.message));
      main.appendChild(previewPanel(ctx, state.currentId));
    }
  })();

  syncFields();
}

export default { title: '分析报告', render };
