/* 跨页面共享：账户抽屉、空状态、页面头 */
import { api } from '../api.js';
import { h, money, shortMoney, int, toast, pill, timeText, modal, debounce, select, field } from '../ui.js';
import { barList } from '../charts.js';

export function pageHead(title, subtitle, actions = []) {
  return h('div', { class: 'page-head' },
    h('h1', { class: 'page-title' }, title),
    subtitle ? h('span', { class: 'page-sub' }, subtitle) : null,
    h('div', { class: 'spacer' }),
    ...actions);
}

export function noCase(root, ctx) {
  root.appendChild(h('div', { class: 'card' },
    h('div', { class: 'empty-state' },
      h('div', { class: 'icon' }, '▤'),
      h('div', { class: 'title' }, '请先选择或新建案件'),
      h('div', { class: 'desc' }, '所有流水与分析都归属于具体案件。选择案件后可导入流水、查看资金图与可疑特征。'),
      h('div', { style: { display: 'flex', gap: '10px' } },
        h('button', { class: 'btn primary', onclick: () => ctx.navigate('cases') }, '前往案件管理'),
        h('button', { class: 'btn', onclick: () => ctx.navigate('import') }, '导入数据')))));
  return true;
}

export function setSeed(seed, seedType = 'account') {
  try {
    sessionStorage.setItem('fund.seed', JSON.stringify({ seed, seedType }));
  } catch (err) { /* ignore */ }
}

export function takeSeed() {
  try {
    const raw = sessionStorage.getItem('fund.seed');
    sessionStorage.removeItem('fund.seed');
    return raw ? JSON.parse(raw) : null;
  } catch (err) {
    return null;
  }
}

export function closeDrawer() {
  document.querySelectorAll('.drawer, .drawer-mask').forEach((el) => el.remove());
}

export function openDrawer({ title, subtitle, body, actions = [] }) {
  closeDrawer();
  const drawer = h('div', { class: 'drawer' },
    h('div', { class: 'drawer-head' },
      h('div', {},
        h('div', { style: { fontWeight: '600', fontSize: '14px' } }, title),
        subtitle ? h('div', { class: 'page-sub', style: { fontSize: '11.5px' } }, subtitle) : null),
      h('div', { class: 'spacer' }),
      h('button', { class: 'btn sm ghost', onclick: closeDrawer }, '✕')),
    h('div', { class: 'drawer-body' }, body),
    actions.length ? h('div', { class: 'modal-foot' }, actions) : null);
  const mask = h('div', { class: 'drawer-mask', onclick: closeDrawer });
  document.body.appendChild(mask);
  document.body.appendChild(drawer);
  return drawer;
}

export async function openAccountDrawer(ctx, account, name = '') {
  const drawer = openDrawer({
    title: name || account,
    subtitle: account,
    body: h('div', { class: 'page-sub' }, '正在加载账户信息…'),
  });
  try {
    const profile = await api.account({ case_id: ctx.caseId, account });
    const body = drawer.querySelector('.drawer-body');
    body.innerHTML = '';
    body.appendChild(h('div', { class: 'metrics', style: { gridTemplateColumns: '1fr 1fr', marginBottom: '14px' } },
      h('div', { class: 'metric' }, h('div', { class: 'label' }, '流入'), h('div', { class: 'value', style: { color: '#16a34a', fontSize: '16px' } }, shortMoney(profile.in_amount)),
        h('div', { class: 'hint' }, `${int(profile.in_count)} 笔`)),
      h('div', { class: 'metric' }, h('div', { class: 'label' }, '流出'), h('div', { class: 'value', style: { color: '#d97706', fontSize: '16px' } }, shortMoney(profile.out_amount)),
        h('div', { class: 'hint' }, `${int(profile.out_count)} 笔`)),
      h('div', { class: 'metric' }, h('div', { class: 'label' }, '净额'), h('div', { class: 'value', style: { fontSize: '16px' } }, shortMoney(profile.net_amount))),
      h('div', { class: 'metric' }, h('div', { class: 'label' }, '交易区间'),
        h('div', { class: 'value', style: { fontSize: '11px', marginTop: '8px' } },
          `${timeText(profile.first_time, false)} ~ ${timeText(profile.last_time, false)}`))));

    body.appendChild(h('div', { class: 'result-title' }, '主要上游（谁给这个账户打钱）'));
    body.appendChild(barList(profile.top_payers.map((x) => ({
      label: `${x.name || x.account}`, amount: x.amount,
    })), { max: 6 }));

    body.appendChild(h('div', { class: 'result-title', style: { marginTop: '16px' } }, '主要下游（这个账户把钱打给谁）'));
    body.appendChild(barList(profile.top_payees.map((x) => ({
      label: `${x.name || x.account}`, amount: x.amount,
    })), { max: 6, color: 'linear-gradient(90deg,#f59e0b,#fbbf24)' }));

    const actions = drawer.querySelector('.modal-foot');
    if (actions) {
      actions.innerHTML = '';
      actions.appendChild(h('button', {
        class: 'btn sm',
        onclick: () => { closeDrawer(); setSeed(account, 'account'); ctx.navigate('graph'); },
      }, '以此为中心画资金图'));
      actions.appendChild(h('button', {
        class: 'btn sm primary',
        onclick: () => { closeDrawer(); setSeed(account, 'account'); ctx.navigate('analysis'); },
      }, '对该账户做分析'));
      actions.appendChild(h('button', {
        class: 'btn sm',
        onclick: () => { closeDrawer(); ctx.navigate('flows', `account=${encodeURIComponent(account)}`); },
      }, '查看流水'));
    }
  } catch (err) {
    drawer.querySelector('.drawer-body').textContent = '加载失败：' + err.message;
    toast(err.message, 'error');
  }
  return drawer;
}

export const ROLE_PILL_CLASS = {
  suspect: 'red', victim: 'blue', middle: 'amber', merchant: 'purple',
  witness: '', whitelist: 'green', other: '',
};

export function pickEntityModal(ctx, { onPick, title = '选择分析对象' } = {}) {
  const search = h('input', { class: 'input', placeholder: '输入账号或姓名筛选', style: { flex: '1' } });
  const seg = h('div', { class: 'seg' });
  const listBox = h('div', { style: { marginTop: '10px', maxHeight: '46vh', overflow: 'auto' } });
  let mode = 'subject';
  let activeQuery = '';

  const btnSubject = h('button', { class: mode === 'subject' ? 'active' : '', onclick: () => switchMode('subject') }, '案件主体');
  const btnAll = h('button', { class: mode === 'all' ? 'active' : '', onclick: () => switchMode('all') }, '全部账户');
  seg.append(btnSubject, btnAll);

  const dialog = modal({
    title,
    wide: true,
    body: h('div', {},
      h('div', { style: { display: 'flex', gap: '10px', alignItems: 'center' } }, seg, search),
      listBox),
  });

  function switchMode(next) {
    mode = next;
    btnSubject.classList.toggle('active', mode === 'subject');
    btnAll.classList.toggle('active', mode === 'all');
    load(activeQuery);
  }

  function renderList(items, emptyText) {
    listBox.innerHTML = '';
    if (!items.length) {
      listBox.appendChild(h('div', { class: 'page-sub', style: { padding: '16px 0' } }, emptyText || '没有匹配的账户'));
      return;
    }
    items.forEach((item) => {
      const subtitle = [item.account];
      if (item.channel_label) subtitle.push(item.channel_label);
      const left = h('div', { style: { flex: '1', minWidth: '0' } },
        h('div', { style: { fontWeight: '600', fontSize: '13px', display: 'flex', gap: '6px', alignItems: 'center' } },
          item.name || item.account,
          item.role_label ? pill(item.role_label, ROLE_PILL_CLASS[item.role] || '') : null),
        h('div', { class: 'mono', style: { fontSize: '11px', color: '#7d8ba1' } }, subtitle.join(' · ')));
      const right = h('div', { style: { textAlign: 'right', fontSize: '11px', color: '#7d8ba1' } },
        item.amount !== undefined && item.amount !== null
          ? h('div', {}, shortMoney(item.amount) + ' 元')
          : null,
        item.count !== undefined && item.count !== null
          ? h('div', {}, int(item.count) + ' 笔')
          : null);
      const row = h('div', {
        style: {
          display: 'flex', alignItems: 'center', gap: '10px', padding: '8px 10px',
          border: '1px solid #e9eef6', borderRadius: '8px', marginBottom: '6px', cursor: 'pointer',
        },
        onmouseenter: (event) => { event.currentTarget.style.background = '#f7faff'; },
        onmouseleave: (event) => { event.currentTarget.style.background = ''; },
        onclick: () => { dialog.close(); onPick(item.account, item.name); },
      }, left, right);
      listBox.appendChild(row);
    });
  }

  async function load(q = '') {
    activeQuery = q;
    try {
      if (mode === 'subject') {
        const res = await api.subjects({ case_id: ctx.caseId, q });
        const rows = [];
        (res.items || []).forEach((subject) => {
          (subject.accounts || []).forEach((acc) => {
            rows.push({
              account: acc.account, name: subject.name, role: subject.role,
              role_label: subject.role_label, channel_label: acc.channel_label,
            });
          });
        });
        if (!rows.length) {
          if ((res.total || 0) === 0 && !q) {
            // 还没有主体库时自动切到全部账户
            mode = 'all';
            btnSubject.classList.remove('active');
            btnAll.classList.add('active');
            return load(q);
          }
          renderList([], '主体库中没有匹配的账户，可切换到「全部账户」');
          return;
        }
        renderList(rows);
        return;
      }
      const res = await api.ranking({ case_id: ctx.caseId, sort: 'amount', limit: 80 });
      let items = res.items || [];
      if (q) items = items.filter((x) => (x.account + (x.name || '')).includes(q));
      renderList(items.map((x) => ({
        account: x.account, name: x.name, amount: x.total_amount, count: x.count,
      })));
    } catch (err) {
      listBox.textContent = err.message;
    }
  }

  search.addEventListener('input', debounce(() => load(search.value.trim()), 160));
  load();
  setTimeout(() => search.focus(), 30);
}

export function openBatchMetaModal(batch, onSaved) {
  const filename = h('input', { class: 'input', value: batch.filename || '' });
  const sourceOrg = h('input', { class: 'input', value: batch.source_org || '', placeholder: '如：工商银行 / 财付通支付科技有限公司' });
  const subject = h('input', { class: 'input', value: batch.subject || '', placeholder: '被调主体（人 / 单位）' });
  const certNo = h('input', { class: 'input', value: batch.cert_no || '', placeholder: '调证文号 / 通知书编号' });
  const certDate = h('input', { class: 'input', type: 'date', value: batch.cert_date || '' });
  const periodStart = h('input', { class: 'input', type: 'date', value: batch.period_start || '' });
  const periodEnd = h('input', { class: 'input', type: 'date', value: batch.period_end || '' });
  const completeness = select(['', '完整', '部分', '待确认'].map((v) => ({ value: v, label: v || '（未填写）' })), batch.completeness || '');
  const note = h('textarea', { class: 'input', rows: 2, placeholder: '调证说明 / 备注' });
  note.value = batch.note || '';

  const dialog = modal({
    title: '批次调证档案',
    wide: true,
    body: h('div', { class: 'form-grid' },
      h('div', { class: 'full' }, field('文件名 / 批次名称', filename)),
      field('来源机构', sourceOrg),
      field('被调主体', subject),
      field('调证文号', certNo),
      field('调证日期', certDate),
      field('数据覆盖起始', periodStart),
      field('数据覆盖截止', periodEnd),
      field('数据完整性', completeness),
      field('备注', note)),
    footer: [
      h('button', { class: 'btn', onclick: () => dialog.close() }, '取消'),
      h('button', {
        class: 'btn primary',
        onclick: async (event) => {
          event.target.disabled = true;
          try {
            const res = await api.updateBatch(batch.id, {
              filename: filename.value.trim(),
              source_org: sourceOrg.value.trim(),
              subject: subject.value.trim(),
              cert_no: certNo.value.trim(),
              cert_date: certDate.value,
              period_start: periodStart.value,
              period_end: periodEnd.value,
              completeness: completeness.value,
              note: note.value.trim(),
            });
            dialog.close();
            toast('调证档案已保存', 'success');
            onSaved && onSaved(res.item);
          } catch (err) {
            toast(err.message, 'error');
            event.target.disabled = false;
          }
        },
      }, '保存'),
    ],
  });
}

export function openFlowDrawer(flow, ctx, onChanged) {
  const rows = [
    ['交易时间', flow.tx_time],
    ['金额(元)', money(flow.amount)],
    ['进出方向', flow.direction || '-'],
    ['交易流水号', flow.serial_no || '-'],
    ['支付订单号', flow.order_no || '-'],
    ['付款人', flow.payer_name || '-'],
    ['付款账号', flow.payer_account || '-'],
    ['付款银行卡号', flow.payer_card || '-'],
    ['付款银行', flow.payer_bank || '-'],
    ['收款人', flow.payee_name || '-'],
    ['收款账号', flow.payee_account || '-'],
    ['收款银行卡号', flow.payee_card || '-'],
    ['收款银行', flow.payee_bank || '-'],
    ['业务标注', flow.summary || '-'],
    ['借贷标志', flow.dc_flag || '-'],
    ['交易类型', flow.channel || '-'],
    ['支付类型', flow.payment_type || '-'],
    ['交易结果', flow.trade_result || '-'],
    ['商户名称', flow.merchant_name || '-'],
    ['商户号', flow.merchant_no || '-'],
    ['本方账号', flow.self_account || '-'],
    ['本方户名', flow.self_name || '-'],
    ['本方开户行', flow.self_bank || '-'],
    ['现金标志', flow.cash_flag || '-'],
    ['数据来源', flow.source_type || '-'],
    ['余额', flow.balance != null ? money(flow.balance) : '-'],
    ['备注', flow.remark || '-'],
  ];
  const dl = h('dl', { class: 'kv' });
  rows.forEach(([key, value]) => {
    dl.appendChild(h('dt', {}, key));
    dl.appendChild(h('dd', {}, String(value)));
  });

  // 扩展字段：未映射的列原样保存在 extra_json
  let extra = null;
  if (flow.extra_json) {
    try { extra = JSON.parse(flow.extra_json); } catch (err) { extra = null; }
  }
  const extraBlock = extra && Object.keys(extra).length
    ? h('div', {},
      h('div', { class: 'result-title', style: { marginTop: '16px' } }, `扩展字段（${Object.keys(extra).length}）`),
      h('dl', { class: 'kv' }, Object.entries(extra).map(([key, value]) => [
        h('dt', {}, key), h('dd', {}, String(value)),
      ])))
    : null;

  const FLAG_LABEL = { suspicious: '可疑', key: '重点', verified: '已核实' };
  const FLAG_PILL = { suspicious: 'red', key: 'amber', verified: 'green' };

  async function updateFlow(patch) {
    try {
      await api.annotateFlows({ case_id: ctx.caseId, ids: [flow.id], ...patch });
      Object.assign(flow, patch);
      closeDrawer();
      if (onChanged) onChanged();
      openFlowDrawer(flow, ctx, onChanged);
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  function editNote() {
    const input = h('textarea', { class: 'input', rows: 3, placeholder: '填写办案备注（可留空清除）' });
    input.value = flow.note || '';
    const dialog = modal({
      title: '办案备注',
      body: input,
      footer: [
        h('button', { class: 'btn', onclick: () => dialog.close() }, '取消'),
        h('button', {
          class: 'btn primary',
          onclick: () => { dialog.close(); updateFlow({ note: input.value.trim() }); },
        }, '保存'),
      ],
    });
    setTimeout(() => input.focus(), 30);
  }

  const annotateBar = h('div', { style: { marginTop: '16px' } },
    h('div', { class: 'result-title' }, '办案标注'),
    h('div', { style: { display: 'flex', gap: '8px', flexWrap: 'wrap', alignItems: 'center', marginBottom: '8px' } },
      h('span', { class: 'page-sub' }, '标记：'),
      flow.flag ? pill(FLAG_LABEL[flow.flag] || flow.flag, FLAG_PILL[flow.flag] || '') : h('span', { class: 'page-sub' }, '无'),
      flow.excluded ? pill('已排除分析', 'amber') : h('span', { class: 'page-sub' }, '参与分析')),
    h('div', { style: { display: 'flex', gap: '6px', flexWrap: 'wrap' } },
      ...Object.entries(FLAG_LABEL).map(([key, label]) => h('button', {
        class: `btn sm${flow.flag === key ? ' primary' : ''}`,
        onclick: () => updateFlow({ flag: flow.flag === key ? '' : key }),
      }, label)),
      h('button', {
        class: 'btn sm',
        onclick: () => updateFlow({ excluded: !flow.excluded }),
      }, flow.excluded ? '恢复分析' : '排除分析'),
      h('button', { class: 'btn sm', onclick: editNote }, flow.note ? '修改备注' : '添加备注')),
    flow.note ? h('div', { class: 'hint-box', style: { marginTop: '8px' } }, '备注：' + flow.note) : null);

  openDrawer({
    title: `流水明细 #${flow.id}`,
    subtitle: `${money(flow.amount)} 元 · ${flow.tx_time}`,
    body: h('div', {},
      annotateBar,
      h('div', { style: { height: '12px' } }),
      dl,
      extraBlock,
      h('div', { style: { display: 'flex', gap: '8px', marginTop: '16px' } },
        flow.payer_account ? h('button', {
          class: 'btn sm',
          onclick: () => { closeDrawer(); openAccountDrawer(ctx, flow.payer_account, flow.payer_name); },
        }, '付款账户画像') : null,
        flow.payee_account ? h('button', {
          class: 'btn sm',
          onclick: () => { closeDrawer(); openAccountDrawer(ctx, flow.payee_account, flow.payee_name); },
        }, '收款账户画像') : null)),
  });
}

/* ---------------- 涉案主体：图中心选择 / 主体抽屉 ---------------- */
export function setSubjectSeed(subjectId, name) {
  try { sessionStorage.setItem('fund.graphSubject', JSON.stringify({ subjectId, name })); } catch (err) { /* ignore */ }
}

export function takeSubjectSeed() {
  try {
    const raw = sessionStorage.getItem('fund.graphSubject');
    sessionStorage.removeItem('fund.graphSubject');
    return raw ? JSON.parse(raw) : null;
  } catch (err) {
    return null;
  }
}

export function pickSubjectModal(ctx, { onPick } = {}) {
  const search = h('input', { class: 'input', placeholder: '按姓名 / 证件号 / 手机号筛选', style: { flex: '1' } });
  const listBox = h('div', { style: { marginTop: '10px', maxHeight: '46vh', overflow: 'auto' } });
  const dialog = modal({ title: '选择涉案主体', wide: true, body: h('div', {}, search, listBox) });

  async function load(q = '') {
    try {
      const res = await api.subjects({ case_id: ctx.caseId, q });
      listBox.innerHTML = '';
      if (!res.items.length) {
        listBox.appendChild(h('div', { class: 'page-sub', style: { padding: '16px 0' } }, '主体库中没有匹配的主体'));
        return;
      }
      res.items.forEach((s) => {
        listBox.appendChild(h('div', {
          style: {
            display: 'flex', alignItems: 'center', gap: '10px', padding: '8px 10px',
            border: '1px solid #e9eef6', borderRadius: '8px', marginBottom: '6px', cursor: 'pointer',
          },
          onmouseenter: (event) => { event.currentTarget.style.background = '#f7faff'; },
          onmouseleave: (event) => { event.currentTarget.style.background = ''; },
          onclick: () => { dialog.close(); onPick(s); },
        },
          h('div', { style: { flex: '1', minWidth: '0' } },
            h('div', { style: { fontWeight: '600', fontSize: '13px', display: 'flex', gap: '6px', alignItems: 'center' } },
              s.name, pill(s.role_label, ROLE_PILL_CLASS[s.role] || '')),
            h('div', { class: 'page-sub', style: { fontSize: '11px' } },
              `${s.kind_label} · ${s.account_count} 个关联账户${s.phone ? ' · ' + s.phone : ''}`))));
      });
    } catch (err) {
      listBox.textContent = err.message;
    }
  }

  search.addEventListener('input', debounce(() => load(search.value.trim()), 160));
  load();
  setTimeout(() => search.focus(), 30);
}

export async function openSubjectDrawer(ctx, subject) {
  const drawer = openDrawer({
    title: subject.name || '涉案主体',
    subtitle: [subject.role_label, subject.kind_label].filter(Boolean).join(' · '),
    body: h('div', { class: 'page-sub' }, '正在加载主体信息…'),
  });
  try {
    const res = await api.subject(subject.subject_id || subject.id);
    const s = res.item;
    const body = drawer.querySelector('.drawer-body');
    body.innerHTML = '';
    const info = [h('dt', {}, '角色'), h('dd', {}, s.role_label || '-')];
    if (s.id_no) info.push(h('dt', {}, '证件号'), h('dd', {}, s.id_no));
    if (s.phone) info.push(h('dt', {}, '手机号'), h('dd', {}, s.phone));
    if (s.remark) info.push(h('dt', {}, '备注'), h('dd', {}, s.remark));
    body.appendChild(h('dl', { class: 'kv' }, info));

    body.appendChild(h('div', { class: 'result-title', style: { marginTop: '14px' } },
      `关联账户（${s.account_count}）`));
    const list = h('div', { class: 'path-list' });
    (s.accounts || []).forEach((acc) => {
      list.appendChild(h('div', {
        class: 'path-item', style: { cursor: 'pointer' },
        onclick: () => { closeDrawer(); openAccountDrawer(ctx, acc.account, s.name); },
      },
        h('div', { class: 'mono', style: { fontSize: '12.5px' } }, acc.account),
        h('div', { class: 'meta' },
          [acc.channel_label, acc.bank, acc.label].filter(Boolean).join(' · ') || acc.channel)));
    });
    body.appendChild(list);

    const actions = drawer.querySelector('.modal-foot');
    if (actions) {
      actions.innerHTML = '';
      actions.appendChild(h('button', {
        class: 'btn sm primary',
        onclick: () => { closeDrawer(); setSubjectSeed(s.id, s.name); ctx.navigate('graph'); },
      }, '以此主体为中心画图'));
      actions.appendChild(h('button', {
        class: 'btn sm',
        onclick: () => { closeDrawer(); ctx.navigate('subjects'); },
      }, '管理主体'));
    }
  } catch (err) {
    drawer.querySelector('.drawer-body').textContent = '加载失败：' + err.message;
    toast(err.message, 'error');
  }
  return drawer;
}
