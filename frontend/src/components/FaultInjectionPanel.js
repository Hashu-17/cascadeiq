import React from 'react';

function FaultInjectionPanel({ scenarios = {}, faults = {}, busy, onRunScenario, onClearFault }) {
  const scenarioEntries = Object.entries(scenarios);
  const faultEntries = Object.entries(faults);

  return (
    <section className="ops-panel">
      <h3 className="ops-panel-title">Fault Injection</h3>
      <div className="fault-scenarios">
        {scenarioEntries.length === 0 && <p className="ops-empty">Fault scenarios unavailable.</p>}
        {scenarioEntries.map(([name, scenario]) => (
          <div key={name} className="fault-scenario">
            <div>
              <strong>{name}</strong>
              <p>{scenario.description}</p>
              <span className="fault-expect">Expected root cause: {scenario.expected_root_service}</span>
            </div>
            <button
              type="button"
              className="btn btn-simulate"
              disabled={Boolean(busy)}
              onClick={() => onRunScenario(name)}
            >
              {busy === name ? 'Injecting...' : 'Inject'}
            </button>
          </div>
        ))}
      </div>

      <h4 className="ops-subtitle">Active faults</h4>
      <ul className="fault-list">
        {faultEntries.map(([service, state]) => (
          <li key={service} className="fault-item">
            <span className="service-name">{service}</span>
            {state.reachable === false && <span className="status-pill tone-danger">UNREACHABLE</span>}
            {state.fault ? (
              <>
                <span className="status-pill tone-warning">
                  {state.fault.kind} ({state.expires_in_seconds}s left)
                </span>
                <button type="button" className="btn-text-toggle" onClick={() => onClearFault(service)}>
                  Clear
                </button>
              </>
            ) : (
              state.reachable !== false && <span className="status-pill tone-success">none</span>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

export default FaultInjectionPanel;
