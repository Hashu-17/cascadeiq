import React from 'react';
import { CONFIDENCE_GATE, routeLabel, sourceLabel } from '../utils/triage';

function TriagePanel({ details }) {
  const triage = details?.triage;
  if (!triage) return null;
  const confidence = Math.round((triage.confidence || 0) * 100);
  const suspects = triage.model?.suspect_services || [];

  return (
    <div className="triage-card">
      <div className="agent-panel-header">
        <div className="panel-title-group">
          <h4>Fast-Path Triage</h4>
          <span className={`badge-pill ${details.route === 'model' ? 'badge-final' : 'badge-routed'}`}>
            {routeLabel(details.route)}
          </span>
        </div>
        <div className="top-confidence-badge">
          <span className="conf-label">{sourceLabel(triage.source)}:</span>
          <span className="conf-value">{confidence}%</span>
          <span className="conf-label">gate {Math.round(CONFIDENCE_GATE * 100)}%</span>
        </div>
      </div>

      <p className="triage-verdict">
        <strong>{triage.probable_cause}</strong>
        {triage.fault === 'unknown' && <span className="badge-pill badge-routed">unlike any trained fault</span>}
      </p>
      <p className="subtext">{triage.summary}</p>

      {suspects.length > 0 && (
        <div className="suspect-list">
          <span className="section-label">Suspect services (root-cause model)</span>
          {suspects.map(([service, share]) => (
            <div key={service} className="suspect-row">
              <span className="suspect-name">{service}</span>
              <div className="meter-track">
                <div className="meter-fill meter-high" style={{ width: `${Math.round(share * 100)}%` }}></div>
              </div>
              <span className="confidence-numeric">{Math.round(share * 100)}%</span>
            </div>
          ))}
        </div>
      )}

      {triage.signatures?.length > 0 && (
        <div className="evidence-section">
          <span className="section-label">Matched fault signatures</span>
          <ul className="evidence-list">
            {triage.signatures.map(sig => (
              <li key={sig.id} className="evidence-item">
                <strong>{sig.id}</strong> on {sig.service} ({sig.evidence_lines} lines)
                {sig.evidence?.[0] && <code>{sig.evidence[0]}</code>}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

export default TriagePanel;
