import { useEffect, useState } from 'react';
import { api } from '../api';
import { StatusBadge } from '../components/StatusBadge';

export function QueuesPage({ queues, selectedQueueId, onSelectQueue, projects, selectedProjectId, workers }) {
  const [queueStatsMap, setQueueStatsMap] = useState({});
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    const fetchStats = async () => {
      if (!queues.length) return;
      setLoading(true);
      try {
        const results = {};
        await Promise.all(
          queues.map(async (queue) => {
            try {
              results[queue.id] = await api.getQueueStats(queue.id);
            } catch (e) {
              results[queue.id] = null;
            }
          })
        );
        setQueueStatsMap(results);
      } finally {
        setLoading(false);
      }
    };
    fetchStats();
  }, [queues]);

  return (
    <div className="page-queues">
      <header className="topbar">
        <div>
          <div className="eyebrow">Queues</div>
          <h1>Queue Management</h1>
        </div>
      </header>

      <section className="queues-list">
        {queues.map((queue) => {
          const stats = queueStatsMap[queue.id];
          const workerCount = workers.filter(w => w.queue_id === queue.id).length;
          return (
            <div key={queue.id} className={`queue-detail-card ${selectedQueueId === queue.id ? 'selected' : ''}`}>
              <div className="queue-detail-header">
                <div>
                  <div className="queue-name">{queue.name}</div>
                  {queue.description && <div className="queue-description">{queue.description}</div>}
                  <div className="queue-meta">
                    Priority <strong>{queue.priority}</strong> • Concurrency <strong>{queue.concurrency_limit}</strong>
                  </div>
                </div>
                <div className="queue-actions">
                  <button
                    className="secondary-button"
                    onClick={() => onSelectQueue(queue.id)}
                  >
                    Select
                  </button>
                  <QueueToggleButton queueId={queue.id} isPaused={queue.is_paused} />
                </div>
              </div>

              {stats && (
                <div className="queue-stats-grid">
                  <Stat label="Queued" value={stats.queued_count ?? 0} />
                  <Stat label="Running" value={stats.running_count ?? 0} />
                  <Stat label="Completed" value={stats.completed_count ?? 0} />
                  <Stat label="Failed" value={stats.failed_count ?? 0} />
                  <Stat label="Throughput (24h)" value={stats.throughput_24h ?? 0} />
                  <Stat label="Workers" value={workerCount} />
                  <Stat label="Retry Policy" value={stats.retry_policy_name || '—'} />
                  <Stat label="Max Retries" value={stats.max_retries ?? '—'} />
                  <Stat label="Backoff" value={stats.backoff_strategy || '—'} />
                </div>
              )}
            </div>
          );
        })}
        {queues.length === 0 && (
          <div className="state-box empty">No queues found</div>
        )}
      </section>
    </div>
  );
}

function QueueToggleButton({ queueId, isPaused }) {
  const [busy, setBusy] = useState(false);
  const [current, setCurrent] = useState(isPaused);

  const toggle = async () => {
    setBusy(true);
    try {
      if (current) {
        await api.resumeQueue(queueId);
      } else {
        await api.pauseQueue(queueId);
      }
      setCurrent(!current);
    } finally {
      setBusy(false);
    }
  };

  return (
    <button
      className="secondary-button"
      onClick={toggle}
      disabled={busy}
    >
      {busy ? (current ? 'Resuming...' : 'Pausing...') : (current ? 'Resume' : 'Pause')}
    </button>
  );
}

function Stat({ label, value }) {
  return (
    <div className="mini-stat">
      <div className="mini-stat-label">{label}</div>
      <div className="mini-stat-value">{value ?? 0}</div>
    </div>
  );
}
