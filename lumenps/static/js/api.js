export class ApiError extends Error {}

async function call(method, path, body, raw = false) {
  let res;
  try {
    res = await fetch('/api' + path, {
      method,
      headers: body && !raw ? { 'Content-Type': 'application/json' } : undefined,
      body: raw ? body : body ? JSON.stringify(body) : undefined,
    });
  } catch {
    const e = new ApiError('LUMEN-PS is not running. Start it again with run.bat, then reload this page.');
    e.offline = true;
    throw e;
  }
  const data = await res.json().catch(() => null);
  if (!res.ok) throw new ApiError(data?.error || 'That did not work. Try again.');
  return data;
}
const s = id => '/sessions/' + encodeURIComponent(id);
const path = name => name.split('/').map(encodeURIComponent).join('/');

export const api = {
  version: () => call('GET', '/version'),
  scanner: () => call('GET', '/scanner'),
  chooseScanner: id => call('POST', '/scanner', { id }),
  options: () => call('GET', '/options'),
  list: () => call('GET', '/sessions'),
  create: name => call('POST', '/sessions', { name }),
  get: id => call('GET', s(id)),
  update: (id, patch) => call('PATCH', s(id), patch),
  remove: id => call('DELETE', s(id)),
  scan: (id, role) => call('POST', `${s(id)}/scan/${role}`),
  importScan: (id, role, file) => { const f = new FormData(); f.append('file', file); return call('POST', `${s(id)}/import/${role}`, f, true); },
  keepScan: (id, role) => call('POST', `${s(id)}/keep/${role}`),
  removeScan: (id, role) => call('DELETE', `${s(id)}/scan/${role}`),
  process: id => call('POST', `${s(id)}/process`),
  job: (id, since = 0) => call('GET', `${s(id)}/job?since=${since}`),
  cancel: id => call('POST', `${s(id)}/cancel`),
  files: id => call('GET', `${s(id)}/files`),
  reveal: id => call('POST', `${s(id)}/reveal`),
  chooseFolder: () => call('POST', '/choose-folder'),
  shutdown: () => call('POST', '/shutdown'),
};
export const url = {
  scan: (m, role, size) => `/api${s(m.id)}/scan/${role}?size=${size}&v=${encodeURIComponent(m.updated || '')}`,
  map: (m, name, size) => `/api${s(m.id)}/map/${path(name)}?size=${size}&v=${encodeURIComponent(m.result?.created || '')}`,
  file: (m, name) => `/api${s(m.id)}/file/${path(name)}`,
  zip: m => `/api${s(m.id)}/zip`,
};
