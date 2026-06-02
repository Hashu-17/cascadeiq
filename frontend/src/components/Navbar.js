import React from 'react';

const scenarios = [
  { id: 'api-failure', label: 'API Failure (Redis)' },
  { id: 'db-outage', label: 'DB Pool Outage' },
  { id: 'traffic-spike', label: 'Traffic Surge (Queue)' },
];

// Real recorded failures from the RCAEval benchmark, held out of training.
const replays = ['cpu', 'mem', 'disk', 'delay', 'loss', 'socket', 'code'];

const views = [
  { id: 'incidents', label: 'Incidents' },
  { id: 'services', label: 'Services & Faults' },
  { id: 'correlations', label: 'Correlations' },
];

function Navbar({ onSimulate, isSimulating, view, onViewChange, links = {}, environment }) {
  return (
    <header className="navbar">
      <div className="navbar-brand">
        <div className="brand-logo">CIQ</div>
        <div className="brand-info">
          <h2>CascadeIQ</h2>
          <span className="brand-subtitle">
            AI Incident Response {environment && environment !== 'local' ? `- ${environment}` : ''}
          </span>
        </div>
      </div>

      <nav className="view-tabs">
        {views.map(({ id, label }) => (
          <button
            key={id}
            type="button"
            className={`view-tab ${view === id ? 'active' : ''}`}
            onClick={() => onViewChange(id)}
          >
            {label}
          </button>
        ))}
      </nav>

      <div className="navbar-controls">
        <div className="ops-links">
          {Object.entries(links).map(([name, url]) => (
            <a key={name} href={url} target="_blank" rel="noreferrer" className="ops-link">
              {name}
            </a>
          ))}
        </div>
        <div className="simulation-actions">
          <span className="simulation-label">Inject Simulation:</span>
          {scenarios.map(({ id, label }) => (
            <button
              key={id}
              type="button"
              className="btn btn-simulate"
              disabled={isSimulating !== null}
              onClick={() => onSimulate(id)}
            >
              {isSimulating === id ? 'Simulating...' : label}
            </button>
          ))}
          <select
            className="replay-select"
            value=""
            disabled={isSimulating !== null}
            onChange={e => e.target.value && onSimulate(e.target.value)}
          >
            <option value="">{isSimulating?.startsWith('replay-') ? 'Replaying...' : 'RCAEval replay...'}</option>
            {replays.map(fault => (
              <option key={fault} value={`replay-${fault}`}>{fault}</option>
            ))}
          </select>
        </div>
      </div>
    </header>
  );
}

export default Navbar;
