const statusColors = {
  QUEUED: 'blue',
  SCHEDULED: 'purple',
  CLAIMED: 'amber',
  RUNNING: 'cyan',
  RETRY_WAITING: 'orange',
  COMPLETED: 'green',
  FAILED: 'red',
  DLQ: 'slate',
  CANCELLED: 'gray',
};

export function StatusBadge({ status }) {
  const color = statusColors[status] || 'gray';
  return (
    <span className={`badge ${color}`}>{status}</span>
  );
}
