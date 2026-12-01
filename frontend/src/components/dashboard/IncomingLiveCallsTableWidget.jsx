import { useEffect, useMemo, useRef, useState } from 'react';
import toast from 'react-hot-toast';
import LiveKitMonitorModal from '../common/LiveKitMonitorModal';
import { getLiveKitMonitorToken } from '../../services/callService';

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

/** Naive MySQL datetimes are local (IST) — parse as local, never force Z/UTC. */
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

const IncomingLiveCallsTableWidget = ({ liveCalls, onHangup, hangingUpCallSid }) => {
  const rows = useMemo(() => {
    if (Array.isArray(liveCalls?.incoming_records)) return liveCalls.incoming_records;
    return (liveCalls?.records || []).filter(
      (r) => String(r.call_type || '').toUpperCase() === 'INCOMING'
    );
  }, [liveCalls]);
  const [callerSearch, setCallerSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [nowMs, setNowMs] = useState(() => Date.now());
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

  const filteredRows = useMemo(() => {
    const needle = callerSearch.trim().toLowerCase();
    return rows.filter((row) => {
      const caller = String(row.caller_number || '').toLowerCase();
      const status = String(row.call_status || '').toLowerCase();
      if (needle && !caller.includes(needle)) return false;
      if (statusFilter && status !== statusFilter) return false;
      return true;
    });
  }, [rows, callerSearch, statusFilter]);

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

  return (
    <div className="app-panel">
      <div className="app-panel-header">
        <h3 className="app-panel-title">Incoming Live Calls</h3>
        <span className="text-xs text-slate-500 tabular-nums">{rows.length} active</span>
      </div>
      <div className="app-panel-body space-y-3">
        <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
          <input
            type="text"
            value={callerSearch}
            onChange={(e) => setCallerSearch(e.target.value)}
            placeholder="Search caller number"
            className="app-input"
          />
          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="app-input"
          >
            <option value="">All Status</option>
            <option value="initiated">Initiated</option>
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
                <th className="text-slate-500">DID</th>
                <th className="text-slate-500">Status</th>
                <th className="text-slate-500">Duration</th>
                <th className="text-slate-500">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 bg-white">
              {filteredRows.length === 0 ? (
                <tr>
                  <td colSpan={6} className="py-8 text-center text-slate-500">
                    No incoming live calls
                  </td>
                </tr>
              ) : (
                filteredRows.map((row, idx) => (
                  <tr key={row.call_sid || `${row.caller_number}-${idx}`} className="text-slate-700">
                    <td>{idx + 1}</td>
                    <td className="tabular-nums">{row.caller_number || '-'}</td>
                    <td className="tabular-nums">{row.did_number || '-'}</td>
                    <td className="capitalize">
                      {String(row.call_status || '').toLowerCase() === 'queued' ? 'Queue' : (row.call_status || '-')}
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
        onClose={() => {
          setMonitorOpen(false);
          setMonitorInfo(null);
          setMonitorLoadingSid(null);
        }}
      />
    </div>
  );
};

export default IncomingLiveCallsTableWidget;
