import { API_URL } from './api';

export async function fetchWorkflowTraces(workflowId) {
  const response = await fetch(`${API_URL}/api/workflows/${workflowId}/traces`);
  if (!response.ok) throw new Error('Unable to load traces');
  return response.json();
}
