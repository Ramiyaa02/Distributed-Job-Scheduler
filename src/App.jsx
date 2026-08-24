import { useEffect, useMemo, useState } from 'react';
import { api } from './api';
import { Sidebar } from './components/Sidebar';
import { OverviewPage } from './pages/OverviewPage';
import { QueuesPage } from './pages/QueuesPage';
import { JobsPage } from './pages/JobsPage';
import { WorkersPage } from './pages/WorkersPage';
import { SchedulerPage } from './pages/SchedulerPage';
import { DlqPage } from './pages/DlqPage';

const DEFAULT_STATUS_FILTER = 'all';

function App() {
  const [currentPage, setCurrentPage] = useState('overview');
  const [organizations, setOrganizations] = useState([]);
  const [projects, setProjects] = useState([]);
  const [queues, setQueues] = useState([]);
  const [workers, setWorkers] = useState([]);
  const [dlqEntries, setDlqEntries] = useState([]);
  const [jobs, setJobs] = useState([]);
  const [selectedOrganizationId, setSelectedOrganizationId] = useState('');
  const [selectedProjectId, setSelectedProjectId] = useState('');
  const [selectedQueueId, setSelectedQueueId] = useState('');
  const [overviewStats, setOverviewStats] = useState({});
  const [queueStats, setQueueStats] = useState({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [busyAction, setBusyAction] = useState('');
  const [refreshing, setRefreshing] = useState(false);
  const [lastUpdated, setLastUpdated] = useState(null);
  const [workerHealth, setWorkerHealth] = useState({});
  const [recurringStats, setRecurringStats] = useState({ count: 0, nextRun: null, lastGenerated: null });
  const [detailJobId, setDetailJobId] = useState(null);
  const [detailHistory, setDetailHistory] = useState(null);

  const queueOptions = useMemo(() => (
    queues.filter((queue) => !selectedProjectId || queue.project_id === selectedProjectId)
  ), [queues, selectedProjectId]);

  useEffect(() => {
    if (!workers.length) return;
    let cancelled = false;
    const fetchHealth = async () => {
      const results = {};
      await Promise.all(
        workers.map(async (worker) => {
          try {
            results[worker.id] = await api.getWorkerHealth(worker.id);
          } catch (e) {
            results[worker.id] = null;
          }
        })
      );
      if (!cancelled) {
        setWorkerHealth(results);
      }
    };
    fetchHealth();
    return () => {
      cancelled = true;
    };
  }, [workers]);

  useEffect(() => {
    const recurring = jobs.filter((job) => job.job_type === 'recurring' && job.status === 'SCHEDULED');
    const nextRun = recurring.length > 0 ? Math.min(...recurring.map((job) => new Date(job.scheduled_for).getTime())) : null;
    const lastGenerated = jobs.length > 0 ? Math.max(...jobs.map((job) => new Date(job.created_at).getTime())) : null;
    setRecurringStats({
      count: recurring.length,
      nextRun,
      lastGenerated,
    });
  }, [jobs]);

  const fetchOrganizations = async () => {
    const data = await api.getOrganizations();
    setOrganizations(data);
    if (!selectedOrganizationId && data.length) {
      setSelectedOrganizationId(data[0].id);
    }
  };

  const fetchProjects = async (organizationId) => {
    if (!organizationId) {
      setProjects([]);
      return;
    }
    const data = await api.getProjects(organizationId);
    const flattened = data.items || data;
    setProjects(flattened);
    if (!selectedProjectId && flattened.length) {
      setSelectedProjectId(flattened[0].id);
    }
  };

  const fetchQueues = async (projectId) => {
    if (!projectId) {
      setQueues([]);
      setSelectedQueueId('');
      return;
    }
    const data = await api.getQueues(projectId);
    const flattened = data.items || data;
    setQueues(flattened);
    if (!selectedQueueId && flattened.length) {
      setSelectedQueueId(flattened[0].id);
    }
  };

  const fetchOverview = async () => {
    const jobsResponse = await api.getJobs({ page: 1, page_size: 100 });
    const jobsList = jobsResponse.items || [];
    const summary = {
      totalJobs: jobsList.length,
      queuedJobs: jobsList.filter((job) => ['QUEUED', 'SCHEDULED', 'RETRY_WAITING'].includes(job.status)).length,
      runningJobs: jobsList.filter((job) => ['CLAIMED', 'RUNNING'].includes(job.status)).length,
      completedJobs: jobsList.filter((job) => job.status === 'COMPLETED').length,
      failedJobs: jobsList.filter((job) => ['FAILED', 'DLQ'].includes(job.status)).length,
      dlqCount: jobsList.filter((job) => job.status === 'DLQ').length,
    };

    try {
      const dlqResponse = await api.getDlq({ page: 1, page_size: 100 });
      summary.dlqCount = (dlqResponse.items || []).length;
    } catch (e) {
      summary.dlqCount = summary.dlqCount || 0;
    }
    setOverviewStats(summary);

    if (selectedQueueId) {
      try {
        const queueStatsData = await api.getQueueStats(selectedQueueId);
        setQueueStats(queueStatsData);
      } catch (err) {
        setQueueStats({});
      }
    }
  };

  const fetchWorkers = async () => {
    const data = await api.getWorkers({ page: 1, page_size: 100 });
    setWorkers(data.items || data);
  };

  const fetchDlq = async () => {
    const data = await api.getDlq({ page: 1, page_size: 100 });
    setDlqEntries(data.items || data);
  };

  const fetchJobs = async () => {
    const params = {
      page: 1,
      page_size: 100,
    };
    const data = await api.getJobs(params);
    setJobs(data.items || []);
  };

  const loadDashboard = async () => {
    setLoading(true);
    setError('');
    try {
      await Promise.all([
        fetchOrganizations(),
        fetchWorkers(),
        fetchDlq(),
      ]);
      if (selectedOrganizationId) {
        await fetchProjects(selectedOrganizationId);
      }
      if (selectedProjectId) {
        await fetchQueues(selectedProjectId);
      }
      await fetchOverview();
      await fetchJobs();
      setLastUpdated(new Date());
    } catch (err) {
      const msg = typeof err === 'string' ? err : err?.message || JSON.stringify(err);
      setError(msg || 'Unable to load dashboard data');
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  };

  const handleRetryJob = async (jobId) => {
    setBusyAction(`retry-${jobId}`);
    setError('');
    try {
      await api.retryJob(jobId);
      setDetailJobId(null);
      setDetailHistory(null);
      await fetchJobs();
      await fetchOverview();
    } catch (err) {
      const msg = typeof err === 'string' ? err : err?.message || JSON.stringify(err);
      setError(msg || 'Retry failed');
    } finally {
      setBusyAction('');
    }
  };

  const handleRefresh = async () => {
    setRefreshing(true);
    await loadDashboard();
  };

  useEffect(() => {
    if (selectedOrganizationId) {
      fetchProjects(selectedOrganizationId).catch((err) => setError(err.message));
    }
  }, [selectedOrganizationId]);

  useEffect(() => {
    if (selectedProjectId) {
      fetchQueues(selectedProjectId).catch((err) => setError(err.message));
    }
  }, [selectedProjectId]);

  useEffect(() => {
    loadDashboard();
  }, []);

  const selectedOrganization = organizations.find((org) => org.id === selectedOrganizationId) || null;
  const selectedProject = projects.find((project) => project.id === selectedProjectId) || null;
  const selectedQueue = queues.find((queue) => queue.id === selectedQueueId) || null;

  const renderPage = () => {
    switch (currentPage) {
      case 'overview':
        return (
          <OverviewPage
            overviewStats={overviewStats}
            queueStats={queueStats}
            workers={workers}
            workerHealth={workerHealth}
            recurringStats={recurringStats}
            selectedQueue={selectedQueue}
            queues={queues}
            jobs={jobs}
            onRefresh={handleRefresh}
            loading={loading}
            refreshing={refreshing}
            lastUpdated={lastUpdated}
            error={error}
          />
        );
      case 'queues':
        return (
          <QueuesPage
            queues={queues}
            selectedQueueId={selectedQueueId}
            onSelectQueue={setSelectedQueueId}
            projects={projects}
            selectedProjectId={selectedProjectId}
            workers={workers}
          />
        );
      case 'jobs':
        return (
          <JobsPage
            jobs={jobs}
            jobsMeta={{ page: 1, page_size: 100, total: jobs.length, total_pages: 1 }}
            workers={workers}
            queues={queues}
            onRetryJob={handleRetryJob}
            detailJobId={detailJobId}
            detailHistory={detailHistory}
            onSelectJob={setDetailJobId}
            busyAction={busyAction}
          />
        );
      case 'workers':
        return <WorkersPage workers={workers} />;
      case 'scheduler':
        return <SchedulerPage jobs={jobs} />;
      case 'dlq':
        return <DlqPage onRetryJob={handleRetryJob} busyAction={busyAction} />;
      default:
        return null;
    }
  };

  return (
    <div className="app-shell">
      <Sidebar
        currentPage={currentPage}
        onNavigate={setCurrentPage}
        organizations={organizations}
        projects={projects}
        queues={queues}
        selectedOrganizationId={selectedOrganizationId}
        selectedProjectId={selectedProjectId}
        selectedQueueId={selectedQueueId}
        onSelectOrganization={(id) => { setSelectedOrganizationId(id); setSelectedProjectId(''); setSelectedQueueId(''); }}
        onSelectProject={(id) => { setSelectedProjectId(id); setSelectedQueueId(''); }}
        onSelectQueue={setSelectedQueueId}
      />
      <main className="main-panel">
        {renderPage()}
      </main>
    </div>
  );
}

export default App;
