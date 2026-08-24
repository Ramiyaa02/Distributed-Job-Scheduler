import { api } from '../api';

const NAV_ITEMS = [
  { id: 'overview', label: 'Overview' },
  { id: 'queues', label: 'Queues' },
  { id: 'jobs', label: 'Jobs' },
  { id: 'workers', label: 'Workers' },
  { id: 'scheduler', label: 'Scheduler' },
  { id: 'dlq', label: 'Dead Letter Queue' },
];

export function Sidebar({ currentPage, onNavigate, organizations, projects, queues, selectedOrganizationId, selectedProjectId, selectedQueueId, onSelectOrganization, onSelectProject, onSelectQueue }) {
  return (
    <aside className="sidebar">
      <div className="brand-box">
        <div className="brand-mark">JS</div>
        <div>
          <div className="brand-name">Distributed Job Scheduler</div>
          <div className="brand-subtitle">Operations Console</div>
        </div>
      </div>

      <nav className="nav-list">
        {NAV_ITEMS.map((item) => (
          <button
            key={item.id}
            className={`nav-item ${currentPage === item.id ? 'active' : ''}`}
            onClick={() => onNavigate(item.id)}
          >
            {item.label}
          </button>
        ))}
      </nav>

      <div className="scope-panel">
        <div className="legend-title">Scope</div>
        <div className="nav-group">
          <label className="field-label">Organization</label>
          <select
            value={selectedOrganizationId}
            onChange={(event) => {
              onSelectOrganization(event.target.value);
            }}
          >
            <option value="">Select organization</option>
            {organizations.map((org) => (
              <option key={org.id} value={org.id}>{org.name}</option>
            ))}
          </select>
        </div>

        <div className="nav-group">
          <label className="field-label">Project</label>
          <select
            value={selectedProjectId}
            onChange={(event) => {
              onSelectProject(event.target.value);
            }}
          >
            <option value="">Select project</option>
            {projects.map((project) => (
              <option key={project.id} value={project.id}>{project.name}</option>
            ))}
          </select>
        </div>

        <div className="nav-group">
          <label className="field-label">Queue</label>
          <select
            value={selectedQueueId}
            onChange={(event) => {
              onSelectQueue(event.target.value);
            }}
          >
            <option value="">All queues</option>
            {queues.map((queue) => (
              <option key={queue.id} value={queue.id}>{queue.name}</option>
            ))}
          </select>
        </div>

        {(selectedOrganizationId || selectedProjectId || selectedQueueId) && (
          <div className="scope-summary">
            <ScopeItem label="Organization" value={selectedOrganizationId ? organizations.find(o => o.id === selectedOrganizationId)?.name : null} />
            <ScopeItem label="Project" value={selectedProjectId ? projects.find(p => p.id === selectedProjectId)?.name : null} />
            <ScopeItem label="Queue" value={selectedQueueId ? queues.find(q => q.id === selectedQueueId)?.name : null} />
          </div>
        )}
      </div>
    </aside>
  );
}

function ScopeItem({ label, value }) {
  return (
    <div className="scope-item">
      <span>{label}</span>
      <strong>{value || '—'}</strong>
    </div>
  );
}
