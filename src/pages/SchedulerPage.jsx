import { useEffect, useMemo, useState } from 'react';
import { api } from '../api';
import { StatusBadge } from '../components/StatusBadge';

export function SchedulerPage({ jobs }) {
  const [schedules, setSchedules] = useState([]);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    const fetchSchedules = async () => {
      setLoading(true);
      try {
        const data = await api.getJobs({ page: 1, page_size: 100 });
        const recurring = (data.items || []).filter(j => j.job_type === 'recurring');
        setSchedules(recurring);
      } finally {
        setLoading(false);
      }
    };
    fetchSchedules();
  }, []);

  const childJobs = useMemo(() => {
    return [...jobs]
      .filter(j => j.job_type === 'immediate' && j.payload && j.payload.name && j.payload.name.toLowerCase().includes('recurring'))
      .sort((a, b) => new Date(b.created_at) - new Date(a.created_at))
      .slice(0, 20);
  }, [jobs]);

  const activeCount = schedules.filter(s => s.status === 'SCHEDULED').length;

  return (
    <div className="page-scheduler">
      <header className="topbar">
        <div>
          <div className="eyebrow">Scheduler</div>
          <h1>Recurring Schedules</h1>
        </div>
      </header>

      <section className="stats-grid">
        <div className="card stat-card">
          <div className="stat-label">Status</div>
          <div className="stat-value" style={{ fontSize: '1.4rem' }}>
            {activeCount > 0 ? '● RUNNING' : '○ IDLE'}
          </div>
        </div>
        <div className="card stat-card">
          <div className="stat-label">Active Schedules</div>
          <div className="stat-value">{activeCount}</div>
        </div>
        <div className="card stat-card">
          <div className="stat-label">Generated Child Jobs</div>
          <div className="stat-value">{childJobs.length}</div>
        </div>
      </section>

      <section className="card">
        <h3 className="card-title">Active Recurring Schedules</h3>
        {schedules.length > 0 ? (
          <div className="list-stack">
            {schedules.map((job) => (
              <div key={job.id} className="row-item">
                <div>
                  <div className="row-title">{(job.payload && job.payload.name) || job.job_type || job.id.slice(0, 8)}</div>
                  <div className="row-meta">
                    Cron: {job.payload && job.payload.cron_expression ? job.payload.cron_expression : '—'} •
                    Next: {job.scheduled_for ? new Date(job.scheduled_for).toLocaleString() : '—'}
                  </div>
                </div>
                <span className={`badge ${job.status.toLowerCase()}`}>{job.status}</span>
              </div>
            ))}
          </div>
        ) : (
          <div className="empty-small">No recurring schedules found</div>
        )}
      </section>

      <section className="card">
        <h3 className="card-title">Recently Generated Child Jobs</h3>
        {childJobs.length > 0 ? (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Status</th>
                  <th>Available</th>
                  <th>Created</th>
                </tr>
              </thead>
              <tbody>
                {childJobs.map((job) => (
                  <tr key={job.id}>
                    <td>{(job.payload && job.payload.name) || job.job_type || job.id.slice(0, 8)}</td>
                    <td><StatusBadge status={job.status} /></td>
                    <td>{new Date(job.available_at).toLocaleString()}</td>
                    <td>{new Date(job.created_at).toLocaleString()}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="empty-small">No generated child jobs yet</div>
        )}
      </section>
    </div>
  );
}
