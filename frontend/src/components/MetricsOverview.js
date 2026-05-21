import React from 'react';
import { summarizeServices } from '../utils/health';

function MetricsOverview({ incidents = [], services = [], correlations = [] }) {
  const total = incidents.length;
  const active = incidents.filter(i => i.status === 'ACTIVE').length;
  const critical = incidents.filter(i => i.severity === 'CRITICAL' && i.status === 'ACTIVE').length;
  const detected = incidents.filter(i => i.incident_metadata?.source === 'telemetry').length;
  const health = summarizeServices(services);
  const unhealthy = health.degraded + health.down;

  return (
    <div className="metrics-grid">
      <div className="metric-card">
        <span className="metric-title">Active Incidents</span>
        <div className="metric-value-row">
          <span className="metric-value">{active}</span>
          {critical > 0 && <span className="metric-badge danger">{critical} CRITICAL</span>}
        </div>
        <span className="metric-subtext">Out of {total} total recorded</span>
      </div>

      <div className="metric-card">
        <span className="metric-title">Monitored Services</span>
        <div className="metric-value-row">
          <span className="metric-value">{health.total}</span>
          <span className={`metric-badge ${unhealthy > 0 ? 'danger' : 'success'}`}>
            {unhealthy > 0 ? `${unhealthy} UNHEALTHY` : 'HEALTHY'}
          </span>
        </div>
        <span className="metric-subtext">Continuous telemetry probes</span>
      </div>

      <div className="metric-card">
        <span className="metric-title">Auto-detected Failures</span>
        <div className="metric-value-row">
          <span className="metric-value">{detected}</span>
        </div>
        <span className="metric-subtext">Incidents opened from API telemetry</span>
      </div>

      <div className="metric-card">
        <span className="metric-title">Correlated Clusters</span>
        <div className="metric-value-row">
          <span className="metric-value">{correlations.length}</span>
          {correlations[0] && <span className="metric-badge danger">root: {correlations[0].root_service}</span>}
        </div>
        <span className="metric-subtext">Failures linked across dependencies</span>
      </div>
    </div>
  );
}

export default MetricsOverview;
