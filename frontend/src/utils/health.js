const TONES = {
  healthy: 'success',
  degraded: 'warning',
  down: 'danger',
  unknown: 'muted',
};

export function statusTone(status) {
  return TONES[status] || 'muted';
}

export function formatPercent(value) {
  if (typeof value !== 'number' || Number.isNaN(value)) return '-';
  return `${Math.round(value * 100)}%`;
}

export function formatMs(value) {
  if (typeof value !== 'number' || Number.isNaN(value)) return '-';
  return value >= 1000 ? `${(value / 1000).toFixed(2)}s` : `${Math.round(value)}ms`;
}

export function summarizeServices(services = []) {
  return services.reduce(
    (acc, service) => {
      const key = TONES[service.status] ? service.status : 'unknown';
      acc[key] += 1;
      acc.total += 1;
      return acc;
    },
    { total: 0, healthy: 0, degraded: 0, down: 0, unknown: 0 }
  );
}

export function jaegerTraceUrl(baseUrl, traceId) {
  if (!baseUrl || !traceId) return null;
  return `${baseUrl.replace(/\/$/, '')}/trace/${traceId}`;
}
