// Pure helpers for the chatbox model picker.

import { sortModelObjects } from './modelSort.js';

function _arrayOrEmpty(value) {
  return Array.isArray(value) ? value : [];
}

export function modelPickerModelKey(item, modelId) {
  const mid = String(modelId || '').trim();
  const endpoint = String(
    (item && (item.endpoint_id || item.url || item.endpoint_name)) || ''
  ).trim();
  return endpoint ? `${endpoint}::${mid}` : mid;
}

export function collectModelPickerModels(items, localProbe = {}) {
  const result = [];
  const seen = new Set();

  _arrayOrEmpty(items).forEach(item => {
    const epOffline = !!item.offline;
    const allModels = _arrayOrEmpty(item.models).concat(_arrayOrEmpty(item.models_extra));
    const allDisplay = _arrayOrEmpty(item.models_display).concat(_arrayOrEmpty(item.models_extra_display));
    const probeResult = item.endpoint_id ? localProbe[item.endpoint_id] : null;
    const isLocalDead = !!(probeResult && probeResult.alive === false);

    allModels.forEach((mid, i) => {
      const key = modelPickerModelKey(item, mid);
      if (seen.has(key)) return;
      seen.add(key);
      result.push({
        mid,
        display: (allDisplay[i] || mid).split('/').pop(),
        url: item.url,
        endpointId: item.endpoint_id,
        epName: item.endpoint_name || '',
        providerText: [
          item.endpoint_name || '',
          item.category || '',
          item.host || '',
          item.url || '',
        ].filter(Boolean).join(' '),
        stale: isLocalDead || epOffline,
        staleReason: epOffline
          ? (item.ping_error || 'endpoint offline')
          : (isLocalDead ? (probeResult.error || 'not responding') : ''),
        offline: epOffline,
      });
    });
  });

  return sortModelObjects(result);
}
