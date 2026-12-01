import { useEffect, useRef } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import {
  getMetrics,
  getHealth,
  getLiveCallsCount,
  getLiveCallsDetails,
  hangupLiveCall,
  getIvrMode,
  updateIvrMode,
} from '../services/callService';
import { getActiveCampaigns } from '../services/campaignService';
import { usePolling } from '../hooks/usePolling';
import { POLL_INTERVALS } from '../utils/constants';
import DashboardStats from '../components/dashboard/DashboardStats';
import CampaignStatusWidget from '../components/dashboard/CampaignStatusWidget';
import LiveCallsTableWidget from '../components/dashboard/LiveCallsTableWidget';
import IncomingLiveCallsTableWidget from '../components/dashboard/IncomingLiveCallsTableWidget';
import LoadingSpinner from '../components/common/LoadingSpinner';
import toast from 'react-hot-toast';
import { getSystemLoad } from '../services/systemService';

const Dashboard = () => {
  const { data: metrics, refetch: refetchMetrics } = useQuery({
    queryKey: ['metrics'],
    queryFn: getMetrics,
  });

  const { data: health, refetch: refetchHealth } = useQuery({
    queryKey: ['health'],
    queryFn: getHealth,
  });

  const { data: activeCampaigns, refetch: refetchCampaigns } = useQuery({
    queryKey: ['activeCampaigns'],
    queryFn: getActiveCampaigns,
  });

  const { data: liveCallsCountData, refetch: refetchLiveCallsCount } = useQuery({
    queryKey: ['liveCallsCount'],
    queryFn: getLiveCallsCount,
    refetchInterval: 3000,
    refetchOnWindowFocus: false,
    staleTime: 0,
  });

  const { data: liveCallsData, refetch: refetchLiveCallsData } = useQuery({
    queryKey: ['liveCallsDetails'],
    queryFn: getLiveCallsDetails,
    refetchInterval: 3000,
    refetchOnWindowFocus: false,
    staleTime: 0,
  });

  const { data: ivrModeData, refetch: refetchIvrMode } = useQuery({
    queryKey: ['ivrMode'],
    queryFn: getIvrMode,
  });

  const { data: systemLoadData, refetch: refetchSystemLoad } = useQuery({
    queryKey: ['systemLoad'],
    queryFn: getSystemLoad,
    refetchInterval: 5000,
    refetchOnWindowFocus: false,
    retry: false,
  });

  const lastDbAlertAtRef = useRef(0);
  const dbIssueActiveRef = useRef(false);

  const hangupMutation = useMutation({
    mutationFn: (callSid) => hangupLiveCall(callSid),
    onSuccess: () => {
      refetchLiveCallsData();
      refetchLiveCallsCount();
      refetchMetrics();
    },
  });

  const ivrModeMutation = useMutation({
    mutationFn: (mode) => updateIvrMode(mode),
    onSuccess: (data) => {
      toast.success(`Mode changed to ${data?.mode === 'ivr' ? 'IVR' : 'Bot'}`);
      refetchIvrMode();
    },
    onError: (error) => {
      toast.error(error.message || 'Failed to update mode');
    },
  });

  usePolling(() => {
    refetchMetrics();
    refetchHealth();
    refetchCampaigns();
    refetchLiveCallsCount();
    refetchLiveCallsData();
    refetchIvrMode();
    refetchSystemLoad();
  }, POLL_INTERVALS.DASHBOARD_METRICS);

  useEffect(() => {
    const now = Date.now();
    const alertIntervalMs = 5 * 60 * 1000; // every 5 min
    const pool = metrics?.database?.connection_pool || {};
    const utilization = Number(pool.utilization_percent || 0);
    const status = String(metrics?.system?.status || '').toLowerCase();
    const hasDbIssue = utilization >= 90 || status === 'warning';

    if (!hasDbIssue) {
      // Issue resolved: stop alerts and allow immediate alert if issue appears again.
      dbIssueActiveRef.current = false;
      lastDbAlertAtRef.current = 0;
      return;
    }
    dbIssueActiveRef.current = true;
    if (now - lastDbAlertAtRef.current < alertIntervalMs) {
      return;
    }
    lastDbAlertAtRef.current = now;
    toast.error(`DB pool alert: ${utilization}% utilized. Check DB metrics/pooling.`, {
      duration: 5000,
    });
  }, [metrics]);

  if (!metrics && !health) {
    return (
      <div className="flex justify-center items-center h-64">
        <LoadingSpinner size="lg" />
      </div>
    );
  }

  const outboundCallsCount =
    liveCallsCountData?.outbound_live_calls ??
    liveCallsData?.outbound_count ??
    0;
  const incomingCallsCount =
    liveCallsCountData?.incoming_live_calls ??
    liveCallsData?.incoming_count ??
    0;
  const incomingRedisQueued = liveCallsCountData?.incoming_redis_queued;
  const outboundRedisQueued = liveCallsCountData?.outbound_redis_queued;

  return (
    <div className="space-y-4">
      <div className="app-page-header">
        <h2 className="app-page-title">Dashboard</h2>
        <p className="app-page-subtitle">
          Real-time system metrics and campaign overview
        </p>
      </div>

      <DashboardStats
        metrics={metrics}
        health={health}
        outboundCallsCount={outboundCallsCount}
        incomingCallsCount={incomingCallsCount}
        incomingRedisQueued={incomingRedisQueued}
        outboundRedisQueued={outboundRedisQueued}
        activeCampaigns={activeCampaigns}
        ivrMode={ivrModeData?.mode || 'bot'}
        ivrUpdating={ivrModeMutation.isPending}
        onChangeIvrMode={(mode) => ivrModeMutation.mutate(mode)}
        systemLoad={systemLoadData}
      />

      <CampaignStatusWidget campaigns={activeCampaigns} />

      <IncomingLiveCallsTableWidget
        liveCalls={liveCallsData}
        onHangup={(callSid) => hangupMutation.mutate(callSid)}
        hangingUpCallSid={hangupMutation.isPending ? hangupMutation.variables : null}
      />

      <LiveCallsTableWidget
        liveCalls={liveCallsData}
        onHangup={(callSid) => hangupMutation.mutate(callSid)}
        hangingUpCallSid={hangupMutation.isPending ? hangupMutation.variables : null}
      />
    </div>
  );
};

export default Dashboard;
