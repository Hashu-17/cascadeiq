import React, { useState } from 'react';

function InvestigationPanel({ report, workflowId, onDecide }) {
  const [showTrace, setShowTrace] = useState(false);
  const [busy, setBusy] = useState(null);
  if (!report) return null;

  if (report.error) {
    return (
      <div className="investigation-card">
        <h4>Investigation Agent</h4>
        <div className="ai-error-banner">Agent failed: {report.error}</div>
      </div>
    );
  }

  const diagnosis = report.diagnosis;
  const actions = report.proposed_actions || [];

  async function decide(index, decision) {
    setBusy(index);
    try {
      await onDecide(workflowId, index, decision);
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="investigation-card">
      <div className="agent-panel-header">
        <div className="panel-title-group">
          <h4>Investigation Agent</h4>
          <span className="badge-pill badge-ai">{report.model}</span>
        </div>
        <span className="subtext">
          {report.tool_calls} tool calls, {report.wall_time_s}s, runbooks via {report.retrieval}
        </span>
      </div>

      {diagnosis ? (
        <div className="consensus-summary-box">
          <div className="summary-content">
            <strong>
              Diagnosis: {diagnosis.fault} on {diagnosis.service} ({Math.round(diagnosis.confidence * 100)}%)
            </strong>
            <ul className="evidence-list">
              {(diagnosis.evidence || []).map((item, i) => (
                <li key={i} className="evidence-item"><code>{item}</code></li>
              ))}
            </ul>
          </div>
        </div>
      ) : (
        <p className="subtext">The agent stopped without submitting a diagnosis.</p>
      )}

      {actions.length > 0 && (
        <div className="action-list">
          <span className="section-label">Proposed actions (nothing runs without approval)</span>
          {actions.map((action, i) => (
            <div key={i} className="action-row">
              <div>
                <strong>{action.action}</strong> on {action.target}
                <p className="subtext">{action.reason}</p>
              </div>
              {action.status === 'PENDING_APPROVAL' ? (
                <div className="action-buttons">
                  <button type="button" className="btn btn-resolve" disabled={busy !== null}
                          onClick={() => decide(i, 'approve')}>Approve</button>
                  <button type="button" className="btn btn-reopen" disabled={busy !== null}
                          onClick={() => decide(i, 'reject')}>Reject</button>
                </div>
              ) : (
                <span className={`badge-pill ${action.status === 'APPROVED' ? 'badge-final' : 'badge-routed'}`}>
                  {action.status}
                </span>
              )}
            </div>
          ))}
        </div>
      )}

      {report.trace?.length > 0 && (
        <div className="telemetry-card">
          <div className="telemetry-header" onClick={() => setShowTrace(!showTrace)}>
            <span>Tool trace</span>
            <button type="button" className="btn-text-toggle">{showTrace ? 'Collapse ▲' : 'Expand ▼'}</button>
          </div>
          {showTrace && (
            <pre className="log-console-content">
              {report.trace.map((step, i) =>
                `${i + 1}. ${step.tool}(${JSON.stringify(step.args)})\n   -> ${JSON.stringify(step.result).slice(0, 300)}`
              ).join('\n')}
            </pre>
          )}
        </div>
      )}
    </div>
  );
}

export default InvestigationPanel;
