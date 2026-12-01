import { useEffect, useMemo, useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import toast from 'react-hot-toast';
import { format } from 'date-fns';
import LiveKitMonitorModal from '../components/common/LiveKitMonitorModal';
import { getIncomingLiveCalls, hangupIncomingCall } from '../services/incomingCallService';
import { getLiveKitMonitorToken } from '../services/callService';
import {
  getIncomingIvrMode,
  updateIncomingIvrMode,
  getIncomingRecordingMode,
  updateIncomingRecordingMode,
} from '../services/incomingCallService';

const formatDurationHMS = (value) => {
  const totalSeconds = Number(value);
  if (!Number.isFinite(totalSeconds) || totalSeconds < 0) return '00:00:00';
  const sec = Math.floor(totalSeconds);
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = sec % 60;
  const pad = (n) => String(n).padStart(2, '0');
  return `${pad(h)}:${pad(m)}:${pad(s)}`;
};

const MOCK_INCOMING = {
  timestamp: new Date().toISOString(),
  count: 4,
  records: [
  //   {
  //     call_sid: 'IN_MOCK_0001',
  //     caller_number: '+1 555 010 4411',
  //     did_number: '+1 555 010 9001',
  //     handler: 'ivr',
  //     stage: 'ringing',
  //     started_at: new Date(Date.now() - 22_000).toISOString(),
  //     room_name: 'inbound-9001-0001',
  //     recording_enabled: true,
  //   },
  //   {
  //     call_sid: 'IN_MOCK_0002',
  //     caller_number: '+1 555 010 7788',
  //     did_number: '+1 555 010 9001',
  //     handler: 'bot',
  //     stage: 'in_bot',
  //     started_at: new Date(Date.now() - 2 * 60_000 - 14_000).toISOString(),
  //     room_name: 'inbound-9001-0002',
  //     recording_enabled: true,
  //   },
  //   {
  //     call_sid: 'IN_MOCK_0003',
  //     caller_number: '+1 555 010 1122',
  //     did_number: '+1 555 010 9002',
  //     handler: 'ivr',
  //     stage: 'in_ivr',
  //     started_at: new Date(Date.now() - 54_000).toISOString(),
  //     room_name: 'inbound-9002-0003',
  //     recording_enabled: false,
  //   },
  //   {
  //     call_sid: 'IN_MOCK_0004',
  //     caller_number: '+1 555 010 3344',
  //     did_number: '+1 555 010 9003',
  //     handler: 'bot',
  //     stage: 'ended',
  //     started_at: new Date(Date.now() - 12 * 60_000).toISOString(),
  //     duration_seconds: 185,
  //     room_name: 'inbound-9003-0004',
  //     recording_enabled: true,
  //   },
  ],
};

const ICONS = {
  active: (
    <svg className="h-6 w-6" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M3 8l7.89 5.26L3 18V8z" />
      <path d="M14 7h7v10h-7" />
      <path d="M14 17l7-5" />
      <path d="M10 5v14" />
    </svg>
  ),
  queue: (
    <svg className="h-6 w-6" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2" fill="none" strokeLinecap="round" strokeLinejoin="round">
      <path d="M4 7h16" />
      <path d="M4 11h12" />
      <path d="M4 15h8" />
      <path d="M4 19h4" />
    </svg>
  ),
  mode: (
    <svg className="h-6 w-6" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2" fill="none" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="12" cy="12" r="3" />
      <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l0 0a2 2 0 1 1-2.83 2.83l0 0A1.65 1.65 0 0 0 15 19.4" />
      <path d="M4.6 9a1.65 1.65 0 0 0-.33-1.82l0 0a2 2 0 1 1 2.83-2.83l0 0A1.65 1.65 0 0 0 9 4.6" />
    </svg>
  ),
  recording: (
    <svg className="h-6 w-6" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2" fill="none" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="12" cy="12" r="6" />
      <circle cx="12" cy="12" r="2" fill="currentColor" stroke="none" />
    </svg>
  ),
  dummy: (
    <svg className="h-6 w-6" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2" fill="none" strokeLinecap="round" strokeLinejoin="round">
      <path d="M3 3h18v18H3z" />
      <path d="M8 12h8" />
    </svg>
  ),
};

const StatIcon = ({ name, className }) => {
  const common = `h-6 w-6 ${className || ''}`.trim();
  switch (name) {
    case 'phone':
      return (
        <svg className={common} viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <path
            d="M6.6 10.8c1.4 2.7 3.9 5.2 6.6 6.6l2.2-2.2c.3-.3.7-.4 1.1-.3 1.2.4 2.5.6 3.8.6.6 0 1 .4 1 1V20c0 .6-.4 1-1 1C10.8 21 3 13.2 3 3c0-.6.4-1 1-1h3.1c.6 0 1 .4 1 1 0 1.3.2 2.6.6 3.8.1.4 0 .8-.3 1.1L6.6 10.8Z"
            fill="currentColor"
          />
        </svg>
      );
    case 'queue':
      return (
        <svg className={common} viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <path d="M7 6h14v2H7V6Zm0 5h14v2H7v-2Zm0 5h14v2H7v-2Z" fill="currentColor" />
          <path d="M3 6h2v2H3V6Zm0 5h2v2H3v-2Zm0 5h2v2H3v-2Z" fill="currentColor" opacity="0.9" />
        </svg>
      );
    case 'dial':
      return (
        <svg className={common} viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <path
            d="M12 2a10 10 0 1 0 10 10A10.01 10.01 0 0 0 12 2Zm0 2a8 8 0 0 1 7.75 6H4.25A8 8 0 0 1 12 4Zm0 16a8 8 0 0 1-7.75-6h15.5A8 8 0 0 1 12 20Z"
            fill="currentColor"
            opacity="0.9"
          />
          <path
            d="M12 7a1 1 0 0 1 1 1v3.2l2.1 1.2a1 1 0 1 1-1 1.74l-2.6-1.5A1 1 0 0 1 11 12V8a1 1 0 0 1 1-1Z"
            fill="currentColor"
          />
        </svg>
      );
    case 'rec':
      return (
        <svg className={common} viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <path
            d="M12 21a9 9 0 1 0-9-9 9 9 0 0 0 9 9Z"
            fill="currentColor"
            opacity="0.25"
          />
          <path d="M12 16a4 4 0 1 0-4-4 4 4 0 0 0 4 4Z" fill="currentColor" />
        </svg>
      );
    case 'list':
      return (
        <svg className={common} viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <path d="M4 7h3v3H4V7Zm0 7h3v3H4v-3Zm5-7h11v3H9V7Zm0 7h11v3H9v-3Z" fill="currentColor" />
        </svg>
      );
    default:
      return <span className={common} aria-hidden="true">•</span>;
  }
};

const IncomingCalls = () => {
  const [callerSearch, setCallerSearch] = useState('');
  const [didFilter, setDidFilter] = useState('');
  const [handlerFilter, setHandlerFilter] = useState('');
  const [stageFilter, setStageFilter] = useState('');
  const [nowMs, setNowMs] = useState(() => Date.now());
  const [mode, setMode] = useState('bot');
  const [recordingEnabled, setRecordingEnabled] = useState(true);

  useEffect(() => {
    const id = setInterval(() => setNowMs(Date.now()), 1000);
    return () => clearInterval(id);
  }, []);

  const incomingQuery = useQuery({
    queryKey: ['incomingLiveCalls'],
    queryFn: getIncomingLiveCalls,
    refetchInterval: 3000,
    refetchOnWindowFocus: false,
    retry: false,
  });
  const { data: ivrModeData, refetch: refetchIvrMode } = useQuery({
    queryKey: ['incomingIvrMode'],
    queryFn: getIncomingIvrMode,
  });
  const { data: recordingModeData, refetch: refetchRecordingMode } = useQuery({
    queryKey: ['incomingRecordingMode'],
    queryFn: getIncomingRecordingMode,
  });
  const incomingData = incomingQuery.data?.records ? incomingQuery.data : MOCK_INCOMING;
  const usingMock = !incomingQuery.data && incomingQuery.isError;
  const rows = incomingData?.records || [];

  const hangupMutation = useMutation({
    mutationFn: (callSid) => hangupIncomingCall(callSid),
    onSuccess: () => {
      toast.success('Call hangup requested');
      incomingQuery.refetch();
    },
    onError: (error) => {
      toast.error(error?.message || 'Failed to hangup call');
    },
  });

  const didOptions = useMemo(() => {
    const seen = new Set();
    const options = [];
    rows.forEach((r) => {
      const did = String(r.did_number || '').trim();
      if (!did || seen.has(did)) return;
      seen.add(did);
      options.push(did);
    });
    return options.sort();
  }, [rows]);

  const ivrModeMutation = useMutation({
    mutationFn: (value) => updateIncomingIvrMode(value),
    onSuccess: (data) => {
      toast.success(`Mode changed to ${data?.mode === 'ivr' ? 'IVR' : 'Bot'}`);
      setMode(data?.mode || 'bot');
      refetchIvrMode();
    },
    onError: (error) => {
      toast.error(error?.message || 'Failed to update mode');
    },
  });

  const recordingModeMutation = useMutation({
    mutationFn: (value) => updateIncomingRecordingMode(value),
    onSuccess: (data) => {
      if (typeof data?.recording_enabled === 'boolean') {
        toast.success(`Recording ${data.recording_enabled ? 'enabled' : 'disabled'}`);
        setRecordingEnabled(data.recording_enabled);
      }
      refetchRecordingMode();
    },
    onError: (error) => {
      toast.error(error?.message || 'Failed to update recording mode');
    },
  });

  useEffect(() => {
    if (ivrModeData?.mode) {
      setMode(ivrModeData.mode);
    }
  }, [ivrModeData]);

  useEffect(() => {
    if (typeof recordingModeData?.recording_enabled === 'boolean') {
      setRecordingEnabled(recordingModeData.recording_enabled);
    }
  }, [recordingModeData]);

  const getLiveDurationSeconds = (row) => {
    const stage = String(row.stage || '').toLowerCase();
    const base = Number(row.duration_seconds || 0);
    if (stage === 'ended') return base;
    const startedMs = row.started_at ? Date.parse(row.started_at) : NaN;
    if (!Number.isFinite(startedMs)) return base;
    return Math.max(0, Math.floor((nowMs - startedMs) / 1000));
  };

  const filteredRows = useMemo(() => {
    const needle = callerSearch.trim().toLowerCase();
    return rows.filter((r) => {
      const caller = String(r.caller_number || '').toLowerCase();
      const did = String(r.did_number || '');
      const handler = String(r.handler || '').toLowerCase();
      const stage = String(r.stage || '').toLowerCase();

      if (needle && !caller.includes(needle)) return false;
      if (didFilter && did !== didFilter) return false;
      if (handlerFilter && handler !== handlerFilter) return false;
      if (stageFilter && stage !== stageFilter) return false;
      return true;
    });
  }, [rows, callerSearch, didFilter, handlerFilter, stageFilter]);

  const stats = useMemo(() => {
    const stageOf = (value) => String(value || '').toLowerCase();
    const active = rows.filter((r) => stageOf(r.stage) !== 'ended').length;
    const queue = rows.filter((r) => ['ringing', 'queue'].includes(stageOf(r.stage)) || String(r.call_status || '').toLowerCase() === 'queued').length;
    const modeLabel = mode === 'ivr' ? 'IVR' : 'Bot';
    const recordingLabel = recordingEnabled ? 'Recording ON' : 'Recording OFF';
    return {
      active,
      queue,
      modeLabel,
      recordingLabel,
    };
  }, [rows, mode, recordingEnabled]);

  const [monitorLoadingSid, setMonitorLoadingSid] = useState(null);
  const [monitorOpen, setMonitorOpen] = useState(false);
  const [monitorInfo, setMonitorInfo] = useState(null);

  const handleMonitor = async (callSid) => {
    if (!callSid) return;
    setMonitorLoadingSid(callSid);
    try {
      const data = await getLiveKitMonitorToken(callSid);
      setMonitorInfo(data);
      setMonitorOpen(true);
      toast.success('Live monitor ready');
    } catch (error) {
      toast.error(error?.message || 'Failed to start monitor');
    } finally {
      setMonitorLoadingSid(null);
    }
  };

  const closeMonitor = () => {
    setMonitorOpen(false);
    setMonitorInfo(null);
    setMonitorLoadingSid(null);
  };

  return (
    <div className="space-y-6">
      <div className="rounded-2xl border border-[#E5EAF3] bg-gradient-to-br from-[#F7FAFF] via-white to-[#F5F8FF] px-5 py-4 shadow-[0_8px_24px_rgba(16,24,40,0.06)]">
        <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h2 className="app-page-title">Incoming Calls</h2>
          </div>
          {usingMock && (
            <div className="inline-flex items-center gap-2 rounded-xl border border-[#F9D9A8] bg-[#FFF7EA] px-3 py-2 text-xs font-semibold text-[#A16207]">
              Backend not wired: showing sample data
            </div>
          )}
        </div>
        <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5">
          {[
            {
              key: 'active',
              label: 'Active Calls',
              value: stats.active,
              helper: 'Currently active',
              bg: 'from-[#F5FAFF] via-white to-[#F1F5FF]',
              border: 'border-[#D7E7FF]',
              iconBg: 'bg-[#E9F0FF] text-[#2F5BFF]',
              labelColor: 'text-[#5B6B88]',
              valueColor: 'text-[#1F2A44]',
              helperColor: 'text-[#7A889E]',
              icon: 'phone',
            },
            {
              key: 'queue',
              label: 'Queue',
              value: stats.queue,
              helper: 'Calls waiting to be answered',
              bg: 'from-[#F4FFFB] via-white to-[#F1FFFA]',
              border: 'border-[#CBEFE6]',
              iconBg: 'bg-[#E3FBF5] text-[#10B981]',
              labelColor: 'text-[#5B6B88]',
              valueColor: 'text-[#1F2A44]',
              helperColor: 'text-[#7A889E]',
              icon: 'queue',
            },
          ].map((card) => (
            <div
              key={card.key}
              className={`overflow-hidden rounded-2xl border ${card.border} bg-gradient-to-br ${card.bg} p-4 shadow-[0_10px_30px_rgba(15,23,42,0.08)] min-h-[150px] flex flex-col justify-between`}
            >
              <div className="flex items-center justify-between">
                <div className={`text-[11px] font-semibold tracking-wider uppercase ${card.labelColor}`}>
                  {card.label}
                </div>
                <div className={`rounded-xl p-2 ${card.iconBg}`}>
                  <StatIcon name={card.icon} className="h-6 w-6" />
                </div>
              </div>
              <div className={`mt-2 text-3xl font-semibold tracking-tight ${card.valueColor}`}>{card.value}</div>
              <div className={`mt-1 text-[11px] ${card.helperColor}`}>{card.helper}</div>
            </div>
          ))}
          <div className="overflow-hidden rounded-2xl border border-[#E1D5FF] bg-gradient-to-br from-[#F7F3FF] via-white to-[#F2ECFF] p-4 shadow-[0_10px_30px_rgba(15,23,42,0.08)]">
            <div className="flex items-center justify-between">
              <div className="text-[11px] font-semibold tracking-wider uppercase text-[#5B6B88]">Mode</div>
              <div className="rounded-xl bg-[#EEE8FF] p-2 text-[#6D4CFF]">
                <StatIcon name="dial" className="h-6 w-6" />
              </div>
            </div>
            <div className="mt-2 text-3xl font-semibold tracking-tight text-[#1F2A44]">{stats.modeLabel}</div>
            <div className="mt-3 grid gap-2 rounded-2xl border border-[#EAE4FF] bg-white p-1.5 sm:flex sm:items-center sm:gap-2">
              <button
                type="button"
                onClick={() => ivrModeMutation.mutate('ivr')}
                disabled={ivrModeMutation.isPending || mode === 'ivr'}
                className={`w-full px-3 py-1.5 text-xs font-semibold rounded-lg text-center transition ${
                  mode === 'ivr'
                    ? 'bg-[#5B7BFF] text-white shadow-sm'
                    : 'text-[#5B6B88] hover:bg-[#EEF2FF]'
                } disabled:opacity-60 sm:w-auto`}
              >
                IVR
              </button>
              <button
                type="button"
                onClick={() => ivrModeMutation.mutate('bot')}
                disabled={ivrModeMutation.isPending || mode === 'bot'}
                className={`w-full px-3 py-1.5 text-xs font-semibold rounded-lg text-center transition ${
                  mode === 'bot'
                    ? 'bg-[#5B7BFF] text-white shadow-sm'
                    : 'text-[#5B6B88] hover:bg-[#EEF2FF]'
                } disabled:opacity-60 sm:w-auto`}
              >
                Bot
              </button>
            </div>
          </div>
          <div className="overflow-hidden rounded-2xl border border-[#F6D8C4] bg-gradient-to-br from-[#FFF6F0] via-white to-[#FFF1E6] p-4 shadow-[0_10px_30px_rgba(15,23,42,0.08)]">
            <div className="flex items-center justify-between">
              <div className="text-[11px] font-semibold tracking-wider uppercase text-[#5B6B88]">Recording</div>
              <div className="rounded-xl bg-[#FFE8DA] p-2 text-[#E26A3A]">
                <StatIcon name="rec" className="h-6 w-6" />
              </div>
            </div>
            <div className="mt-2 text-3xl font-semibold tracking-tight text-[#1F2A44]">{stats.recordingLabel}</div>
            <div className="mt-3 grid gap-2 rounded-2xl border border-[#FBE4D4] bg-white p-1.5 sm:flex sm:items-center sm:gap-2">
              <button
                type="button"
                onClick={() => recordingModeMutation.mutate(true)}
                disabled={recordingModeMutation.isPending || recordingEnabled}
                className={`w-full px-3 py-1.5 text-xs font-semibold rounded-lg text-center transition ${
                  recordingEnabled
                    ? 'bg-[#10B981] text-white shadow-sm'
                    : 'text-[#5B6B88] hover:bg-[#F1FDF8]'
                } disabled:opacity-60 sm:w-auto`}
              >
                ON
              </button>
              <button
                type="button"
                onClick={() => recordingModeMutation.mutate(false)}
                disabled={recordingModeMutation.isPending || !recordingEnabled}
                className={`w-full px-3 py-1.5 text-xs font-semibold rounded-lg text-center transition ${
                  !recordingEnabled
                    ? 'bg-[#F1F5F9] text-[#1F2937] shadow-sm'
                    : 'text-[#5B6B88] hover:bg-[#F8FAFC]'
                } disabled:opacity-60 sm:w-auto`}
              >
                OFF
              </button>
            </div>
          </div>
          <div className="overflow-hidden rounded-2xl border border-[#E3E8EF] bg-gradient-to-br from-[#F7F8FA] via-white to-[#F1F3F6] p-4 shadow-[0_10px_30px_rgba(15,23,42,0.08)]">
            <div className="flex items-center justify-between">
              <div className="text-[11px] font-semibold tracking-wider uppercase text-[#5B6B88]">Dummy Tab</div>
              <div className="rounded-xl bg-[#EEF1F6] p-2 text-[#6B7280]">
                <StatIcon name="list" className="h-6 w-6" />
              </div>
            </div>
            <div className="mt-2 text-3xl font-semibold tracking-tight text-[#1F2A44]">—</div>
            <div className="mt-1 text-[11px] text-[#7A889E]">Placeholder info for future use</div>
          </div>
        </div>
      </div>

      <div className="rounded-2xl border border-[#E5EAF3] bg-white p-6 shadow-[0_8px_24px_rgba(16,24,40,0.05)]">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <h3 className="text-sm font-semibold text-[#1F2A44]">Live Incoming Call Details</h3>
          <div className="text-xs text-[#7A889E]">
            Updated: {incomingQuery.data?.timestamp ? format(new Date(incomingQuery.data.timestamp), 'PPpp') : '—'}
          </div>
        </div>

        <div className="mt-4 grid grid-cols-1 md:grid-cols-4 gap-3">
          <input
            type="text"
            value={callerSearch}
            onChange={(e) => setCallerSearch(e.target.value)}
            placeholder="Search caller number"
            className="app-filter-search w-full border-[#D7E2F0] text-[#2F3B52] placeholder:text-[#9AA7BD] focus:border-[#5B7BFF] focus:ring-[#5B7BFF]/20"
          />
          <select
            value={didFilter}
            onChange={(e) => setDidFilter(e.target.value)}
            className="app-filter w-full border-[#D7E2F0] bg-white text-[#2F3B52]"
          >
            <option value="">All DIDs</option>
            {didOptions.map((did) => (
              <option key={did} value={did}>
                {did}
              </option>
            ))}
          </select>
          <select
            value={handlerFilter}
            onChange={(e) => setHandlerFilter(e.target.value)}
            className="app-filter w-full border-[#D7E2F0] bg-white text-[#2F3B52]"
          >
            <option value="">All Handlers</option>
            <option value="ivr">IVR</option>
            <option value="bot">Bot</option>
          </select>
          <select
            value={stageFilter}
            onChange={(e) => setStageFilter(e.target.value)}
            className="app-filter w-full border-[#D7E2F0] bg-white text-[#2F3B52]"
          >
            <option value="">All Stages</option>
            <option value="queue">Queue</option>
            <option value="ringing">Ringing</option>
            <option value="in_ivr">In IVR</option>
            <option value="in_bot">In Bot</option>
            <option value="escalated">Escalated</option>
            <option value="ended">Ended</option>
          </select>
        </div>

        <div className="mt-4 overflow-x-auto">
          <table className="app-table divide-[#E6ECF5]">
            <thead className="bg-[#F6F8FC]">
              <tr>
                <th className="text-[#6B7A90]">SNo</th>
                <th className="text-[#6B7A90]">Customer No.</th>
                <th className="text-[#6B7A90]">DID Number</th>
                <th className="text-[#6B7A90]">Call Start</th>
                <th className="text-[#6B7A90]">Call Status</th>
                <th className="text-[#6B7A90]">Call Type</th>
                <th className="text-[#6B7A90]">Duration</th>
                <th className="text-[#6B7A90]">Action</th>
              </tr>
            </thead>
            <tbody className="bg-white divide-y divide-[#E6ECF5]">
              {filteredRows.length === 0 ? (
                <tr>
                  <td colSpan={8} className="py-6 text-center text-[#7A889E]">
                    No incoming calls
                  </td>
                </tr>
              ) : (
                filteredRows.map((row, idx) => {
                  const duration = getLiveDurationSeconds(row);
                  const startedAt = row.started_at ? new Date(row.started_at) : null;
                  const canHangup = Boolean(row.call_sid) && String(row.stage || '').toLowerCase() !== 'ended' && !usingMock;
                  const normalizeStage = String(row.stage || '').toLowerCase();
                  const statusLabel = String(row.call_status || '').toLowerCase() === 'answered'
                    ? 'Answered'
                    : (
                        ['ringing', 'queue', 'in_ivr', 'in_bot'].includes(normalizeStage)
                        || String(row.call_status || '').toLowerCase() === 'queued'
                          ? 'Queue'
                          : (row.call_status || 'Queue')
                      );
                  return (
                    <tr key={row.call_sid || `${row.caller_number}-${idx}`} className="text-[#2E3440]">
                      <td>{idx + 1}</td>
                      <td>{row.caller_number || '-'}</td>
                      <td>{row.did_number || '-'}</td>
                      <td>{startedAt ? format(startedAt, 'PPpp') : '-'}</td>
                      <td className="capitalize">{statusLabel}</td>
                      <td>INBOUND</td>
                      <td className="tabular-nums">{formatDurationHMS(duration)}</td>
                      <td>
                        <div className="flex items-center gap-2">
                          {row.call_sid ? (
                            <button
                              type="button"
                              onClick={() => handleMonitor(row.call_sid)}
                              disabled={monitorLoadingSid === row.call_sid}
                              className="app-action-btn border-[#BFD2FF] bg-white text-[#2F5BFF] hover:bg-[#F2F6FF] disabled:opacity-50"
                              title="Listen to current conversation"
                            >
                              {monitorLoadingSid === row.call_sid ? 'Starting…' : 'Monitor'}
                            </button>
                          ) : (
                            <span className="text-[10px] text-[#9AA7BD]">—</span>
                          )}
                          <button
                            type="button"
                            onClick={() => hangupMutation.mutate(row.call_sid)}
                            disabled={!canHangup || hangupMutation.isPending}
                            className="app-action-btn border-transparent bg-[#EF5A5A] text-white hover:bg-[#E24545] disabled:opacity-50"
                            title={
                              usingMock
                                ? 'Sample UI: connect backend to enable hangup'
                                : !canHangup
                                  ? 'Cannot hangup ended call'
                                  : ''
                            }
                          >
                            {hangupMutation.isPending ? 'Ending…' : 'End'}
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>
      <LiveKitMonitorModal
        open={monitorOpen}
        title={`Monitor Call ${monitorInfo?.call_sid || ''}`.trim()}
        roomName={monitorInfo?.room_name}
        wsUrl={monitorInfo?.ws_url}
        token={monitorInfo?.token}
        onClose={closeMonitor}
      />
    </div>
  );
};

export default IncomingCalls;
