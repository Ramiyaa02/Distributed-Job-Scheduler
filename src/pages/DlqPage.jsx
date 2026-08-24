import { useEffect, useState } from 'react';
import { api } from '../api';
import { StatusBadge } from '../components/StatusBadge';

export function DlqPage({ onRetryJob, busyAction }) {
  const [entries, setEntries] = useState([]);
  const [selectedEntry, setSelectedEntry] = useState(null);
  const [detailHistory, setDetailHistory] = useState(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    const fetch = async () => {
      setLoading(true);
      try {
        const data = await api.getDlq({ page: 1, page_size: 100 });
        setEntries(data.items || []);
      } finally {
        setLoading(false);
      }
    };
    fetch();
  }, []);

  useEffect(() => {
    if (selectedEntry) {
      setDetailHistory(null);
      api.getJobHistory(selectedEntry.job_id)
        .then(setDetailHistory)
        .catch(() => setDetailHistory(null));
    }
  }, [selectedEntry]);

  return (
    <div className="page-dlq">
      <header className="topbar">
        <div>
          <div className="eyebrow">Dead Letter Queue</div>
          <h1>Failed Jobs</h1>
        </div>
      </header>

      <section className="card">
        <h3 className="card-title">Dead Letter Queue</h3>
        {entries.length > 0 ? (
          <div className="list-stack">
            {entries.map((entry) => (
              <div key={entry.id} className={`row-item dlq-entry ${selectedEntry?.id === entry.id ? 'selected' : ''}`} onClick={() => setSelectedEntry(entry)}>
                <div>
                  <div className="row-title">Job {entry.job_id.slice(0, 8)}</div>
                  <div className="row-meta">{entry.failure_reason}</div>
                </div>
                <div className="dlq-meta">
                  <span className="badge slate">Attempts {entry.attempt_count}</span>
                  <span className="row-meta">{new Date(entry.created_at).toLocaleString()}</span>
                </div>
              </div>
            ))}
          </div>
        ) : (
          <div className="state-box empty">No dead-letter entries</div>
        )}
      </section>

      {selectedEntry && detailHistory && (
        <div className="card detail-panel">
          <div className="detail-header">
            <h2>Job Detail: {selectedEntry.job_id.slice(0, 8)}</h2>
            <button className="secondary-button" onClick={() => setSelectedEntry(null)}>Close</button>
          </div>

          <div className="detail-grid">
            <div>
              <DetailItem label="Status" value={<StatusBadge status={detailHistory.job.status} />} />
              <DetailItem label="Queue" value={detailHistory.job.queue_id} />
              <DetailItem label="Attempts" value={`${detailHistory.job.current_attempt} / ${detailHistory.job.max_retries}`} />
              <DetailItem label="Failure" value={selectedEntry.failure_reason} />
            </div>
            <div>
              <DetailItem label="Worker" value={detailHistory.job.claimed_by_worker_id || '—'} />
              <DetailItem label="Moved to DLQ" value={new Date(selectedEntry.created_at).toLocaleString()} />
            </div>
          </div>

          <div className="detail-block">
            <h4>Retry History</h4>
            <div className="retry-flow">
              {detailHistory.executions.map((exec, idx) => (
                <div key={exec.id} className="retry-step">
                  <div className="retry-label">Attempt {exec.attempt_number}</div>
                  <div className="retry-status">
                    <StatusBadge status={exec.status} />
                  </div>
                  {exec.error_message && <div className="retry-error">{exec.error_message}</div>}
                </div>
              ))}
              <div className="retry-step final">
                <div className="retry-label">Result</div>
                <div className="retry-status">
                  <span className="badge slate">DLQ</span>
                </div>
                <div className="retry-error">Retries exhausted</div>
              </div>
            </div>
          </div>

          <div className="detail-block">
            <h4>Logs</h4>
            {detailHistory.logs.length > 0 ? (
              <div className="log-list">
                {detailHistory.logs.map((log) => (
                  <div key={log.id} className="log-item">
                    <span className={`badge ${log.log_level.toLowerCase()}`}>{log.log_level}</span>
                    <span>{log.message}</span>
                    <small>{new Date(log.created_at).toLocaleString()}</small>
                  </div>
                ))}
              </div>
            ) : (
              <div className="empty-small">No logs</div>
            )}
          </div>

          <div className="detail-actions">
            <button className="primary-button" onClick={() => onRetryJob(selectedEntry.job_id)} disabled={busyAction === `retry-${selectedEntry.job_id}`}>
              {busyAction === `retry-${selectedEntry.job_id}` ? 'Retrying...' : 'Retry Job'}
            </button>
          </div>
        </div>
      )}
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
