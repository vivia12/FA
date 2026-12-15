/* 导入数据：多文件上传 → 自动识别与列映射 → 批量入库 */
import { api } from '../api.js';
import {
  h, toast, dataTable, int, pill, timeText, modal, select, confirmDialog,
} from '../ui.js';
import { pageHead, noCase, openBatchMetaModal } from './shared.js';

const PROFILE_LABEL = { wechat: '微信/财付通流水', bank: '银行流水', generic: '通用流水' };
const PROFILE_PILL = { wechat: 'green', bank: 'blue', generic: '' };
const STATUS_TEXT = {
  uploading: '解析中…', ready: '可导入', empty: '无数据行', 'needs-mapping': '需补充映射',
  error: '失败', importing: '导入中…', done: '已导入', partial: '部分导入', failed: '导入失败',
};
const STATUS_PILL = {
  uploading: 'blue', ready: 'green', empty: 'amber', 'needs-mapping': 'amber', error: 'red',
  importing: 'blue', done: 'green', partial: 'amber', failed: 'red',
};
const FILE_ACCEPT = '.xlsx,.xlsm,.csv,.tsv,.txt';

function fmtSize(bytes) {
  const n = Number(bytes) || 0;
  if (n >= 1048576) return (n / 1048576).toFixed(1) + ' MB';
  if (n >= 1024) return (n / 1024).toFixed(0) + ' KB';
  return n + ' B';
}

function hasSide(mapping) {
  return ['payer_account', 'payee_account', 'payer_name', 'payee_name',
    'self_account', 'self_name', 'cp_account', 'cp_name'].some((k) => mapping[k] !== undefined);
}

function render(root, ctx) {
  root.innerHTML = '';
  if (!ctx.caseId) { noCase(root, ctx); return; }

  root.appendChild(pageHead('导入数据', `${ctx.caseItem?.name || ''} · 支持多文件同时导入，自动识别字段`));

  const state = { entries: [], results: [], dedupe: true, importing: false, seq: 0 };
  const filesBox = h('div', { 'data-role': 'files', style: { marginBottom: '14px' } });
  const resultBox = h('div', { 'data-role': 'results', style: { marginBottom: '14px' } });
  const historyBody = h('div', { class: 'card-body tight', 'data-role': 'history' },
    h('div', { class: 'page-sub', style: { padding: '12px' } }, '加载中…'));

  /* ---------------- 上传区 ---------------- */
  const input = h('input', {
    type: 'file', multiple: true, accept: FILE_ACCEPT, style: { display: 'none' },
    onchange: (event) => {
      const files = Array.from(event.target.files || []);
      event.target.value = '';
      if (files.length) handleFiles(files);
    },
  });
  const zone = h('div', {
    class: 'dropzone',
    onclick: () => input.click(),
    ondragover: (event) => { event.preventDefault(); zone.classList.add('over'); },
    ondragleave: () => zone.classList.remove('over'),
    ondrop: (event) => {
      event.preventDefault();
      zone.classList.remove('over');
      const files = Array.from(event.dataTransfer?.files || []);
      if (files.length) handleFiles(files);
    },
  },
    h('div', { class: 'big' }, '⇪'),
    h('div', { class: 't' }, '点击选择文件，或把多个文件拖到这里'),
    h('div', { class: 'd' }, '支持 .xlsx / .xlsm / .csv / .tsv / .txt，可一次选择多个；单文件不超过 200MB'));

  root.appendChild(h('div', { class: 'card', style: { marginBottom: '14px' } },
    h('div', { class: 'card-head' },
      h('h3', {}, '选择流水文件'),
      h('div', { class: 'spacer' }),
      h('button', {
        class: 'btn sm',
        onclick: () => loadSamples(),
      }, '加载示例文件（微信/银行）'),
      h('button', {
        class: 'btn sm',
        onclick: async () => {
          try {
            const res = await api.loadDemo(true);
            await ctx.refreshCases();
            ctx.setCase(res.case_id);
            toast(`演示案件已载入：${res.flows} 笔流水`, 'success');
            loadHistory();
          } catch (err) { toast(err.message, 'error'); }
        },
      }, '没有文件？载入演示案件')),
    h('div', { class: 'card-body' },
      zone, input,
      h('div', { class: 'hint-box', style: { marginTop: '14px' } },
        h('div', {}, '· 自动识别微信/财付通流水、银行流水与通用流水；表头不在第一行也能定位。'),
        h('div', {}, '· 微信流水按「交易主体的出入账标识 + 支付帐号」还原收付双方：出账=本方向对方，入账=对方到本方，提现/手续费自动识别银行卡或商户。'),
        h('div', {}, '· 没识别出的列不会被丢弃，会原样保存在流水的「扩展字段」中；同一格式下次导入自动套用上次的列映射。'),
        h('div', {}, '· 导入按「流水号 / 订单号 / 收付账号 + 金额 + 时间」自动去重，可关闭。')))));

  root.appendChild(filesBox);
  root.appendChild(resultBox);

  const historyCard = h('div', { class: 'card' },
    h('div', { class: 'card-head' }, h('h3', {}, '导入记录'), h('div', { class: 'spacer' }),
      h('button', { class: 'btn sm', onclick: () => loadHistory() }, '刷新')),
    historyBody);
  root.appendChild(historyCard);

  /* ---------------- 文件管理 ---------------- */
  function evaluate(entry) {
    const p = entry.preview;
    if (!p) { entry.status = entry.error ? 'error' : 'uploading'; return; }
    if (!p.has_data) { entry.status = 'empty'; entry.error = ''; return; }
    const m = entry.mapping || {};
    const ok = (m.amount !== undefined) && (m.tx_time !== undefined || m.tx_date !== undefined) && hasSide(m);
    entry.status = ok ? 'ready' : 'needs-mapping';
    entry.error = ok ? '' : '缺少必要字段（时间 / 金额 / 收付方），请点「映射设置」补充';
  }

  async function loadPreview(entry, sheet) {
    const preview = await api.preview({ token: entry.token, sheet: sheet || entry.sheet || undefined });
    entry.preview = preview;
    entry.sheet = preview.sheet;
    entry.profile = preview.profile;
    entry.mapping = { ...preview.mapping };
    entry.headerRow = preview.header_row;
    entry.error = '';
    evaluate(entry);
  }

  async function addMeta(meta) {
    const entry = {
      id: ++state.seq, filename: meta.filename, size: meta.size,
      token: meta.token, status: 'uploading', mapping: {},
    };
    state.entries.push(entry);
    renderFiles();
    try {
      await loadPreview(entry);
    } catch (err) {
      entry.status = 'error';
      entry.error = err.message;
    }
    renderFiles();
    return entry;
  }

  async function handleFiles(files) {
    for (const file of files) {
      const entry = {
        id: ++state.seq, filename: file.name, size: file.size, status: 'uploading', mapping: {},
      };
      state.entries.push(entry);
      renderFiles();
      try {
        const up = await api.upload(file, file.name);
        entry.token = up.token;
        entry.size = up.size || file.size;
        await loadPreview(entry);
      } catch (err) {
        entry.status = 'error';
        entry.error = err.message;
      }
      renderFiles();
    }
  }

  async function loadSamples() {
    try {
      const res = await api.samples();
      const items = res.items || [];
      if (!items.length) { toast('没有可用的示例文件', 'error'); return null; }
      let first = null;
      for (const item of items) {
        try {
          const meta = await api.loadSample(item.name);
          const entry = await addMeta(meta);
          if (!first) first = entry;
        } catch (err) {
          toast(`${item.name}：${err.message}`, 'error');
        }
      }
      return first;
    } catch (err) {
      toast(err.message, 'error');
      return null;
    }
  }

  function removeEntry(entry) {
    state.entries = state.entries.filter((e) => e.id !== entry.id);
    renderFiles();
  }

  function renderFiles() {
    filesBox.innerHTML = '';
    if (!state.entries.length) return;

    const readyCount = state.entries.filter((e) => e.status === 'ready').length;
    const dedupe = h('input', { type: 'checkbox', checked: state.dedupe });
    dedupe.addEventListener('change', () => { state.dedupe = dedupe.checked; });

    const importBtn = h('button', {
      class: 'btn primary', disabled: state.importing || readyCount === 0,
      onclick: () => startImport(),
    }, state.importing ? '导入中…' : `开始导入（${readyCount} 个文件）`);

    const card = h('div', { class: 'card' });
    card.appendChild(h('div', { class: 'card-head' },
      h('h3', {}, `待导入文件（${state.entries.length}）`),
      h('div', { class: 'spacer' }),
      h('label', { style: { display: 'flex', alignItems: 'center', gap: '6px', fontSize: '12px', color: '#4d5f7a' } },
        dedupe, '去重'),
      h('button', {
        class: 'btn sm', disabled: state.importing,
        onclick: () => { state.entries = []; state.results = []; renderFiles(); renderResults(); },
      }, '清空'),
      importBtn));

    card.appendChild(dataTable({
      columns: [
        {
          title: '文件', render: (entry) => h('div', {},
            h('div', { style: { fontWeight: '600' } }, entry.filename),
            h('div', { class: 'page-sub', style: { fontSize: '11px' } }, fmtSize(entry.size)),
            entry.error ? h('div', { style: { color: '#b91c1c', fontSize: '11px', marginTop: '2px' } }, entry.error) : null),
        },
        {
          title: '识别类型', width: 130,
          render: (entry) => entry.preview
            ? pill(PROFILE_LABEL[entry.profile] || entry.profile, PROFILE_PILL[entry.profile] || '')
            : h('span', { class: 'page-sub' }, '—'),
        },
        {
          title: '工作表', render: (entry) => entry.preview
            ? h('div', {}, entry.sheet || '-',
              entry.preview.sheets.length > 1
                ? h('div', { class: 'page-sub', style: { fontSize: '11px' } }, `共 ${entry.preview.sheets.length} 个工作表`)
                : null)
            : '—',
        },
        {
          title: '列 / 数据行 / 预检', align: 'right',
          render: (entry) => {
            if (!entry.preview) return '—';
            const p = entry.preview;
            const q = p.quality || {};
            return h('div', {},
              h('div', {}, `${p.headers.length} 列`),
              h('div', { class: 'page-sub', style: { fontSize: '11px' } },
                `${p.has_data ? p.data_rows : 0} 行${p.template_applied ? ' · 已套用历史映射' : ''}`),
              p.has_data
                ? h('div', { class: 'page-sub', style: { fontSize: '11px' } },
                  `可解析 ${int(q.valid || 0)}${q.invalid ? ` · 异常 ${int(q.invalid)}` : ''}${q.duplicate_rows ? ` · 重复 ${int(q.duplicate_rows)}` : ''}${q.masked_accounts ? ` · 掩码 ${int(q.masked_accounts)}` : ''}`)
                : null);
          },
        },
        {
          title: '状态', width: 120,
          render: (entry) => h('div', { style: { display: 'flex', flexDirection: 'column', gap: '3px' } },
            pill(STATUS_TEXT[entry.status] || entry.status, STATUS_PILL[entry.status] || ''),
            entry.result ? h('div', { class: 'page-sub', style: { fontSize: '11px' } },
              `成功 ${int(entry.result.imported)} · 失败 ${int(entry.result.failed)}`) : null),
        },
        {
          title: '操作', width: 150,
          render: (entry) => h('div', { style: { display: 'flex', gap: '6px' } },
            h('button', {
              class: 'btn sm', disabled: !entry.preview || state.importing,
              onclick: () => openMapping(entry),
            }, '映射设置'),
            h('button', {
              class: 'btn sm danger', disabled: state.importing,
              onclick: () => removeEntry(entry),
            }, '移除')),
        },
      ],
      rows: state.entries,
      empty: '还没有选择文件',
    }));
    filesBox.appendChild(card);
  }

  /* ---------------- 映射弹窗 ---------------- */
  function openMapping(entry) {
    const p = entry.preview;
    if (!p) return;
    const mapping = { ...entry.mapping };

    const profileSel = select(
      Object.entries(PROFILE_LABEL).map(([value, label]) => ({ value, label })),
      entry.profile || 'generic');
    const sheetSel = p.sheets && p.sheets.length > 1
      ? select(p.sheets.map((name) => ({ value: name, label: name })), entry.sheet)
      : null;
    if (sheetSel) sheetSel.value = entry.sheet;

    const mapGrid = h('div', { class: 'map-grid' });
    (p.fields || []).forEach((f) => {
      const options = [h('option', { value: '-1' }, '（不映射）')];
      p.headers.forEach((header, index) => {
        options.push(h('option', { value: String(index), selected: Number(mapping[f.key]) === index },
          `${index + 1}. ${header || '(空列)'}`));
      });
      const sel = h('select', { class: 'select' }, options);
      sel.value = mapping[f.key] !== undefined ? String(mapping[f.key]) : '-1';
      sel.addEventListener('change', () => {
        const value = Number(sel.value);
        if (value >= 0) {
          Object.keys(mapping).forEach((key) => { if (mapping[key] === value && key !== f.key) delete mapping[key]; });
          mapping[f.key] = value;
        } else {
          delete mapping[f.key];
        }
      });
      mapGrid.appendChild(h('div', { class: 'map-row' },
        h('label', {}, f.label, f.required ? h('span', { class: 'req' }, ' *') : null),
        sel));
    });

    // 预览表
    const table = h('table', { class: 'table preview-table' });
    table.appendChild(h('thead', {}, h('tr', {},
      h('th', {}, '行'),
      p.headers.map((header, index) => h('th', {}, `${index + 1}. ${header}`)))));
    const tbody = h('tbody');
    (p.sample || []).forEach((row, index) => {
      tbody.appendChild(h('tr', {},
        h('td', { class: 'muted' }, String(index + 1)),
        row.cells.map((cell) => h('td', { class: row.ok ? '' : 'bad' }, cell || ''))));
    });
    table.appendChild(tbody);

    const warnings = h('div', {});
    if (p.warnings && p.warnings.length) {
      warnings.appendChild(h('div', { class: 'warn-box', style: { marginBottom: '12px' } },
        ...p.warnings.map((text) => h('div', {}, '· ' + text))));
    }
    if (p.template_applied) {
      warnings.appendChild(h('div', { class: 'hint-box', style: { marginBottom: '12px' } },
        `已套用历史映射${p.template_name ? '（' + p.template_name + '）' : ''}，可在此微调。`));
    }

    const q = p.quality || {};
    const qualityBlock = p.has_data
      ? h('div', { class: 'hint-box', style: { marginBottom: '12px' } },
        h('b', {}, '导入质量预检（抽样前 ' + int(q.scanned || 0) + ' 行）：'),
        ` 可解析 ${int(q.valid || 0)} 行`,
        q.invalid ? `，无法解析 ${int(q.invalid)} 行` : '',
        q.direction_in !== undefined
          ? `，方向：进 ${int(q.direction_in)} / 出 ${int(q.direction_out)}` +
            (q.direction_unknown ? ` / 未知 ${int(q.direction_unknown)}` : '')
          : '',
        q.duplicate_rows ? `；重复 ${int(q.duplicate_rows)} 行` : '',
        q.masked_accounts ? `；掩码账号 ${int(q.masked_accounts)} 行` : '',
        q.serial_conflict ? `；流水号金额冲突 ${int(q.serial_conflict)} 组` : '',
        q.time_start ? `；时间 ${q.time_start} ~ ${q.time_end}` : '')
      : null;

    const body = h('div', {},
      h('div', { class: 'filters', style: { marginBottom: '12px' } },
        h('div', { class: 'field' }, h('label', {}, '流水类型'), profileSel),
        sheetSel ? h('div', { class: 'field' }, h('label', {}, '工作表'), sheetSel) : null,
        h('div', { class: 'field', style: { flex: '1' } },
          h('label', {}, '说明'),
          h('div', { style: { fontSize: '12px', color: '#6b7a90', lineHeight: '20px' } },
            '调整下方映射后点「保存映射」；表头很长可左右滚动预览。'))),
      warnings,
      qualityBlock,
      mapGrid,
      h('div', { class: 'result-title', style: { marginTop: '16px' } }, `数据预览（前 ${(p.sample || []).length} 行）`),
      h('div', { class: 'table-wrap', style: { maxHeight: '300px', border: '1px solid #e3e8f0', borderRadius: '8px' } }, table));

    const dialog = modal({
      title: `列映射 · ${entry.filename}`,
      wide: true,
      body,
      footer: [
        h('button', { class: 'btn', onclick: () => dialog.close() }, '取消'),
        h('button', {
          class: 'btn primary',
          onclick: () => {
            entry.mapping = mapping;
            entry.profile = profileSel.value;
            evaluate(entry);
            dialog.close();
            renderFiles();
          },
        }, '保存映射'),
      ],
    });

    if (sheetSel) {
      sheetSel.addEventListener('change', async () => {
        const target = sheetSel.value;
        dialog.close();
        try {
          await loadPreview(entry, target);
          renderFiles();
          openMapping(entry);
        } catch (err) {
          toast(err.message, 'error');
        }
      });
    }
  }

  /* ---------------- 导入 ---------------- */
  async function startImport() {
    const ready = state.entries.filter((e) => e.status === 'ready');
    if (!ready.length || state.importing) return;
    state.importing = true;
    ready.forEach((entry) => { entry.status = 'importing'; });
    renderFiles();
    try {
      const res = await api.commit({
        case_id: ctx.caseId,
        dedupe: state.dedupe,
        files: ready.map((entry) => ({
          token: entry.token, sheet: entry.sheet, header_row: entry.headerRow,
          mapping: entry.mapping, profile: entry.profile,
        })),
      });
      const byToken = new Map((res.results || []).map((r) => [r.token, r]));
      ready.forEach((entry) => {
        const result = byToken.get(entry.token);
        if (!result) { entry.status = 'failed'; entry.error = '未返回导入结果'; return; }
        entry.result = result;
        entry.status = result.status === 'done' ? 'done'
          : (result.status === 'partial' ? 'partial' : (result.status === 'empty' ? 'empty' : 'failed'));
        entry.error = result.error || '';
      });
      state.results = res.results || [];
      await ctx.refreshCases();
      loadHistory();
      toast(`导入完成：成功 ${int(res.summary?.imported || 0)} 笔`, 'success');
    } catch (err) {
      ready.forEach((entry) => {
        if (entry.status === 'importing') { entry.status = 'failed'; entry.error = err.message; }
      });
      toast(err.message, 'error');
    } finally {
      state.importing = false;
      renderFiles();
      renderResults();
    }
  }

  function renderResults() {
    resultBox.innerHTML = '';
    if (!state.results.length) return;
    const rows = state.results;
    const total = rows.reduce((sum, r) => sum + (r.imported || 0), 0);
    const failed = rows.reduce((sum, r) => sum + (r.failed || 0), 0);
    const duplicates = rows.reduce((sum, r) => sum + (r.duplicates || 0), 0);

    const card = h('div', { class: 'card' });
    card.appendChild(h('div', { class: 'card-head' },
      h('h3', {}, '本次导入结果'),
      h('span', { class: 'page-sub' }, `成功 ${int(total)} 笔 · 失败 ${int(failed)} 笔 · 重复跳过 ${int(duplicates)} 笔`),
      h('div', { class: 'spacer' }),
      h('button', { class: 'btn sm', onclick: () => ctx.navigate('flows') }, '查看流水')));
    card.appendChild(dataTable({
      columns: [
        { title: '文件', render: (row) => row.filename || '-' },
        { title: '类型', render: (row) => pill(PROFILE_LABEL[row.profile] || row.profile || '-', PROFILE_PILL[row.profile] || '') },
        { title: '成功', align: 'right', render: (row) => int(row.imported) },
        { title: '失败', align: 'right', render: (row) => int(row.failed) },
        { title: '重复跳过', align: 'right', render: (row) => int(row.duplicates) },
        { title: '空行', align: 'right', render: (row) => int(row.skipped) },
        {
          title: '状态',
          render: (row) => pill(
            row.status === 'done' ? '完成' : (row.status === 'partial' ? '部分成功'
              : (row.status === 'empty' ? '无有效数据' : '失败')),
            row.status === 'done' ? 'green' : (row.status === 'partial' || row.status === 'empty' ? 'amber' : 'red')),
        },
      ],
      rows,
      empty: '没有结果',
    }));
    const errors = rows.flatMap((row) => (row.errors || []).map((e) => ({ ...e, filename: row.filename })));
    if (errors.length) {
      card.appendChild(h('div', { class: 'card-body tight' },
        h('div', { class: 'result-title', style: { padding: '10px 14px 0' } }, `失败行示例（共 ${errors.length} 条）`),
        dataTable({
          columns: [
            { title: '文件', render: (row) => row.filename || '-' },
            { title: '工作表', render: (row) => row.sheet || '-' },
            { title: '行号', align: 'right', render: (row) => row.row ?? '-' },
            { title: '原因', render: (row) => row.reason || '' },
            { title: '内容', render: (row) => h('span', { class: 'mono', style: { fontSize: '11px' } }, (row.cells || []).join(' | ')) },
          ],
          rows: errors.slice(0, 30),
          empty: '',
        })));
    }
    resultBox.appendChild(card);
  }

  /* ---------------- 历史记录 ---------------- */
  async function loadHistory() {
    try {
      const data = await api.batches(ctx.caseId);
      historyBody.innerHTML = '';
      historyBody.appendChild(dataTable({
        columns: [
          {
            title: '文件', render: (row) => h('div', {},
              h('div', {}, row.filename),
              h('div', { class: 'page-sub', style: { fontSize: '11px' } }, row.sheet_name || '')),
          },
          {
            title: '类型',
            render: (row) => row.source_type
              ? pill(PROFILE_LABEL[row.source_type] || row.source_type, PROFILE_PILL[row.source_type] || '')
              : '-',
          },
          { title: '总行数', align: 'right', render: (row) => int(row.total_rows) },
          { title: '成功', align: 'right', render: (row) => int(row.imported_rows) },
          { title: '失败', align: 'right', render: (row) => int(row.failed_rows) },
          {
            title: '跳过', align: 'right',
            render: (row) => int((row.skipped_rows || 0) + (row.duplicate_rows || 0)),
          },
          {
            title: '状态',
            render: (row) => pill(
              row.status === 'done' ? '完成' : (row.status === 'partial' ? '部分成功'
                : (row.status === 'empty' ? '无有效数据' : (row.status === 'failed' ? '失败' : row.status))),
              row.status === 'done' ? 'green' : (row.status === 'failed' ? 'red' : 'amber')),
          },
          {
            title: '调证信息',
            render: (row) => h('div', {},
              h('div', { style: { fontSize: '12px' } },
                [row.source_org, row.subject].filter(Boolean).join(' · ') || h('span', { class: 'page-sub' }, '未填写')),
              h('div', { class: 'page-sub', style: { fontSize: '11px' } },
                [row.period_start || row.period_end ? `${row.period_start || '?'} ~ ${row.period_end || '?'}` : '',
                 row.cert_no ? '文号 ' + row.cert_no : '',
                 row.completeness || ''].filter(Boolean).join(' · '))),
          },
          { title: '导入时间', render: (row) => timeText(row.created_at) },
          {
            title: '操作',
            render: (row) => h('div', { style: { display: 'flex', gap: '6px' } },
              h('button', {
                class: 'btn sm',
                onclick: (event) => {
                  event.stopPropagation();
                  openBatchMetaModal(row, () => loadHistory());
                },
              }, '调证档案'),
              h('button', {
                class: 'btn sm danger',
                onclick: async (event) => {
                  event.stopPropagation();
                  const ok = await confirmDialog(
                    `确定删除批次「${row.filename}」及其 ${row.flow_count} 笔流水？`, { danger: true });
                  if (!ok) return;
                  try {
                    await api.deleteBatch(row.id);
                    toast('批次已删除', 'success');
                    loadHistory();
                    ctx.refreshCases();
                  } catch (err) { toast(err.message, 'error'); }
                },
              }, '删除')),
          },
        ],
        rows: data.items || [],
        empty: '还没有导入记录',
      }));
    } catch (err) {
      historyBody.textContent = '加载失败：' + err.message;
    }
  }

  loadHistory();

  // 通过 #/import?sample=1 进入时自动加载示例文件（便于演示 / 快速验证）
  if (ctx.query && ctx.query.sample) {
    (async () => {
      const first = await loadSamples();
      if (ctx.query.mapping && first) openMapping(first);
    })();
  }
}

export default { title: '导入数据', render };
