export const CONFIDENCE_GATE = 0.6;

const ROUTES = {
  model: 'Fast path: verdict final, no LLM call',
  llm: 'Sent to LLM specialists',
  heuristic: 'Sent to rule-based agents (AI off)',
};

const SOURCES = {
  signature: 'Fault catalogue',
  model: 'Root-cause model',
  keywords: 'Keyword rules',
};

export function routeLabel(route) {
  return ROUTES[route] || 'Not triaged';
}

export function sourceLabel(source) {
  return SOURCES[source] || source || 'Unknown';
}

export function pendingActions(report) {
  return (report?.proposed_actions || []).filter(a => a.status === 'PENDING_APPROVAL').length;
}

// Metadata values can be telemetry rows or nested objects; keep the pills readable.
export function metadataValue(key, value) {
  if (Array.isArray(value)) return `${value.length} ${key === 'telemetry' ? 'services' : 'items'}`;
  if (value && typeof value === 'object') return JSON.stringify(value);
  return String(value);
}
