import { API_URL } from './api';

async function request(path, options = {}) {
  const res = await fetch(`${API_URL}${path}`, {
    headers: options.body ? { 'Content-Type': 'application/json' } : undefined,
    ...options,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || `Request to ${path} failed (${res.status})`);
  }
  return res.json();
}

export const fetchServiceHealth = () => request('/api/telemetry/services');
export const fetchCorrelations = () => request('/api/correlations');
export const fetchIncidentRca = incidentId => request(`/api/incident/${incidentId}/rca`);
export const fetchOpsOverview = () => request('/api/ops/overview');
export const fetchFaults = () => request('/api/faults');
export const fetchFaultScenarios = () => request('/api/faults/scenarios');

export const runFaultScenario = scenario =>
  request(`/api/faults/scenarios/${scenario}`, { method: 'POST' });

export const injectFault = (service, spec) =>
  request(`/api/faults/${service}`, { method: 'POST', body: JSON.stringify(spec) });

export const clearFault = service =>
  request(`/api/faults/${service}`, { method: 'DELETE' });
