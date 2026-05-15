import React from 'react';
import { jaegerTraceUrl } from '../utils/health';

function RootCausePanel({ rca, traceId, jaegerUrl }) {
  const traceLink = jaegerTraceUrl(jaegerUrl, traceId);
  if (!rca) return null;

  return (
    <div className="rca-card">
      <div className="rca-header">
        <span className="section-label">Root Cause Analysis</span>
        {rca.cascading && <span className="status-pill tone-warning">CASCADING</span>}
        <span className="rca-confidence">{Math.round((rca.confidence || 0) * 100)}% confidence</span>
      </div>
      <p className="rca-cause">
        <strong>{rca.root_cause_service}</strong>: {rca.root_cause}
      </p>
      {rca.dependency_path && <p className="rca-path">Dependency path: {rca.dependency_path.join(' -> ')}</p>}
      {rca.blast_radius && rca.blast_radius.length > 0 && (
        <p className="rca-path">Blast radius: {rca.blast_radius.join(', ')}</p>
      )}
      <ul className="rca-evidence">
        {(rca.evidence || []).map(item => <li key={item}>{item}</li>)}
      </ul>
      <p className="rca-recommendation">{rca.recommendation}</p>
      {traceLink && (
        <a className="rca-trace-link" href={traceLink} target="_blank" rel="noreferrer">
          Open OpenTelemetry trace in Jaeger
        </a>
      )}
    </div>
  );
}

export default RootCausePanel;
