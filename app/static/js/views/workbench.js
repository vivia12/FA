/* 案件工作台：案件信息、口径指标、数据/调证、主体、动态 */
import { api } from '../api.js';
import {
  h, toast, modal, field, select, money, shortMoney, int, timeText, pill, debounce,
} from '../ui.js';
import {
  pageHead, noCase, openBatchMetaModal, ROLE_PILL_CLASS,
} from './shared.js';
import { trendChart, barList } from '../charts.js';

const STATUS_TEXT = { analyzing: '分析中', done: '分析完成', archived: '已归档' };
const FLAG_LABEL = { suspicious: '可疑', key: '重点', verified: '已核实' };

function metric(label, value, hint = '', accent = false) {
  return h('div', { class: `metric${accent ? ' accent' : ''}` },
    h('div', { class: 'label' }, label),
    h('div', { class: 'value' }, value),
    hint ? h('div', { class: 'hint' }, hint) : null);
}

function infoItem(label, value) {
  return h('div', { style: { minWidth: '0' } },
    h('div', { class: 'page-sub', style: { fontSize: '11.5px', marginBottom: '2px' } }, label),
    h('div', { style: { fontSize: '13px', wordBreak: 'break-all' } }, value || '—'));
}

function editCaseModal(ctx, onSaved) {
  const item = ctx.caseItem || {};
  const name = h('input', { class: 'input', value: item.name || '', maxlength: 40 });
  const type = select((ctx.meta.case_types || ['刑侦']).map((t) => ({ value: t, label: t })), item.case_type || '刑侦');
  const status = select((ctx.meta.statuses || [
    { value: 'analyzing', label: '分析中' }, { value: 'done', label: '分析完成' }, { value: 'archived', label: '已归档' },
  ]), item.status || 'analyzing');
  const source = select(['', '报案', '移送', '自侦', '线索移交', '其他'].map((v) => ({ value: v, label: v || '（未填写）' })), item.source || '');
  const filedAt = h('input', { class: 'input', type: 'date', value: item.filed_at || '' });
  const region = h('input', { class: 'input', value: item.region || '' });
  const handler = h('input', { class: 'input', value: item.handler || '' });
  const coHandler = h('input', { class: 'input', value: item.co_handler || '' });
  const stage = select(['', '初查', '立案', '侦查取证', '审查起诉', '已结案'].map((v) => ({ value: v, label: v || '（未填写）' })), item.stage || '');
  const remark = h('textarea', { class: 'input', rows: 3 });
  remark.value = item.remark || '';

  const dialog = modal({
    title: '编辑案件信息',
    wide: true,
    body: h('div', { class: 'form-grid' },
      h('div', { class: 'full' }, field('案件名称', name, { required: true })),
      field('案件编号', h('div', { class: 'input', style: { display: 'flex', alignItems: 'center', background: '#f8fafc' } }, item.case_no || '-')),
      field('案件类型', type),
      field('状态', status),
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
          if (!name.value.trim()) { toast('请填写案件名称', 'error'); return; }
          event.target.disabled = true;
          try {
            await api.updateCase(ctx.caseId, {
              name: name.value.trim(), case_type: type.value, status: status.value,
              source: source.value, filed_at: filedAt.value, region: region.value.trim(),
              handler: handler.value.trim(), co_handler: coHandler.value.trim(),
              stage: stage.value, remark: remark.value.trim(),
            });
            dialog.close();
            toast('案件信息已更新', 'success');
            await ctx.refreshCases();
            onSaved && onSaved();
          } catch (err) {
            toast(err.message, 'error');
            event.target.disabled = false;
          }
        },
      }, '保存'),
    ],
  });
}

function smallStatModal(ctx, onSaved) {
  const input = h('input', { class: 'input', type: 'number', min: 0, step: 100, placeholder: '例如 1000' });
  const dialog = modal({
    title: '排除小额流水',
    body: h('div', {},
      field('金额小于（元）的流水不参与统计与分析', input, { hint: '只做排除标记，不删除数据，可随时恢复' })),
    footer: [
      h('button', { class: 'btn', onclick: () => dialog.close() }, '取消'),
      h('button', {
        class: 'btn primary',
        onclick: async (event) => {
          const value = Number(input.value);
          if (!(value > 0)) { toast('请输入正确金额', 'error'); input.focus(); return; }
          event.target.disabled = true;
          try {
            const res = await api.excludeRule({ case_id: ctx.caseId, rule: 'small', value });
            dialog.close();
            toast(`已排除 ${res.updated} 笔小额流水`, 'success');
            onSaved && onSaved();
          } catch (err) {
            toast(err.message, 'error');
            event.target.disabled = false;
          }
        },
      }, '确定'),
    ],
  });
  setTimeout(() => input.focus(), 30);
}

function renderCaseCard(ctx, wb, onReload) {
  const c = wb.case;
  const card = h('div', { class: 'card' },
    h('div', { class: 'card-head' },
      h('h3', {}, c.name),
      pill(STATUS_TEXT[c.status] || c.status, c.status === 'done' ? 'green' : 'blue'),
      h('span', { class: 'page-sub' }, c.case_no),
      h('div', { class: 'spacer' }),
      h('button', { class: 'btn sm', onclick: () => editCaseModal(ctx, onReload) }, '编辑案件信息')));
  card.appendChild(h('div', { class: 'card-body' },
    h('div', { style: { display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(150px, 1fr))', gap: '12px 18px' } },
      infoItem('案件类型', c.case_type),
      infoItem('案件来源', c.source),
      infoItem('立案时间', c.filed_at),
      infoItem('地区 / 单位', c.region),
      infoItem('主办人', c.handler),
      infoItem('协办人 / 专案组', c.co_handler),
      infoItem('案件阶段', c.stage),
      infoItem('创建时间', timeText(c.created_at)),
      infoItem('更新时间', timeText(c.updated_at))),
    c.remark ? h('div', { class: 'hint-box', style: { marginTop: '12px' } }, '案情摘要：' + c.remark) : null));
  return card;
}

function renderMetrics(wb) {
  const m = wb.metrics;
  return h('div', { class: 'metrics', style: { marginBottom: '14px' } },
    metric('有效流水', int(m.flow_count), m.excluded_count ? `已排除分析 ${int(m.excluded_count)} 笔` : '全部参与分析', true),
    metric('交易总额(元)', shortMoney(m.total_amount), '双向合计'),
    metric('流入合计(元)', shortMoney(m.in_amount), `进 ${int(m.in_count)} 笔`),
    metric('流出合计(元)', shortMoney(m.out_amount), `出 ${int(m.out_count)} 笔`),
    metric('净额(元)', shortMoney(m.net_amount), m.direction_unknown_count
      ? `方向未知 ${int(m.direction_unknown_count)} 笔` : '流入 - 流出'),
    metric('账户数', int(m.account_count), `人员 ${int(m.person_count)} 人`),
    metric('涉案主体', int(m.subject_count), '主体库'),
    metric('时间跨度', `${m.days} 天`, `${(m.start_time || '').slice(0, 10)} ~ ${(m.end_time || '').slice(0, 10)}`));
}

function renderSubjects(wb, ctx) {
  const card = h('div', { class: 'card' });
  card.appendChild(h('div', { class: 'card-head' },
    h('h3', {}, '涉案主体'),
    h('span', { class: 'page-sub' }, `共 ${int(wb.subject_total)} 个`),
    h('div', { class: 'spacer' }),
    h('button', { class: 'btn sm', onclick: () => ctx.navigate('subjects') }, '管理主体')));
  const body = h('div', { class: 'card-body' });
  if (!wb.subjects || !wb.subjects.length) {
    body.appendChild(h('div', { class: 'empty-state', style: { padding: '26px 10px' } },
      h('div', { class: 'title' }, '尚未建立涉案主体'),
      h('div', { class: 'desc' }, '在「涉案主体」中登记嫌疑人、受害人、中间人、商户，并关联其银行卡与微信帐号，分析和资金流图即可按角色标注。'),
      h('button', { class: 'btn primary', onclick: () => ctx.navigate('subjects') }, '去建立主体库')));
  } else {
    body.appendChild(h('div', { class: 'bar-list', style: { marginBottom: '12px' } },
      barList((wb.subject_roles || []).map((r) => ({ label: r.label, count: r.count })),
        { valueKey: 'count', labelKey: 'label', max: 7, unit: '人' })));
    const list = h('div', { style: { display: 'flex', flexDirection: 'column', gap: '6px' } });
    wb.subjects.forEach((s) => {
      list.appendChild(h('div', {
        style: { display: 'flex', alignItems: 'center', gap: '8px', padding: '7px 10px', border: '1px solid #e9eef6', borderRadius: '8px', cursor: 'pointer' },
        onclick: () => ctx.navigate('subjects'),
      },
        h('div', { style: { flex: '1', minWidth: '0' } },
          h('div', { style: { fontWeight: '600', fontSize: '13px' } }, s.name),
          h('div', { class: 'page-sub', style: { fontSize: '11px' } },
            `${s.kind_label} · ${int(s.account_count)} 个关联账户${s.phone ? ' · ' + s.phone : ''}`)),
        pill(s.role_label, ROLE_PILL_CLASS[s.role] || '')));
    });
    body.appendChild(list);
  }
  card.appendChild(body);
  return card;
}

function renderBatches(wb, ctx, onReload) {
  const card = h('div', { class: 'card' });
  card.appendChild(h('div', { class: 'card-head' },
    h('h3', {}, '数据与调证'),
    h('span', { class: 'page-sub' }, `${wb.batches.length} 个批次`),
    h('div', { class: 'spacer' }),
    h('button', { class: 'btn sm', onclick: () => ctx.navigate('import') }, '导入数据')));
  const body = h('div', { class: 'card-body tight' });
  if (!wb.batches.length) {
    body.appendChild(h('div', { class: 'empty-state', style: { padding: '26px 10px' } },
      h('div', { class: 'title' }, '还没有导入流水'),
      h('div', { class: 'desc' }, '导入后可在此维护调证档案（来源机构、被调主体、调证文号、数据覆盖期间）。'),
      h('button', { class: 'btn primary', onclick: () => ctx.navigate('import') }, '导入数据')));
  } else {
    const wrap = h('div', { class: 'table-wrap' });
    const table = h('table', { class: 'table' });
    table.appendChild(h('thead', {}, h('tr', {},
      ['文件', '来源 / 被调主体', '覆盖期间', '成功 / 失败', '状态', ''].map((t) => h('th', {}, t)))));
    const tbody = h('tbody');
    wb.batches.forEach((b) => {
      const statusText = b.status === 'done' ? '完成' : (b.status === 'partial' ? '部分成功' : (b.status === 'empty' ? '无数据' : '失败'));
      tbody.appendChild(h('tr', {},
        h('td', {}, h('div', {}, b.filename), h('div', { class: 'page-sub', style: { fontSize: '11px' } }, b.sheet_name || '')),
        h('td', {}, h('div', {}, b.source_org || '—'), h('div', { class: 'page-sub', style: { fontSize: '11px' } }, b.subject || '')),
        h('td', {}, b.period_start || b.period_end
          ? `${b.period_start || '?'} ~ ${b.period_end || '?'}` : '—'),
        h('td', { class: 'num' }, `${int(b.imported_rows)} / ${int(b.failed_rows)}`),
        h('td', {}, pill(statusText, b.status === 'done' ? 'green' : (b.status === 'failed' ? 'red' : 'amber'))),
        h('td', {}, h('button', {
          class: 'btn sm',
          onclick: () => openBatchMetaModal(b, () => onReload()),
        }, '调证档案'))));
    });
    table.appendChild(tbody);
    wrap.appendChild(table);
    body.appendChild(wrap);
  }
  card.appendChild(body);
  return card;
}

function renderActivity(wb, ctx, onReload) {
  const card = h('div', { class: 'card' });
  card.appendChild(h('div', { class: 'card-head' },
    h('h3', {}, '最近动态'),
    h('div', { class: 'spacer' }),
    h('button', { class: 'btn sm', onclick: () => onReload() }, '刷新')));
  const body = h('div', { class: 'card-body' });
  const f = wb.flags || {};
  const flagBits = [];
  if (f.suspicious) flagBits.push(`可疑 ${f.suspicious}`);
  if (f.key) flagBits.push(`重点 ${f.key}`);
  if (f.verified) flagBits.push(`已核实 ${f.verified}`);
  body.appendChild(h('div', { style: { display: 'flex', gap: '8px', flexWrap: 'wrap', marginBottom: '12px' } },
    h('span', { class: 'page-sub' }, '流水标记：'),
    flagBits.length ? flagBits.map((t) => pill(t, '')) : h('span', { class: 'page-sub' }, '暂无')),
  );
  if (!wb.logs.length) {
    body.appendChild(h('div', { class: 'page-sub' }, '暂无操作记录'));
  } else {
    const list = h('div', { style: { display: 'flex', flexDirection: 'column', gap: '8px', maxHeight: '260px', overflow: 'auto' } });
    wb.logs.forEach((log) => {
      list.appendChild(h('div', { style: { display: 'flex', gap: '10px', fontSize: '12.5px' } },
        h('span', { class: 'page-sub mono', style: { flex: '0 0 132px', fontSize: '11px' } }, (log.created_at || '').slice(5, 16)),
        h('span', { style: { fontWeight: '600', flex: '0 0 84px' } }, log.action),
        h('span', { style: { color: '#4b5c74', flex: '1' } }, log.detail || '')));
    });
    body.appendChild(list);
  }
  card.appendChild(body);
  return card;
}

function renderQuickActions(ctx) {
  const card = h('div', { class: 'card' });
  card.appendChild(h('div', { class: 'card-head' }, h('h3', {}, '快捷操作')));
  card.appendChild(h('div', { class: 'card-body', style: { display: 'flex', flexDirection: 'column', gap: '8px' } },
    h('button', { class: 'btn', onclick: () => ctx.navigate('import') }, '导入流水 / 维护调证档案'),
    h('button', { class: 'btn', onclick: () => ctx.navigate('flows') }, '流水查询与标注'),
    h('button', { class: 'btn', onclick: () => ctx.navigate('graph') }, '资金流图'),
    h('button', { class: 'btn', onclick: () => ctx.navigate('analysis') }, '可疑特征分析'),
    h('button', { class: 'btn', onclick: () => ctx.navigate('reports') }, '生成分析报告')));
  return card;
}

function render(root, ctx) {
  root.innerHTML = '';
  if (!ctx.caseId) { noCase(root, ctx); return; }
  root.appendChild(pageHead('案件工作台', ctx.caseItem?.name || '',
    [h('button', { class: 'btn', onclick: () => ctx.navigate('cases') }, '案件列表')]));

  const box = h('div', {});
  root.appendChild(box);

  async function load() {
    box.innerHTML = '<div class="card"><div class="card-body page-sub">加载中…</div></div>';
    let wb;
    try {
      wb = await api.workbench(ctx.caseId);
    } catch (err) {
      box.innerHTML = '';
      box.appendChild(h('div', { class: 'warn-box' }, '加载失败：' + err.message));
      return;
    }
    box.innerHTML = '';
    box.appendChild(renderCaseCard(ctx, wb, load));
    box.appendChild(h('div', { style: { height: '14px' } }));
    box.appendChild(renderMetrics(wb));
    box.appendChild(h('div', { style: { height: '14px' } }));
    box.appendChild(h('div', { class: 'chart-row' },
      h('div', { class: 'card' },
        h('div', { class: 'card-head' }, h('h3', {}, '资金流水趋势（按日）'),
          h('div', { class: 'spacer' }),
          h('button', { class: 'btn sm ghost', onclick: () => ctx.navigate('analysis') }, '更多分析')),
        h('div', { class: 'card-body' }, trendChart(wb.daily))),
      renderSubjects(wb, ctx)));
    box.appendChild(h('div', { style: { height: '14px' } }));
    box.appendChild(h('div', { class: 'chart-row' },
      renderBatches(wb, ctx, load),
      renderActivity(wb, ctx, load)));
    box.appendChild(h('div', { style: { height: '14px' } }));
    box.appendChild(renderQuickActions(ctx));
  }
  load();
}

export default { title: '案件工作台', render };
