import { useMemo } from 'react';
import { useParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { getSipLogByCallSid } from '../services/callService';
import LoadingSpinner from '../components/common/LoadingSpinner';

const SIPStatus = () => {
  const { callSid } = useParams();

  const { data, isLoading, isError, error } = useQuery({
    queryKey: ['sip-log', callSid],
    queryFn: () => getSipLogByCallSid(callSid, 150),
    enabled: Boolean(callSid),
    refetchInterval: 10000,
    refetchOnWindowFocus: false,
    staleTime: 0,
  });

  const rows = data?.records || [];
  const filePath = data?.file_path || '-';

  const normalizedRows = useMemo(
    () =>
      rows.map((r, idx) => ({
        _raw: r,
        idx: idx + 1,
        timestamp: r?.timestamp || '-',
        event_type: r?.event_type || '-',
        sip_status: r?.sip_status || '-',
        sip_response_code: r?.sip_response_code || '-',
        sip_response_message: r?.sip_response_message || '-',
        hangup: (() => {
          const sipStatus = String(r?.sip_status || '').toLowerCase();
          const eventType = String(r?.event_type || '').toLowerCase();
          const terminalSipStatuses = new Set(['hangup', 'failed', 'busy', 'disconnected', 'completed', 'no-answer']);
          const terminalEvents = new Set(['livekit_participant_disconnected', 'sip_hangup', 'call_ended']);
          const isTerminal = terminalSipStatuses.has(sipStatus) || terminalEvents.has(eventType);
          if (!isTerminal) return '-';
          return r?.hangup_disposition?.hangup_cause || r?.hangup_cause || '-';
        })(),
        direction: r?.direction || '-',
      })),
    [rows]
  );

  const handleDownload = () => {
    const headers = [
      'SNo',
      'Timestamp',
      'Event',
      'SIP Status',
      'Code',
      'Message',
      'Hangup Cause',
      'Direction',
    ];
    const escapeCsv = (v) => {
      const s = String(v ?? '');
      if (s.includes('"') || s.includes(',') || s.includes('\n')) {
        return `"${s.replace(/"/g, '""')}"`;
      }
      return s;
    };
    const lines = [headers.join(',')];
    normalizedRows.forEach((row) => {
      lines.push(
        [
          row.idx,
          row.timestamp,
          row.event_type,
          row.sip_status,
          row.sip_response_code,
          row.sip_response_message,
          row.hangup,
          row.direction,
        ]
          .map(escapeCsv)
          .join(',')
      );
    });
    const blob = new Blob([lines.join('\n')], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${callSid || 'call'}.csv`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  };

  return (
    <div className="space-y-4">
      <div className="rounded-xl border border-blue-200 bg-blue-50 px-4 py-3">
        <div className="flex items-center justify-between gap-3">
          <h2 className="app-page-title">SIP Status</h2>
          <button
            type="button"
            onClick={handleDownload}
            className="app-btn-primary border-blue-600 bg-blue-600 text-white hover:bg-blue-700 hover:border-blue-700"
          >
            Download
          </button>
        </div>
        <p className="text-xs text-gray-700">Call ID: {callSid || '-'}</p>
        {/* <p className="text-xs text-gray-600 mt-1 break-all">Source: {filePath}</p */}
      </div>

      <div className="bg-white rounded-lg border border-gray-200 shadow-sm overflow-x-auto">
        <table className="app-table">
          <thead className="bg-blue-600">
            <tr>
              <th className="text-white">SNo</th>
              <th className="text-white">Timestamp</th>
              <th className="text-white">Event</th>
              <th className="text-white">SIP Status</th>
              <th className="text-white">Code</th>
              <th className="text-white">Message</th>
              <th className="text-white">Hangup Cause</th>
              <th className="text-white">Direction</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-100">
            {isLoading && (
              <tr>
                <td colSpan={8} className="py-8 text-center">
                  <LoadingSpinner />
                </td>
              </tr>
            )}
            {!isLoading && isError && (
              <tr>
                <td colSpan={8} className="py-8 text-center text-red-600">
                  {error?.message || 'Failed to load SIP log'}
                </td>
              </tr>
            )}
            {!isLoading && !isError && normalizedRows.length === 0 && (
              <tr>
                <td colSpan={8} className="py-8 text-center text-gray-500">
                  No SIP log records found for this call.
                </td>
              </tr>
            )}
            {!isLoading &&
              !isError &&
              normalizedRows.map((row) => (
                <tr key={row.idx} className="hover:bg-blue-50/50">
                  <td>{row.idx}</td>
                  <td>{row.timestamp}</td>
                  <td>{row.event_type}</td>
                  <td>{row.sip_status}</td>
                  <td>{row.sip_response_code}</td>
                  <td>{row.sip_response_message}</td>
                  <td>{row.hangup}</td>
                  <td>{row.direction}</td>
                </tr>
              ))}
          </tbody>
        </table>
      </div>
    </div>
  );
};

export default SIPStatus;
