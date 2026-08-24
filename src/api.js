const API_BASE = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000';

const DEV_HEADERS = {
  'X-User-Firebase-Uid': 'dashboard-user',
  'X-User-Email': 'dashboard-user@example.com',
};

async function request(path, options = {}) {
  const response = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers: {
      ...DEV_HEADERS,
      ...(options.headers || {}),
    },
  });

  let payload = null;
  const text = await response.text();
  if (text) {
    try {
      payload = JSON.parse(text);
    } catch (e) {
      // fallback: try to keep raw text
      payload = text;
    }
  }

  if (!response.ok) {
    // derive a human-friendly message from known error shapes
    let detail = 'Request failed';
    if (payload) {
      if (typeof payload === 'string') {
        detail = payload;
      } else if (payload.error) {
        if (Array.isArray(payload.error.detail)) {
          detail = payload.error.detail.map((d) => (d?.msg ? `${d.loc?.join('.')}: ${d.msg}` : JSON.stringify(d))).join('; ');
        } else if (typeof payload.error.detail === 'string') {
          detail = payload.error.detail;
        } else {
          detail = JSON.stringify(payload.error);
        }
      } else if (payload.detail) {
        detail = typeof payload.detail === 'string' ? payload.detail : JSON.stringify(payload.detail);
      } else if (payload.message) {
        detail = payload.message;
      } else {
        detail = JSON.stringify(payload);
      }
    } else {
      detail = response.statusText || detail;
    }
    throw new Error(detail);
  }

  return payload;
}

export function apiGet(path, params = {}) {
  const query = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value === undefined || value === null || value === '') return;
    query.append(key, String(value));
  });
  const suffix = query.toString() ? `?${query.toString()}` : '';
  return request(`${path}${suffix}`);
}

export function apiPost(path, body, options = {}) {
  return request(path, {
    ...options,
    method: 'POST',
    headers: {
      ...(options.headers || {}),
      'Content-Type': 'application/json',
    },
    body: body ? JSON.stringify(body) : undefined,
  });
}

export const api = {
  health: () => apiGet('/health'),
  getOrganizations: () => apiGet('/organizations'),
  getProjects: (organizationId) => apiGet('/projects', { organization_id: organizationId }),
  getQueues: (projectId) => apiGet('/queues', { project_id: projectId }),
  getJobs: (params = {}) => apiGet('/jobs', params),
  getJob: (jobId) => apiGet(`/jobs/${jobId}`),
  getJobHistory: (jobId) => apiGet(`/jobs/${jobId}/history`),
  getJobLogs: (jobId) => apiGet(`/jobs/${jobId}/logs`),
  getJobExecutions: (jobId) => apiGet(`/jobs/${jobId}/executions`),
  getWorkers: (params = {}) => apiGet('/workers', params),
  getWorkerHealth: (workerId) => apiGet(`/workers/${workerId}/health`),
  getQueueStats: (queueId) => apiGet(`/queues/${queueId}/stats`),
  getDlq: (params = {}) => apiGet('/dead-letter-queue', params),
  pauseQueue: (queueId) => apiPost(`/queues/${queueId}/pause`),
  resumeQueue: (queueId) => apiPost(`/queues/${queueId}/resume`),
  retryJob: (jobId) => apiPost(`/jobs/${jobId}/retry`),
};
