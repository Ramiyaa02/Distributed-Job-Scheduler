import { useEffect, useMemo } from 'react';
import { api } from '../api';
import { StatCard } from '../components/StatCard';
import { StatusBadge } from '../components/StatusBadge';

export function OverviewPage({ overviewStats, queueStats, workers, workerHealth, recurringStats, selectedQueue, queues, jobs, onRefresh, loading, refreshing, lastUpdated, error }) {
  const activeWorker = useMemo(() => workers.find(w => w.name === 'Developer Worker'), [workers]);

  useEffect(() => {
    onRefresh();
  }, []);

  const recentJobs = useMemo(() => {
    return [...jobs]
      .sort((a, b) => new Date(b.created_at) - new Date(a.created_at))
      .slice(0, 8);
  }, [jobs]);

  if (loading && !overviewStats.totalJobs) {
    return <div className="state-box loading">Loading overview...</div>;
  }

  return (
    <div className="page-overview">
      <header className="topbar">
        <div>
          <div className="eyebrow">Overview</div>
          <h1>System Health</h1>
        </div>
        <div className="refresh-area">
          <button className="primary-button" onClick={onRefresh} disabled={loading || refreshing}>
            {refreshing || loading ? 'Refreshing...' : 'Refresh'}
          </button>
          {lastUpdated && (
            <div className="last-updated">Last updated: {new Date(lastUpdated).toLocaleString()}</div>
          )}
        </div>
      </header>

      {error && <div className="state-box error">{error}</div>}

      <section className="stats-grid">
        <StatCard label="Total Jobs" value={overviewStats.totalJobs ?? 0} tone="default" />
        <StatCard label="Queued" value={overviewStats.queuedJobs ?? 0} tone="blue" />
        <StatCard label="Running" value={overviewStats.runningJobs ?? 0} tone="cyan" />
        <StatCard label="Completed" value={overviewStats.completedJobs ?? 0} tone="green" />
        <StatCard label="Failed" value={overviewStats.failedJobs ?? 0} tone="red" />
        <StatCard label="DLQ" value={overviewStats.dlqCount ?? 0} tone="slate" />
      </section>

      <section className="cards-grid three-col">
        <div className="card">
          <h3 className="card-title">Queue Health</h3>
          {selectedQueue ? (
            <div className="metrics-list">
              <MetricRow label="Queue" value={selectedQueue.name} />
              <MetricRow label="Description" value={selectedQueue.description} />
              <MetricRow label="Queued" value={queueStats.queued_count ?? 0} />
              <MetricRow label="Running" value={queueStats.running_count ?? 0} />
              <MetricRow label="Concurrency" value={selectedQueue.concurrency_limit ?? 1} />
              <MetricRow label="Paused" value={selectedQueue.is_paused ? 'Yes' : 'No'} />
              <MetricRow label="Retry Policy" value={queueStats.retry_policy_name || '—'} />
              <MetricRow label="Max Retries" value={queueStats.max_retries ?? '—'} />
              <MetricRow label="Backoff" value={queueStats.backoff_strategy || '—'} />
            </div>
          ) : (
            <div className="empty-small">Select a queue to view health metrics</div>
          )}
        </div>

        <div className="card">
          <h3 className="card-title">Worker Health</h3>
          {activeWorker && workerHealth[activeWorker.id] ? (
            <div className="worker-summary">
              <div className="worker-name">{activeWorker.name || activeWorker.external_id}</div>
              <HealthIndicator age={workerHealth[activeWorker.id].heartbeat_age_seconds} />
              <div className="worker-metrics">
                <MetricRow label="Heartbeat" value={formatAge(workerHealth[activeWorker.id].heartbeat_age_seconds)} />
                <MetricRow label="Claimed" value={workerHealth[activeWorker.id].jobs_claimed} />
                <MetricRow label="Running" value={workerHealth[activeWorker.id].jobs_running} />
                <MetricRow label="Queue" value={queues.find(q => q.id === activeWorker.queue_id)?.name || '—'} />
              </div>
            </div>
          ) : (
            <div className="empty-small">No worker health data</div>
          )}
        </div>

        <div className="card">
          <h3 className="card-title">Scheduler</h3>
          <div className="metrics-list">
            <MetricRow label="Status" value={recurringStats.count > 0 ? 'RUNNING' : 'IDLE'} />
            <MetricRow label="Active Schedules" value={recurringStats.count} />
            <MetricRow label="Next Run" value={recurringStats.nextRun ? new Date(recurringStats.nextRun).toLocaleString() : '—'} />
            <MetricRow label="Last Generated" value={recurringStats.lastGenerated ? new Date(recurringStats.lastGenerated).toLocaleString() : '—'} />
          </div>
        </div>
      </section>

      <section className="card">
        <h3 className="card-title">Recent Activity</h3>
        <div className="activity-list">
          {recentJobs.map((job) => (
            <div key={job.id} className="activity-item">
              <span className="activity-time">{formatTime(job.created_at)}</span>
              <StatusBadge status={job.status} />
              <span className="activity-name">{(job.payload && job.payload.name) || job.job_type || job.id.slice(0, 8)}</span>
              <span className="activity-meta">{(job.payload && job.payload.kind) || job.job_type}</span>
            </div>
          ))}
          {recentJobs.length === 0 && (
            <div className="empty-small">No recent activity</div>
          )}
        </div>
      </section>
    </div>
  );
}

function MetricRow({ label, value }) {
  return (
    <div className="metric-row">
      <span>{label}</span>
      <strong>{value ?? '—'}</strong>
    </div>
  );
}

function HealthIndicator({ age }) {
  const isStale = age > 300;
  const label = isStale ? 'STALE' : 'ACTIVE';
  const color = isStale ? 'var(--danger)' : 'var(--success)';
  return (
    <div className="health-indicator" style={{ color }}>
      <span className="health-dot" style={{ background: color }} />
      <strong>{label}</strong>
    </div>
  );
}

function formatAge(seconds) {
  if (seconds == null) return '—';
  if (seconds > 300) return 'STALE';
  if (seconds < 60) return `${Math.round(seconds)}s ago`;
  return `${Math.round(seconds / 60)}m ago`;
}

function formatTime(value) {
  if (!value) return '';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '';
  return date.toLocaleTimeString();
}
