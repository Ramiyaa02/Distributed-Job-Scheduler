import { useEffect, useState } from 'react';
import { api } from '../api';
import { StatusBadge } from '../components/StatusBadge';

export function WorkersPage({ workers }) {
  const [healthMap, setHealthMap] = useState({});
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!workers.length) return;
    let cancelled = false;
    const fetch = async () => {
      setLoading(true);
      try {
        const results = {};
        await Promise.all(
          workers.map(async (w) => {
            try {
              results[w.id] = await api.getWorkerHealth(w.id);
            } catch (e) {
              results[w.id] = null;
            }
          })
        );
        if (!cancelled) setHealthMap(results);
      } finally {
        if (!cancelled) setLoading(false);
      }
    };
    fetch();
    return () => { cancelled = true; };
  }, [workers]);

  const activeWorkers = workers.filter(w => w.status === 'ACTIVE');

  return (
    <div className="page-workers">
      <header className="topbar">
        <div>
          <div className="eyebrow">Workers</div>
          <h1>Worker Health</h1>
        </div>
      </header>

      <section className="stats-grid">
        <div className="card stat-card">
          <div className="stat-label">Active Workers</div>
          <div className="stat-value">{activeWorkers.length}</div>
        </div>
        <div className="card stat-card">
          <div className="stat-label">Total Workers</div>
          <div className="stat-value">{workers.length}</div>
        </div>
      </section>

      <section className="workers-list">
        {workers.map((worker) => {
          const health = healthMap[worker.id];
          return (
            <div key={worker.id} className="worker-card">
              <div className="worker-card-header">
                <div>
                  <div className="worker-name">{worker.name || worker.external_id}</div>
                  <div className="worker-meta">
                    {health && (
                      <>
                        <span style={{ color: health.heartbeat_age_seconds > 300 ? 'var(--danger)' : 'var(--success)' }}>
                          <strong>{health.heartbeat_age_seconds > 300 ? 'STALE' : 'ACTIVE'}</strong>
                        </span>
                        <span>•</span>
                        <span>{formatAge(health.heartbeat_age_seconds)}</span>
                      </>
                    )}
                  </div>
                </div>
                <StatusBadge status={worker.status} />
              </div>
              <div className="worker-card-metrics">
                <Metric label="Claimed" value={health ? health.jobs_claimed : '—'} />
                <Metric label="Running" value={health ? health.jobs_running : '—'} />
                <Metric label="Last Heartbeat" value={worker.last_heartbeat_at ? new Date(worker.last_heartbeat_at).toLocaleString() : '—'} />
              </div>
            </div>
          );
        })}
        {workers.length === 0 && (
          <div className="state-box empty">No workers registered</div>
        )}
      </section>
    </div>
  );
}

function Metric({ label, value }) {
  return (
    <div className="mini-stat">
      <div className="mini-stat-label">{label}</div>
      <div className="mini-stat-value">{value}</div>
    </div>
  );
}

function formatAge(seconds) {
  if (seconds == null) return '—';
  if (seconds > 300) return 'STALE';
  if (seconds < 60) return `${Math.round(seconds)}s ago`;
  return `${Math.round(seconds / 60)}m ago`;
}
