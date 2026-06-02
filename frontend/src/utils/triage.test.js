import { metadataValue, pendingActions, routeLabel, sourceLabel } from './triage';

test('labels routes and sources', () => {
  expect(routeLabel('model')).toMatch(/no LLM/);
  expect(routeLabel(undefined)).toBe('Not triaged');
  expect(sourceLabel('signature')).toBe('Fault catalogue');
});

test('counts only actions still waiting for a human', () => {
  const report = { proposed_actions: [{ status: 'PENDING_APPROVAL' }, { status: 'APPROVED' }] };
  expect(pendingActions(report)).toBe(1);
  expect(pendingActions(null)).toBe(0);
});

test('summarises telemetry and nested metadata', () => {
  expect(metadataValue('telemetry', [{}, {}, {}])).toBe('3 services');
  expect(metadataValue('ground_truth', { service: 'a' })).toBe('{"service":"a"}');
  expect(metadataValue('version', 'v2')).toBe('v2');
});
