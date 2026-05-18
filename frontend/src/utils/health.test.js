import { formatMs, formatPercent, jaegerTraceUrl, statusTone, summarizeServices } from './health';

describe('health helpers', () => {
  it('maps service status to a tone', () => {
    expect(statusTone('healthy')).toBe('success');
    expect(statusTone('down')).toBe('danger');
    expect(statusTone('weird')).toBe('muted');
  });

  it('formats rates and latencies', () => {
    expect(formatPercent(0.456)).toBe('46%');
    expect(formatPercent(undefined)).toBe('-');
    expect(formatMs(250.4)).toBe('250ms');
    expect(formatMs(2500)).toBe('2.50s');
  });

  it('summarises services by status', () => {
    const summary = summarizeServices([
      { status: 'healthy' },
      { status: 'down' },
      { status: 'degraded' },
      { status: 'healthy' },
    ]);
    expect(summary).toEqual({ total: 4, healthy: 2, degraded: 1, down: 1, unknown: 0 });
  });

  it('builds Jaeger trace links', () => {
    expect(jaegerTraceUrl('http://localhost:16686/', 'abc')).toBe('http://localhost:16686/trace/abc');
    expect(jaegerTraceUrl('http://localhost:16686', null)).toBeNull();
  });
});
