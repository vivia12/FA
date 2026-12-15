/* 涉案主体库：人员/单位 + 关联账户 */
import { api } from '../api.js';
import {
  h, toast, modal, dataTable, field, select, money, shortMoney, int, pill, confirmDialog,
} from '../ui.js';
import { pageHead, noCase, ROLE_PILL_CLASS } from './shared.js';

const ROLES = [
  ['suspect', '嫌疑人'], ['victim', '受害人'], ['middle', '中间人'], ['merchant', '商户'],
  ['witness', '证人'], ['whitelist', '白名单'], ['other', '其他'],
];
const KINDS = [['person', '人员'], ['company', '单位']];
const CHANNELS = [['bank', '银行卡'], ['wechat', '微信'], ['alipay', '支付宝'], ['other', '其他']];
const CHANNEL_LABEL = Object.fromEntries(CHANNELS);

function roleSelect(value = 'other') {
  return select(ROLES.map(([v, l]) => ({ value: v, label: l })), value);
}
function kindSelect(value = 'person') {
  return select(KINDS.map(([v, l]) => ({ value: v, label: l })), value);
}
function channelSelect(value = 'bank') {
  return select(CHANNELS.map(([v, l]) => ({ value: v, label: l })), value);
}

function accountRow(acc, onRemove) {
  return h('div', {
    style: {
      display: 'flex', alignItems: 'center', gap: '8px', padding: '7px 10px',
      border: '1px solid #e9eef6', borderRadius: '8px',
    },
  },
    h('div', { style: { flex: '1', minWidth: '0' } },
      h('div', { class: 'mono', style: { fontSize: '12.5px' } }, acc.account),
      h('div', { class: 'page-sub', style: { fontSize: '11px' } },
        [acc.channel_label, acc.bank, acc.label].filter(Boolean).join(' · ') || acc.channel)),
    acc.note ? h('span', { class: 'page-sub', style: { fontSize: '11px' } }, acc.note) : null,
    onRemove ? h('button', { class: 'btn sm danger', onclick: onRemove }, '移除') : null);
}

function subjectDialog(ctx, subject, onSaved) {
  const editing = !!subject;
  const name = h('input', { class: 'input', value: subject?.name || '', placeholder: '姓名 / 单位名称', maxlength: 64 });
  const kind = kindSelect(subject?.kind || 'person');
  const role = roleSelect(subject?.role || 'other');
  const idNo = h('input', { class: 'input', value: subject?.id_no || '', placeholder: '身份证号 / 统一社会信用代码' });

  const phone = h('input', { class: 'input', value: subject?.phone || '' });
  const remark = h('textarea', { class: 'input', rows: 2 });
  remark.value = subject?.remark || '';

  // 新建时可直接添加账户；编辑时用「账户」按钮管理
  const newAccounts = [];
  const accountsBox = h('div', { style: { display: 'flex', flexDirection: 'column', gap: '6px' } });
  const accInput = h('input', { class: 'input', placeholder: '银行卡号 / 微信号 / 支付宝账号', style: { flex: '1' } });
  const accChannel = channelSelect('bank');
  const accBank = h('input', { class: 'input', placeholder: '开户行（可选）', style: { width: '150px' } });

  function renderNewAccounts() {
    accountsBox.innerHTML = '';
    if (!newAccounts.length) {
      accountsBox.appendChild(h('div', { class: 'page-sub', style: { fontSize: '12px' } }, '尚未添加账户'));
      return;
    }
    newAccounts.forEach((item, index) => {
      accountsBox.appendChild(accountRow(
        { ...item, channel_label: CHANNEL_LABEL[item.channel] || item.channel },
        () => { newAccounts.splice(index, 1); renderNewAccounts(); }));
    });
  }

  const addAccountBtn = h('button', {
    class: 'btn sm',
    onclick: () => {
      const account = accInput.value.trim();
      if (!account) { toast('请输入账号', 'error'); return; }
      if (newAccounts.some((a) => a.account === account)) { toast('该账号已添加', 'error'); return; }
      newAccounts.push({ account, channel: accChannel.value, bank: accBank.value.trim() });
      accInput.value = '';
      accBank.value = '';
      renderNewAccounts();
    },
  }, '添加');

  const body = h('div', { class: 'form-grid' },
    h('div', { class: 'full' }, field('名称', name, { required: true })),
    field('类型', kind),
    field('角色', role),
    field('证件号', idNo),
    field('手机号', phone),
    h('div', { class: 'full' }, field('备注', remark)));

  if (!editing) {
    body.appendChild(h('div', { class: 'full' },
      h('div', { class: 'result-title', style: { marginTop: '4px' } }, '关联账户（可稍后补充）'),
      h('div', { style: { display: 'flex', gap: '6px', marginBottom: '8px', flexWrap: 'wrap' } },
        accInput, accChannel, accBank, addAccountBtn),
      accountsBox));
    renderNewAccounts();
  } else {
    body.appendChild(h('div', { class: 'full', style: { marginTop: '4px' } },
      h('div', { class: 'hint-box' }, '账户在本主体的「账户」按钮中维护。')));
  }

  const dialog = modal({
    title: editing ? '编辑主体' : '新增主体',
    wide: true,
    body,
    footer: [
      h('button', { class: 'btn', onclick: () => dialog.close() }, '取消'),
      h('button', {
        class: 'btn primary',
        onclick: async (event) => {
          if (!name.value.trim()) { toast('请填写名称', 'error'); name.focus(); return; }
          event.target.disabled = true;
          const payload = {
            name: name.value.trim(), kind: kind.value, role: role.value,
            id_no: idNo.value.trim(), phone: phone.value.trim(), remark: remark.value.trim(),
          };
          try {
            if (editing) {
              await api.updateSubject(subject.id, payload);
              toast('主体已更新', 'success');
            } else {
              await api.createSubject({ ...payload, case_id: ctx.caseId, accounts: newAccounts });
              toast('主体已创建', 'success');
            }
            dialog.close();
            onSaved && onSaved();
          } catch (err) {
            toast(err.message, 'error');
            event.target.disabled = false;
          }
        },
      }, '保存'),
    ],
  });
  setTimeout(() => name.focus(), 30);
}

function accountsDialog(ctx, subject, onSaved) {
  const box = h('div', { style: { display: 'flex', flexDirection: 'column', gap: '6px', marginBottom: '12px' } });
  const accInput = h('input', { class: 'input', placeholder: '账号', style: { flex: '1' } });
  const accChannel = channelSelect('bank');
  const accBank = h('input', { class: 'input', placeholder: '开户行（可选）', style: { width: '140px' } });
  const accLabel = h('input', { class: 'input', placeholder: '标签（可选）', style: { width: '120px' } });
  const dialog = modal({ title: `关联账户 · ${subject.name}`, wide: true, body: h('div', {}), footer: [] });

  async function reload() {
    try {
      const res = await api.subjects({ case_id: ctx.caseId, q: subject.name });
      const current = (res.items || []).find((x) => x.id === subject.id);
      const accounts = current?.accounts || [];
      box.innerHTML = '';
      if (!accounts.length) {
        box.appendChild(h('div', { class: 'page-sub' }, '还没有关联账户'));
      }
      accounts.forEach((acc) => {
        box.appendChild(accountRow(acc, async () => {
          const ok = await confirmDialog(`确定移除账户 ${acc.account}？`, { danger: true });
          if (!ok) return;
          try {
            await api.deleteSubjectAccount(acc.id);
            toast('账户已移除', 'success');
            reload();
            onSaved && onSaved();
          } catch (err) { toast(err.message, 'error'); }
        }));
      });
    } catch (err) {
      box.textContent = err.message;
    }
  }

  dialog.element.querySelector('.modal-body').appendChild(
    h('div', {},
      box,
      h('div', { style: { display: 'flex', gap: '6px', flexWrap: 'wrap', paddingTop: '10px', borderTop: '1px solid #eef2f8' } },
        accInput, accChannel, accBank, accLabel,
        h('button', {
          class: 'btn primary',
          onclick: async () => {
            const account = accInput.value.trim();
            if (!account) { toast('请输入账号', 'error'); return; }
            try {
              await api.addSubjectAccount(subject.id, {
                account, channel: accChannel.value, bank: accBank.value.trim(), label: accLabel.value.trim(),
              });
              accInput.value = ''; accBank.value = ''; accLabel.value = '';
              toast('账户已添加', 'success');
              reload();
              onSaved && onSaved();
            } catch (err) { toast(err.message, 'error'); }
          },
        }, '添加账户'))));
  dialog.element.querySelector('.modal-foot').appendChild(
    h('button', { class: 'btn', onclick: () => dialog.close() }, '关闭'));
  reload();
}

function suggestDialog(ctx, onSaved) {
  const box = h('div', { style: { marginTop: '10px', maxHeight: '50vh', overflow: 'auto' } });
  const dialog = modal({
    title: '从流水添加涉案主体',
    wide: true,
    body: h('div', {},
      h('div', { class: 'hint-box' }, '下面是流水中出现、但尚未进入主体库的高频账户。勾选后一键创建主体（默认角色「其他」，可再修改）。'),
      box),
    footer: [],
  });
  const selected = new Set();
  let items = [];

  function renderList() {
    box.innerHTML = '';
    if (!items.length) {
      box.appendChild(h('div', { class: 'page-sub', style: { padding: '16px 0' } }, '没有可添加的账户'));
      return;
    }
    items.forEach((item) => {
      const cb = h('input', { type: 'checkbox' });
      cb.addEventListener('change', () => { if (cb.checked) selected.add(item.account); else selected.delete(item.account); });
      box.appendChild(h('label', {
        style: {
          display: 'flex', alignItems: 'center', gap: '8px', padding: '7px 10px',
          border: '1px solid #e9eef6', borderRadius: '8px', marginBottom: '6px', cursor: 'pointer',
        },
      }, cb,
        h('div', { style: { flex: '1', minWidth: '0' } },
          h('div', { style: { fontWeight: '600', fontSize: '13px' } }, item.name || item.account),
          h('div', { class: 'mono page-sub', style: { fontSize: '11px' } }, `${item.account} · ${CHANNEL_LABEL[item.channel] || item.channel}`)),
        h('div', { style: { textAlign: 'right', fontSize: '11px', color: '#7d8ba1' } },
          h('div', {}, shortMoney(item.amount) + ' 元'),
          h('div', {}, int(item.count) + ' 笔'))));
    });
  }

  const confirmBtn = h('button', {
    class: 'btn primary',
    onclick: async (event) => {
      if (!selected.size) { toast('请先勾选账户', 'error'); return; }
      event.target.disabled = true;
      try {
        const res = await api.subjectsFromFlows({ case_id: ctx.caseId, accounts: [...selected] });
        dialog.close();
        toast(`已新增 ${res.created} 个主体${res.skipped ? `，跳过 ${res.skipped} 个` : ''}`, 'success');
        onSaved && onSaved();
      } catch (err) {
        toast(err.message, 'error');
        event.target.disabled = false;
      }
    },
  }, '添加所选为主体');
  dialog.element.querySelector('.modal-foot').append(
    h('button', { class: 'btn', onclick: () => dialog.close() }, '取消'), confirmBtn);

  api.subjectSuggest(ctx.caseId, 40).then((res) => {
    items = res.items || [];
    renderList();
  }).catch((err) => { box.textContent = err.message; });
}

function render(root, ctx) {
  root.innerHTML = '';
  if (!ctx.caseId) { noCase(root, ctx); return; }
  root.appendChild(pageHead('涉案主体', `${ctx.caseItem?.name || ''} · 人员/单位与其关联账户（一人多卡）`, [
    h('button', { class: 'btn', onclick: () => suggestDialog(ctx, () => load()) }, '从流水添加'),
    h('button', { class: 'btn primary', onclick: () => subjectDialog(ctx, null, () => load()) }, '＋ 新增主体'),
  ]));

  const keyword = h('input', { class: 'input', placeholder: '名称 / 证件号 / 手机号' });
  const role = select([{ value: '', label: '全部角色' }, ...ROLES.map(([v, l]) => ({ value: v, label: l }))], '');
  const holder = h('div', { 'data-role': 'result' });
  root.appendChild(h('div', { class: 'card', style: { marginBottom: '14px' } },
    h('div', { class: 'card-body' },
      h('div', { class: 'filters' },
        h('div', { class: 'field wide' }, h('label', {}, '关键词'), keyword),
        h('div', { class: 'field' }, h('label', {}, '角色'), role),
        h('div', { class: 'actions' },
          h('button', { class: 'btn', onclick: () => { keyword.value = ''; role.value = ''; load(); } }, '重置'),
          h('button', { class: 'btn primary', onclick: () => load() }, '查询'))))));
  root.appendChild(holder);

  async function load() {
    holder.innerHTML = '<div class="card"><div class="card-body page-sub">加载中…</div></div>';
    let data;
    try {
      data = await api.subjects({ case_id: ctx.caseId, q: keyword.value.trim(), role: role.value });
    } catch (err) {
      holder.innerHTML = '';
      holder.appendChild(h('div', { class: 'warn-box' }, '加载失败：' + err.message));
      return;
    }
    holder.innerHTML = '';
    const card = h('div', { class: 'card' });
    card.appendChild(h('div', { class: 'card-head' },
      h('h3', {}, '主体列表'), h('span', { class: 'page-sub' }, `${data.total} 个主体`)));
    card.appendChild(dataTable({
      columns: [
        {
          title: '名称',
          render: (row) => h('div', {},
            h('div', { style: { fontWeight: '600' } }, row.name),
            h('div', { class: 'page-sub', style: { fontSize: '11px' } }, row.kind_label)),
        },
        {
          title: '角色',
          render: (row) => pill(row.role_label, ROLE_PILL_CLASS[row.role] || ''),
        },
        {
          title: '证件号 / 手机',
          render: (row) => h('div', {},
            h('div', { class: 'mono', style: { fontSize: '11.5px' } }, row.id_no || '—'),
            h('div', { class: 'mono page-sub', style: { fontSize: '11px' } }, row.phone || '')),
        },
        {
          title: '关联账户',
          render: (row) => h('div', { style: { display: 'flex', flexWrap: 'wrap', gap: '4px', maxWidth: '360px' } },
            ...(row.accounts || []).slice(0, 4).map((acc) => h('span', {
              class: 'pill',
              title: `${acc.account}${acc.bank ? ' · ' + acc.bank : ''}`,
            }, h('span', { class: 'mono' }, acc.account))),
            (row.accounts || []).length > 4
              ? h('span', { class: 'pill' }, `+${row.accounts.length - 4}`) : null,
            !(row.accounts || []).length ? h('span', { class: 'page-sub' }, '未关联') : null),
        },
        {
          title: '备注',
          render: (row) => row.remark ? h('span', { class: 'page-sub' }, row.remark) : '—',
        },
        {
          title: '操作',
          render: (row) => h('div', { style: { display: 'flex', gap: '6px' } },
            h('button', { class: 'btn sm', onclick: () => accountsDialog(ctx, row, () => load()) }, '账户'),
            h('button', { class: 'btn sm', onclick: () => subjectDialog(ctx, row, () => load()) }, '编辑'),
            h('button', {
              class: 'btn sm danger',
              onclick: async () => {
                const ok = await confirmDialog(`确定删除主体「${row.name}」及其关联账户？`, { danger: true });
                if (!ok) return;
                try {
                  await api.deleteSubject(row.id);
                  toast('主体已删除', 'success');
                  load();
                } catch (err) { toast(err.message, 'error'); }
              },
            }, '删除')),
        },
      ],
      rows: data.items,
      empty: '还没有登记涉案主体',
    }));
    holder.appendChild(card);
  }
  keyword.addEventListener('keydown', (event) => { if (event.key === 'Enter') load(); });
  load();
}

export default { title: '涉案主体', render };
