import { useEffect, useState, useMemo } from 'react';
import { api } from '../api';
import { StatusBadge } from '../components/StatusBadge';

const DEFAULT_STATUS_FILTER = 'all';
const PAGE_SIZE_OPTIONS = [10, 25, 50, 100];

export function JobsPage({ jobs, jobsMeta, workers, queues, onRetryJob, detailJobId, detailHistory, onSelectJob, busyAction }) {
  const [statusFilter, setStatusFilter] = useState(DEFAULT_STATUS_FILTER);
  const [jobsPage, setJobsPage] = useState(1);
  const [jobsPageSize, setJobsPageSize] = useState(10);
  const [localJobs, setLocalJobs] = useState(jobs);
  const [localMeta, setLocalMeta] = useState(jobsMeta);
  const [localDetailId, setLocalDetailId] = useState(detailJobId);
  const [localDetailHistory, setLocalDetailHistory] = useState(detailHistory);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    setLocalJobs(jobs);
    setLocalMeta(jobsMeta);
  }, [jobs, jobsMeta]);

  useEffect(() => {
    setLocalDetailId(detailJobId);
  }, [detailJobId]);

  useEffect(() => {
    if (localDetailId) {
      setLocalDetailHistory(null);
      api.getJobHistory(localDetailId)
        .then(setLocalDetailHistory)
        .catch(() => setLocalDetailHistory(null));
    }
  }, [localDetailId]);

  useEffect(() => {
    const fetch = async () => {
      setLoading(true);
      try {
        const params = {
          page: jobsPage,
          page_size: jobsPageSize,
          status: statusFilter === DEFAULT_STATUS_FILTER ? undefined : statusFilter,
        };
        const data = await api.getJobs(params);
        setLocalJobs(data.items || []);
        setLocalMeta(data);
      } finally {
        setLoading(false);
      }
    };
    fetch();
  }, [statusFilter, jobsPage, jobsPageSize]);

  return (
    <div className="page-jobs">
      <header className="topbar">
        <div>
          <div className="eyebrow">Jobs</div>
          <h1>Job Explorer</h1>
        </div>
      </header>

      <section className="card">
        <div className="inline-controls">
          <select value={statusFilter} onChange={(e) => { setStatusFilter(e.target.value); setJobsPage(1); }}>
            <option value="all">All statuses</option>
            <option value="QUEUED">QUEUED</option>
            <option value="SCHEDULED">SCHEDULED</option>
            <option value="CLAIMED">CLAIMED</option>
            <option value="RUNNING">RUNNING</option>
            <option value="RETRY_WAITING">RETRY_WAITING</option>
            <option value="COMPLETED">COMPLETED</option>
            <option value="FAILED">FAILED</option>
            <option value="DLQ">DLQ</option>
          </select>
          <select value={jobsPageSize} onChange={(e) => { setJobsPageSize(Number(e.target.value)); setJobsPage(1); }}>
            {PAGE_SIZE_OPTIONS.map((size) => (
              <option key={size} value={size}>{size} per page</option>
            ))}
          </select>
        </div>

        {localJobs.length ? (
          <>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Name</th>
                    <th>Status</th>
                    <th>Type</th>
                    <th>Queue</th>
                    <th>Priority</th>
                    <th>Available</th>
                    <th>Attempt</th>
                    <th>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {localJobs.map((job) => (
                    <tr key={job.id}>
                      <td>
                        <button className="link-button" onClick={() => { setLocalDetailId(job.id); onSelectJob(job.id); }}>
                          {(job.payload && job.payload.name) ? job.payload.name : (job.job_type || job.id.slice(0, 8))}
                        </button>
                      </td>
                      <td><StatusBadge status={job.status} /></td>
                      <td>{job.job_type || '—'}</td>
                      <td>{queues.find((q) => q.id === job.queue_id)?.name || job.queue_id}</td>
                      <td><PriorityCell value={job.priority} /></td>
                      <td>{formatDateTime(job.available_at)}</td>
                      <td>{job.current_attempt}</td>
                      <td>
                        {job.status === 'DLQ' || job.status === 'FAILED' ? (
                          <button className="secondary-button" onClick={() => onRetryJob(job.id)} disabled={busyAction === `retry-${job.id}`}>
                            {busyAction === `retry-${job.id}` ? 'Retrying...' : 'Retry'}
                          </button>
                        ) : (
                          <button className="secondary-button" onClick={() => { setLocalDetailId(job.id); onSelectJob(job.id); }}>Details</button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="pagination-row">
              <button className="secondary-button" disabled={jobsPage <= 1} onClick={() => setJobsPage((p) => Math.max(1, p - 1))}>Prev</button>
              <span>Page {localMeta.page || 1} / {localMeta.total_pages || 1}</span>
              <button className="secondary-button" disabled={jobsPage >= (localMeta.total_pages || 1)} onClick={() => setJobsPage((p) => Math.min(localMeta.total_pages || p, p + 1))}>Next</button>
            </div>
            <div className="jobs-summary">
              <small>Showing {((localMeta.page - 1) * localMeta.page_size) + 1} - {Math.min(localMeta.page * localMeta.page_size, localMeta.total)} of {localMeta.total} jobs</small>
            </div>
          </>
        ) : (
          <div className="state-box empty">No jobs match the current filters</div>
        )}
      </section>

      {localDetailId && localDetailHistory && (
        <JobDetailPanel history={localDetailHistory} workers={workers} queues={queues} onRetry={onRetryJob} busyAction={busyAction} onClose={() => { setLocalDetailId(null); onSelectJob(null); }} />
      )}
    </div>
  );
}

function JobDetailPanel({ history, workers, queues, onRetry, busyAction, onClose }) {
  const job = history.job;
  const queueName = queues.find((q) => q.id === job.queue_id)?.name || job.queue_id;
  const workerName = job.claimed_by_worker_id
    ? (workers.find((w) => w.id === job.claimed_by_worker_id)?.name || workers.find((w) => w.id === job.claimed_by_worker_id)?.external_id || job.claimed_by_worker_id)
    : '—';

  return (
    <div className="job-detail-overlay">
      <div className="card detail-panel">
        <div className="detail-header">
          <h2>Job Detail: {job.id.slice(0, 8)}</h2>
          <button className="secondary-button" onClick={onClose}>Close</button>
        </div>

        <div className="detail-grid">
          <div>
            <DetailItem label="Status" value={<StatusBadge status={job.status} />} />
            <DetailItem label="Type" value={job.job_type} />
            <DetailItem label="Queue" value={queueName} />
            <DetailItem label="Priority" value={job.priority} />
            <DetailItem label="Available" value={formatDateTime(job.available_at)} />
            <DetailItem label="Scheduled" value={formatDateTime(job.scheduled_for)} />
          </div>
          <div>
            <DetailItem label="Attempts" value={`${job.current_attempt} / ${job.max_retries}`} />
            <DetailItem label="Worker" value={workerName} />
            <DetailItem label="Created" value={formatDateTime(job.created_at)} />
            <DetailItem label="Updated" value={formatDateTime(job.updated_at)} />
          </div>
        </div>

        <div className="detail-block">
          <h4>Payload</h4>
          <pre>{JSON.stringify(job.payload, null, 2)}</pre>
        </div>

        {history.executions.length > 0 && (
          <div className="detail-block">
            <h4>Execution Timeline</h4>
            <div className="timeline">
              {history.executions.map((exec) => (
                <div key={exec.id} className={`timeline-item ${exec.status.toLowerCase()}`}>
                  <div className="timeline-marker" />
                  <div className="timeline-content">
                    <div className="timeline-title">Attempt {exec.attempt_number} — {exec.status}</div>
                    <div className="timeline-meta">
                      Started: {formatDateTime(exec.started_at)} • Duration: {exec.duration_ms}ms
                    </div>
                    {exec.error_message && (
                      <div className="timeline-error">{exec.error_message}</div>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}

        <div className="detail-block">
          <h4>Execution History</h4>
          {history.executions.length ? (
            <div className="list-stack">
              {history.executions.map((execution) => (
                <div key={execution.id} className="row-item">
                  <div>
                    <div className="row-title">Attempt {execution.attempt_number}</div>
                    <div className="row-meta">{execution.status} • {formatDateTime(execution.started_at)}</div>
                  </div>
                  <StatusBadge status={execution.status} />
                </div>
              ))}
            </div>
          ) : <div className="empty-small">No execution history</div>}
        </div>

        <div className="detail-block">
          <h4>Logs</h4>
          {history.logs.length ? (
            <div className="log-list">
              {history.logs.map((log) => (
                <div key={log.id} className="log-item">
                  <span className={`badge ${log.log_level.toLowerCase()}`}>{log.log_level}</span>
                  <span>{log.message}</span>
                  <small>{formatDateTime(log.created_at)}</small>
                </div>
              ))}
            </div>
          ) : <div className="empty-small">No logs yet</div>}
        </div>

        <div className="detail-actions">
          {(job.status === 'DLQ' || job.status === 'FAILED') && (
            <button className="primary-button" onClick={() => onRetry(job.id)} disabled={busyAction === `retry-${job.id}`}>
              {busyAction === `retry-${job.id}` ? 'Retrying...' : 'Retry job'}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

function DetailItem({ label, value }) {
  return (
    <div className="detail-item">
      <span>{label}</span>
      <strong>{value || '—'}</strong>
    </div>
  );
}

function PriorityCell({ value }) {
  const label = value >= 180 ? 'HIGH' : value >= 100 ? 'NORMAL' : 'LOW';
  const tone = value >= 180 ? 'red' : value >= 100 ? 'blue' : 'gray';
  return (
    <span className={`priority-cell priority-${tone}`}>
      <span className="priority-value">{value}</span>
      <span className="priority-label">{label}</span>
    </span>
  );
}

function formatDateTime(value) {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString();
}
