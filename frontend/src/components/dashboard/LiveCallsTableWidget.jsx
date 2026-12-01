import { useEffect, useMemo, useRef, useState } from 'react';
import toast from 'react-hot-toast';
import LiveKitMonitorModal from '../common/LiveKitMonitorModal';
import { getLiveKitMonitorToken } from '../../services/callService';

const mapLiveStatus = (status) => {
  if (status === 'queued') return 'queued';
  if (status === 'initiated') return 'dialing';
  if (status === 'ringing') return 'ringing';
  if (status === 'answered') return 'answered';
  return status || '-';
};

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

/**
 * Parse API datetime to epoch ms.
 * Naive MySQL values are session-local (IST here) — do NOT append Z or duration
 * becomes negative/zero and the live timer resets every poll.
 */
const toEpochMs = (value) => {
  if (value == null || value === '') return null;
  if (typeof value === 'number' && Number.isFinite(value)) {
    return value > 1e12 ? value : value * 1000;
  }
  const raw = String(value).trim();
  if (!raw) return null;
  const hasZone = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(raw);
  const normalized = hasZone ? raw : raw.replace(' ', 'T');
  const ms = Date.parse(normalized);
  return Number.isFinite(ms) ? ms : null;
};

const rowDurationBase = (row, atMs) => {
  let server = Number(row?.duration_seconds);
  if (!Number.isFinite(server) || server < 0) server = 0;
  const startMs = toEpochMs(row?.call_start) || toEpochMs(row?.created_datetime);
  if (startMs != null) {
    server = Math.max(server, Math.floor((atMs - startMs) / 1000));
  }
  return Math.max(0, server);
};

const LiveCallsTableWidget = ({ liveCalls, onHangup, hangingUpCallSid }) => {
  const rows = useMemo(() => {
    if (Array.isArray(liveCalls?.outbound_records)) return liveCalls.outbound_records;
    return (liveCalls?.records || []).filter(
      (r) => String(r.call_type || '').toUpperCase() !== 'INCOMING'
    );
  }, [liveCalls]);
  const [mobileSearch, setMobileSearch] = useState('');
  const [campaignFilter, setCampaignFilter] = useState('');
  const [listFilter, setListFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [nowMs, setNowMs] = useState(() => Date.now());
  // Per-call_sid monotonic duration anchor (survives poll / new-call refreshes)
  const durationBySid = useRef(new Map());
  const [monitorLoadingSid, setMonitorLoadingSid] = useState(null);
  const [monitorOpen, setMonitorOpen] = useState(false);
  const [monitorInfo, setMonitorInfo] = useState(null);

  useEffect(() => {
    const id = setInterval(() => setNowMs(Date.now()), 1000);
    return () => clearInterval(id);
  }, []);

  useEffect(() => {
    const map = durationBySid.current;
    const list = rows || [];
    // Keep anchors during a transient empty poll so timers do not restart at 0.
    if (!list.length) return;

    const active = new Set();
    const receivedAt = Date.now();
    list.forEach((row) => {
      const sid = String(row.call_sid || '').trim();
      if (!sid) return;
      active.add(sid);
      let server = rowDurationBase(row, receivedAt);
      const prev = map.get(sid);
      if (prev) {
        const continued = Math.floor(prev.server + (receivedAt - prev.at) / 1000);
        server = Math.max(server, continued);
      }
      map.set(sid, { server, at: receivedAt });
    });
    for (const key of [...map.keys()]) {
      if (!active.has(key)) map.delete(key);
    }
  }, [rows]);

  const liveDurationSeconds = (row) => {
    const sid = String(row?.call_sid || '').trim();
    const fromFields = rowDurationBase(row, nowMs);
    if (!sid) return fromFields;
    const anchor = durationBySid.current.get(sid);
    if (!anchor) return fromFields;
    const fromAnchor = anchor.server + (nowMs - anchor.at) / 1000;
    return Math.max(0, fromFields, fromAnchor);
  };

  const campaignOptions = useMemo(() => {
    const seen = new Set();
    const options = [];
    rows.forEach((row) => {
      const key = String(row.campaign_id || row.campaign_name || '');
      if (!key || seen.has(key)) return;
      seen.add(key);
      options.push({
        value: key,
        label: row.campaign_name || `Campaign #${row.campaign_id}`,
      });
    });
    return options;
  }, [rows]);

  const listOptions = useMemo(() => {
    const seen = new Set();
    const options = [];
    rows.forEach((row) => {
      const key = String(row.list_id || row.list_name || '');
      if (!key || seen.has(key)) return;
      seen.add(key);
      options.push({
        value: key,
        label: row.list_name || `List #${row.list_id}`,
      });
    });
    return options;
  }, [rows]);

  const filteredRows = useMemo(() => {
    const mobileNeedle = mobileSearch.trim().toLowerCase();
    return rows.filter((row) => {
      const mappedStatus = mapLiveStatus(row.call_status);
      const campaignKey = String(row.campaign_id || row.campaign_name || '');
      const listKey = String(row.list_id || row.list_name || '');
      const mobileText = String(row.caller_number || '').toLowerCase();

      if (mobileNeedle && !mobileText.includes(mobileNeedle)) return false;
      if (campaignFilter && campaignKey !== campaignFilter) return false;
      if (listFilter && listKey !== listFilter) return false;
      if (statusFilter && mappedStatus !== statusFilter) return false;
      return true;
    });
  }, [rows, mobileSearch, campaignFilter, listFilter, statusFilter]);

  const handleMonitor = async (callSid) => {
    if (!callSid) return;
    setMonitorLoadingSid(callSid);
    try {
      const data = await getLiveKitMonitorToken(callSid);
      setMonitorInfo(data);
      setMonitorOpen(true);
      toast.success('Live monitor ready');
    } catch (e) {
      toast.error(e?.message || 'Failed to start monitor');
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
    <div className="app-panel">
      <div className="app-panel-header">
        <h3 className="app-panel-title">Outbound Live Calls</h3>
      </div>
      <div className="app-panel-body space-y-3">
      <div className="grid grid-cols-1 gap-2 md:grid-cols-4">
        <input
          type="text"
          value={mobileSearch}
          onChange={(e) => setMobileSearch(e.target.value)}
          placeholder="Search mobile number"
          className="app-input"
        />
        <select
          value={campaignFilter}
          onChange={(e) => setCampaignFilter(e.target.value)}
          className="app-input"
        >
          <option value="">All Campaigns</option>
          {campaignOptions.map((c) => (
            <option key={c.value} value={c.value}>
              {c.label}
            </option>
          ))}
        </select>
        <select
          value={listFilter}
          onChange={(e) => setListFilter(e.target.value)}
          className="app-input"
        >
          <option value="">All Lists</option>
          {listOptions.map((l) => (
            <option key={l.value} value={l.value}>
              {l.label}
            </option>
          ))}
        </select>
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="app-input"
        >
          <option value="">All Status</option>
          <option value="queued">Queued</option>
          <option value="dialing">Dialing</option>
          <option value="ringing">Ringing</option>
          <option value="answered">Answered</option>
        </select>
      </div>
      <div className="overflow-x-auto rounded-md border border-slate-100">
        <table className="app-table divide-slate-100">
          <thead className="bg-slate-50/80">
            <tr>
              <th className="text-slate-500">SNo</th>
              <th className="text-slate-500">Caller</th>
              <th className="text-slate-500">List</th>
              <th className="text-slate-500">Campaign</th>
              <th className="text-slate-500">Type</th>
              <th className="text-slate-500">Status</th>
              <th className="text-slate-500">SIP</th>
              <th className="text-slate-500">Duration</th>
              <th className="text-slate-500">Action</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 bg-white">
            {filteredRows.length === 0 ? (
              <tr>
                <td colSpan={9} className="py-8 text-center text-slate-500">
                  No live calls
                </td>
              </tr>
            ) : (
              filteredRows.map((row, idx) => (
                <tr key={row.call_sid || `${row.caller_number}-${idx}`} className="text-slate-700">
                  <td>{idx + 1}</td>
                  <td className="tabular-nums">{row.caller_number || '-'}</td>
                  <td>{row.list_name || (row.list_id ? `List #${row.list_id}` : '-')}</td>
                  <td>
                    {row.campaign_name || (row.campaign_id ? `Campaign #${row.campaign_id}` : '-')}
                  </td>
                  <td>{row.call_type || '-'}</td>
                  <td className="capitalize">{mapLiveStatus(row.call_status)}</td>
                  <td>
                    {row.call_sid ? (
                      <button
                        type="button"
                        onClick={() => window.open(`/sip-status/${encodeURIComponent(row.call_sid)}`, '_blank', 'noopener,noreferrer')}
                        className="text-[10px] text-sky-600 hover:text-sky-800"
                      >
                        View
                      </button>
                    ) : (
                      <span className="capitalize">{row.sip_status || '-'}</span>
                    )}
                  </td>
                  <td className="font-mono tabular-nums">
                    {formatDurationHMS(liveDurationSeconds(row))}
                  </td>
                  <td>
                    <button
                      type="button"
                      onClick={() => onHangup?.(row.call_sid)}
                      disabled={!row.call_sid || hangingUpCallSid === row.call_sid}
                      className="app-action-btn border-transparent bg-rose-600 text-white hover:bg-rose-700 disabled:opacity-50"
                    >
                      {hangingUpCallSid === row.call_sid ? '…' : 'Hangup'}
                    </button>
                    <button
                      type="button"
                      onClick={() => handleMonitor(row.call_sid)}
                      disabled={!row.call_sid || monitorLoadingSid === row.call_sid}
                      className="app-action-btn ml-1.5 border-transparent bg-slate-800 text-white hover:bg-slate-700 disabled:opacity-50"
                      title="Listen current call (HLS)"
                    >
                      {monitorLoadingSid === row.call_sid ? '…' : 'Monitor'}
                    </button>
                  </td>
                </tr>
              ))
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

export default LiveCallsTableWidget;
