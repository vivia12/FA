/* 内联 SVG 图标，避免依赖系统字体里的特殊符号 */
const PATHS = {
  cases: '<rect x="2.5" y="3" width="11" height="10" rx="1.6"/><path d="M5 6.2h6M5 8.6h6M5 11h3.5"/>',
  workbench: '<rect x="2" y="2.5" width="12" height="11" rx="1.8"/><path d="M2 6.2h12"/><path d="M5.4 9.2h2M5.4 11.2h4.2"/>',
  subjects: '<circle cx="6" cy="5.6" r="2.2"/><path d="M2.4 12.6c0-2 1.6-3.2 3.6-3.2s3.6 1.2 3.6 3.2"/><path d="M11 4.2c.9.2 1.6 1 1.6 2 0 .9-.6 1.7-1.4 2M12 9.6c1 .5 1.6 1.5 1.6 3"/>',
  import: '<path d="M8 2.6v7.2"/><path d="M5.2 7l2.8 2.8L10.8 7"/><path d="M2.8 11.2v1.6c0 .6.5 1.1 1.1 1.1h8.2c.6 0 1.1-.5 1.1-1.1v-1.6"/>',
  flows: '<path d="M2.6 4.2h6.2M2.6 8h9M2.6 11.8h5.2"/><circle cx="12.2" cy="4.2" r="1.2"/><circle cx="13.4" cy="8" r="1.2"/><circle cx="10.2" cy="11.8" r="1.2"/>',
  graph: '<circle cx="3.4" cy="8" r="1.7"/><circle cx="12.6" cy="4" r="1.7"/><circle cx="12.6" cy="12" r="1.7"/><path d="M4.9 7.2l6.2-2.5M4.9 8.8l6.2 2.5"/>',
  analysis: '<path d="M8 2.4l6 10.8H2z"/><path d="M8 6.6v3.1"/><circle cx="8" cy="11.4" r=".7" fill="currentColor" stroke="none"/>',
  reports: '<path d="M4 2.6h5l3 3v7.8c0 .6-.5 1.1-1.1 1.1H4c-.6 0-1.1-.5-1.1-1.1V3.7c0-.6.5-1.1 1.1-1.1z"/><path d="M9 2.7V6h3.2"/><path d="M5.4 8.6h5M5.4 11h3.4"/>',
  settings: '<circle cx="8" cy="8" r="2.1"/><path d="M8 1.9v1.6M8 12.5v1.6M1.9 8h1.6M12.5 8h1.6M3.7 3.7l1.1 1.1M11.2 11.2l1.1 1.1M12.3 3.7l-1.1 1.1M4.8 11.2l-1.1 1.1"/>',
};

export function icon(name, size = 15) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', '0 0 16 16');
  svg.setAttribute('width', size);
  svg.setAttribute('height', size);
  svg.setAttribute('fill', 'none');
  svg.setAttribute('stroke', 'currentColor');
  svg.setAttribute('stroke-width', '1.35');
  svg.setAttribute('stroke-linecap', 'round');
  svg.setAttribute('stroke-linejoin', 'round');
  svg.innerHTML = PATHS[name] || '';
  return svg;
}
