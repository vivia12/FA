/* 系统设置 */
import { api } from '../api.js';
import { h, toast, int, money, shortMoney } from '../ui.js';
import { pageHead } from './shared.js';

function infoRow(label, value) {
  return h('div', { style: { display: 'flex', gap: '12px', padding: '8px 0', borderBottom: '1px solid #eef2f8' } },
    h('div', { style: { width: '120px', color: '#6b7a90', fontSize: '12.5px' } }, label),
    h('div', { style: { fontSize: '12.5px', wordBreak: 'break-all' } }, value));
}

function render(root, ctx) {
  root.innerHTML = '';
  root.appendChild(pageHead('系统设置', '本地部署 · 数据全部保存在本机'));

  const infoCard = h('div', { class: 'card' });
  infoCard.appendChild(h('div', { class: 'card-head' }, h('h3', {}, '运行信息')));
  const infoBody = h('div', { class: 'card-body' }, h('div', { class: 'page-sub' }, '读取中…'));
  infoCard.appendChild(infoBody);
  root.appendChild(infoCard);

  api.health().then((health) => {
    infoBody.innerHTML = '';
    infoBody.appendChild(infoRow('服务状态', '运行中（http://127.0.0.1:8765）'));
    infoBody.appendChild(infoRow('数据库', health.db));
    infoBody.appendChild(infoRow('案件数', `${int(health.cases)} 个`));
    infoBody.appendChild(infoRow('流水总笔数', `${int(health.flows)} 笔`));
    infoBody.appendChild(infoRow('技术栈', 'Python 标准库 + SQLite + 原生前端（零外部依赖）'));
    infoBody.appendChild(infoRow('版本', '1.0.0'));
  }).catch((err) => {
    infoBody.textContent = '读取失败：' + err.message;
  });

  const dataCard = h('div', { class: 'card' });
  dataCard.appendChild(h('div', { class: 'card-head' }, h('h3', {}, '数据与演示')));
  dataCard.appendChild(h('div', { class: 'card-body' },
    h('div', { class: 'hint-box', style: { marginBottom: '12px' } },
      '演示案件包含一条完整的电诈洗钱链：受害人 → 一级卡 → 二级卡 → 过桥账户 → 归集卡 → 主犯 → 中间人 → 回流，并内嵌打散、归集、现金对敲与高频商户流水，可用于验证各项分析算法。'),
    h('div', { style: { display: 'flex', gap: '10px', flexWrap: 'wrap' } },
      h('button', {
        class: 'btn primary',
        onclick: async (event) => {
          event.target.disabled = true;
          try {
            const res = await api.loadDemo(true);
            await ctx.refreshCases();
            ctx.setCase(res.case_id);
            toast(`演示案件已重建：${res.flows} 笔流水`, 'success');
            ctx.navigate('analysis');
          } catch (err) {
            toast(err.message, 'error');
          } finally {
            event.target.disabled = false;
          }
        },
      }, '重建演示案件'),
      h('button', {
        class: 'btn',
        onclick: () => ctx.navigate('import'),
      }, '导入真实数据'))));

  root.appendChild(dataCard);

  const aboutCard = h('div', { class: 'card' });
  aboutCard.appendChild(h('div', { class: 'card-head' }, h('h3', {}, '功能说明')));
  aboutCard.appendChild(h('div', { class: 'card-body' },
    h('div', { class: 'kv', style: { gridTemplateColumns: '150px 1fr' } },
      h('dt', {}, '导入'),
      h('dd', {}, '支持 xlsx / csv 流水，自动识别表头与列映射，兼容银行单边流水（借贷标志）与双边流水，导入去重。'),
      h('dt', {}, '资金流图'),
      h('dd', {}, '以任意账户/人员为中心，按资金流向展开上下游 1~3 层，点击节点查看账户画像，双击设为中心。'),
      h('dt', {}, '时间递推 / 逆推'),
      h('dd', {}, '沿时间轴逐跳追踪资金去向或回溯资金来源，可限制每跳时间窗口与金额门槛。'),
      h('dt', {}, '资金回流'),
      h('dd', {}, '检测「出去的钱又回来」的闭环路径，按时间递增约束逐笔匹配，输出回流金额与占比。'),
      h('dt', {}, '过桥中转'),
      h('dd', {}, '按 FIFO 配对计算资金停留时长，识别大额快进快出、留存极低的过账账户。'),
      h('dt', {}, '打散 / 归集'),
      h('dd', {}, '滑动时间窗口内识别一对多、多对一的等额拆转行为。'),
      h('dt', {}, '现金对敲'),
      h('dd', {}, '识别同一对账户之间方向相反、金额接近、时间相近的虚假交易。'))));

  root.appendChild(aboutCard);
}

export default { title: '系统设置', render };
