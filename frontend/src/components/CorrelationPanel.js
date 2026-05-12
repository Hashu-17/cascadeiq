import React from 'react';

function CorrelationPanel({ correlations = [], onSelectIncident }) {
  return (
    <section className="ops-panel">
      <h3 className="ops-panel-title">Correlated Failures</h3>
      {correlations.length === 0 && (
        <p className="ops-empty">No active incidents are correlated across dependent services.</p>
      )}
      {correlations.map(cluster => (
        <article key={cluster.correlation_id} className="correlation-card">
          <header className="correlation-header">
            <code>{cluster.correlation_id}</code>
            <span className="status-pill tone-danger">root: {cluster.root_service}</span>
            <span className="correlation-score">score {Math.round(cluster.score * 100)}%</span>
          </header>
          {cluster.impacted_services.length > 0 && (
            <p className="correlation-impact">
              Cascades into {cluster.impacted_services.join(', ')} within {cluster.span_seconds}s
            </p>
          )}
          <ol className="correlation-timeline">
            {cluster.incidents.map(incident => (
              <li key={incident.incident_id}>
                <button type="button" className="link-button" onClick={() => onSelectIncident(incident.incident_id)}>
                  {new Date(incident.timestamp).toLocaleTimeString()} {incident.service_name} {incident.incident_type}
                </button>
                {incident.incident_id === cluster.root_incident_id && <span className="root-tag">ROOT</span>}
              </li>
            ))}
          </ol>
        </article>
      ))}
    </section>
  );
}

export default CorrelationPanel;
