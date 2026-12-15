/* 后端 API 封装 */
const BASE = '';

function qs(params) {
  if (!params) return '';
  const search = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value === undefined || value === null || value === '') return;
    search.append(key, value);
  });
  const text = search.toString();
  return text ? '?' + text : '';
}

async function request(path, { method = 'GET', body, headers = {}, raw = false } = {}) {
  const options = { method, headers: { ...headers } };
  if (body !== undefined) {
    if (body instanceof Blob || body instanceof ArrayBuffer) {
      options.body = body;
      options.headers['Content-Type'] = 'application/octet-stream';
    } else {
      options.body = JSON.stringify(body);
      options.headers['Content-Type'] = 'application/json';
    }
  }
  const response = await fetch(BASE + path, options);
  const type = response.headers.get('content-type') || '';
  if (!response.ok) {
    let message = `请求失败（${response.status}）`;
    if (type.includes('application/json')) {
      try {
        const data = await response.json();
        message = data.error || message;
      } catch (err) { /* ignore */ }
    }
    throw new Error(message);
  }
  if (raw) return response;
  if (type.includes('application/json')) return response.json();
  return response.text();
}

export const api = {
  health: () => request('/api/health'),
  meta: () => request('/api/meta'),

  cases: (params) => request('/api/cases' + qs(params)),
  createCase: (body) => request('/api/cases', { method: 'POST', body }),
  updateCase: (id, body) => request(`/api/cases/${id}`, { method: 'PATCH', body }),
  deleteCase: (id) => request(`/api/cases/${id}`, { method: 'DELETE' }),
  overview: (caseId) => request(`/api/cases/${caseId}/overview`),
  workbench: (caseId) => request(`/api/cases/${caseId}/workbench`),

  subjects: (params) => request('/api/subjects' + qs(params)),
  subject: (id) => request(`/api/subjects/${id}`),
  subjectMap: (caseId) => request('/api/subjects/map' + qs({ case_id: caseId })),
  subjectSuggest: (caseId, limit = 30) => request('/api/subjects/suggest' + qs({ case_id: caseId, limit })),
  createSubject: (body) => request('/api/subjects', { method: 'POST', body }),
  updateSubject: (id, body) => request(`/api/subjects/${id}`, { method: 'PATCH', body }),
  deleteSubject: (id) => request(`/api/subjects/${id}`, { method: 'DELETE' }),
  addSubjectAccount: (id, body) => request(`/api/subjects/${id}/accounts`, { method: 'POST', body }),
  deleteSubjectAccount: (id) => request(`/api/subjects/accounts/${id}`, { method: 'DELETE' }),
  subjectsFromFlows: (body) => request('/api/subjects/from-flows', { method: 'POST', body }),

  upload: (file, filename) => request('/api/import/upload' + qs({ filename }), {
    method: 'POST', body: file,
  }),
  preview: (body) => request('/api/import/preview', { method: 'POST', body }),
  samples: () => request('/api/import/samples'),
  loadSample: (name) => request('/api/import/sample-load', { method: 'POST', body: { name } }),
  commit: (body) => request('/api/import/commit', { method: 'POST', body }),
  batches: (caseId) => request('/api/import/batches' + qs({ case_id: caseId })),
  updateBatch: (id, body) => request(`/api/import/batches/${id}`, { method: 'PATCH', body }),
  deleteBatch: (id) => request(`/api/import/batches/${id}`, { method: 'DELETE' }),

  flows: (params) => request('/api/flows' + qs(params)),
  flow: (id) => request(`/api/flows/${id}`),
  exportFlows: (params) => request('/api/flows/export' + qs(params)),
  entities: (params) => request('/api/entities' + qs(params)),
  annotateFlows: (body) => request('/api/flows/annotate', { method: 'POST', body }),
  excludeRule: (body) => request('/api/flows/exclude-rule', { method: 'POST', body }),

  graph: (params) => request('/api/graph' + qs(params)),
  trace: (params) => request('/api/analysis/trace' + qs(params)),
  backflow: (params) => request('/api/analysis/backflow' + qs(params)),
  bridge: (params) => request('/api/analysis/bridge' + qs(params)),
  frequency: (params) => request('/api/analysis/frequency' + qs(params)),
  split: (params) => request('/api/analysis/split' + qs(params)),
  cashmatch: (params) => request('/api/analysis/cashmatch' + qs(params)),
  account: (params) => request('/api/analysis/account' + qs(params)),
  ranking: (params) => request('/api/analysis/ranking' + qs(params)),
  commission: (params) => request('/api/analysis/commission' + qs(params)),
  foreign: (params) => request('/api/analysis/foreign' + qs(params)),
  cardprobe: (params) => request('/api/analysis/cardprobe' + qs(params)),
  ecommerce: (params) => request('/api/analysis/ecommerce' + qs(params)),
  login: (params) => request('/api/analysis/login' + qs(params)),

  auxUpload: (file, filename) => request('/api/aux/upload' + qs({ filename }), {
    method: 'POST', body: file,
  }),
  auxPreview: (body) => request('/api/aux/preview', { method: 'POST', body }),
  auxCommit: (body) => request('/api/aux/commit', { method: 'POST', body }),
  auxStatus: (caseId) => request('/api/aux/status' + qs({ case_id: caseId })),
  auxRecords: (params) => request('/api/aux/records' + qs(params)),
  auxClear: (params) => request('/api/aux/records' + qs(params), { method: 'DELETE' }),

  reports: (caseId) => request('/api/reports' + qs({ case_id: caseId })),
  createReport: (body) => request('/api/reports', { method: 'POST', body }),
  report: (id) => request(`/api/reports/${id}`),
  deleteReport: (id) => request(`/api/reports/${id}`, { method: 'DELETE' }),

  settings: () => request('/api/settings'),
  saveSettings: (body) => request('/api/settings', { method: 'POST', body }),
  loadDemo: (force = false) => request('/api/demo/load', { method: 'POST', body: { force } }),
};

export { qs };
