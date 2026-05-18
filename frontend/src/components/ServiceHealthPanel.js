import React from 'react';
import { formatMs, formatPercent, statusTone } from '../utils/health';

function ServiceHealthPanel({ services = [], topology = {} }) {
  if (services.length === 0) {
    return (
      <section className="ops-panel">
        <h3 className="ops-panel-title">Service Health</h3>
        <p className="ops-empty">No telemetry yet. The collector probes configured services every few seconds.</p>
      </section>
    );
  }

  return (
    <section className="ops-panel">
      <h3 className="ops-panel-title">Service Health</h3>
      <div className="service-grid">
        {services.map(service => (
          <article key={service.service_name} className={`service-card tone-${statusTone(service.status)}`}>
            <header className="service-card-header">
              <span className="service-name">{service.service_name}</span>
              <span className={`status-pill tone-${statusTone(service.status)}`}>{service.status.toUpperCase()}</span>
            </header>
            <dl className="service-stats">
              <div><dt>Error rate</dt><dd>{formatPercent(service.error_rate)}</dd></div>
              <div><dt>p95 latency</dt><dd>{formatMs(service.latency_p95_ms)}</dd></div>
              <div><dt>Samples</dt><dd>{service.sample_count}</dd></div>
              <div><dt>Active incidents</dt><dd>{service.active_incidents}</dd></div>
            </dl>
            {topology[service.service_name] && (
              <p className="service-deps">Depends on: {topology[service.service_name].join(', ')}</p>
            )}
            {service.last_error && <p className="service-error">{service.last_error}</p>}
          </article>
        ))}
      </div>
    </section>
  );
}

export default ServiceHealthPanel;
