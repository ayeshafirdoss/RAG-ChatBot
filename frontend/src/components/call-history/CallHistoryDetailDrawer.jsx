import { useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  DocumentDuplicateIcon,
  PlayCircleIcon,
  XMarkIcon,
} from '@heroicons/react/24/outline';
import toast from 'react-hot-toast';
import {
  audioQualityBadgeClasses,
  formatAudioQuality,
  formatCallTime,
  formatCallTypeLabel,
  formatMediaModeLabel,
  formatDurationHMS,
  formatHangupReason,
  formatStatusLabel,
  getStatusBadgeClasses,
  isOutbound,
  resolveDisconnectParty,
  ringingSeconds,
  talkSeconds,
} from './callHistoryUtils';

const Row = ({ label, children }) => (
  <div className="grid grid-cols-[110px_1fr] gap-3 py-2.5 border-b border-slate-100 last:border-0">
    <dt className="text-xs font-medium text-slate-400 pt-0.5">{label}</dt>
    <dd className="min-w-0 text-sm text-slate-800 break-all">{children}</dd>
  </div>
);

const CallHistoryDetailDrawer = ({ row, recordingSrc, onClose }) => {
  const navigate = useNavigate();
  useEffect(() => {
    if (!row) return undefined;
    const onKey = (e) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [row, onClose]);

  if (!row) return null;

  const copy = async (text, label) => {
    if (!text) return;
    try {
      await navigator.clipboard.writeText(String(text));
      toast.success(`${label} copied`);
    } catch {
      toast.error('Could not copy');
    }
  };

  const start = row.call_start || row.created_datetime;
  const directionClass = isOutbound(row.call_type)
    ? 'bg-sky-50 text-sky-700 ring-sky-600/15'
    : 'bg-violet-50 text-violet-700 ring-violet-600/15';

  return (
    <div className="fixed inset-0 z-50 flex justify-end">
      <button
        type="button"
        aria-label="Close drawer"
        className="absolute inset-0 bg-slate-900/30 backdrop-blur-[1px]"
        onClick={onClose}
      />
      <aside className="relative flex h-full w-full max-w-md flex-col border-l border-slate-200 bg-white shadow-xl">
        <div className="flex items-start justify-between gap-3 border-b border-slate-100 px-5 py-4">
          <div className="min-w-0">
            <p className="text-xs font-medium uppercase tracking-wider text-slate-400">
              Call detail
            </p>
            <h3 className="mt-1 truncate font-mono text-sm font-semibold text-slate-900">
              {row.call_sid || '—'}
            </h3>
            <div className="mt-2 flex flex-wrap gap-1.5">
              <span
                className={`inline-flex rounded-md px-2 py-0.5 text-[11px] font-medium ring-1 ring-inset ${directionClass}`}
              >
                {formatCallTypeLabel(row.call_type)}
              </span>
              <span
                className={`inline-flex rounded-md px-2 py-0.5 text-[11px] font-medium ring-1 ring-inset ${getStatusBadgeClasses(row.call_status, row)}`}
              >
                {formatStatusLabel(row.call_status, row)}
              </span>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-md p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
          >
            <XMarkIcon className="h-5 w-5" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto px-5 py-4">
          <dl>
            <Row label="From">{row.from_number || '—'}</Row>
            <Row label="To">{row.to_number || '—'}</Row>
            <Row label="Channel">{formatMediaModeLabel(row.media_mode, row)}</Row>
            <Row label="Campaign">{row.campaign_name || row.campaign_id || '—'}</Row>
            <Row label="List">{row.list_name || row.list_id || '—'}</Row>
            <Row label="Ringing">{formatDurationHMS(ringingSeconds(row))}</Row>
            <Row label="Talk">{talkSeconds(row) > 0 ? formatDurationHMS(talkSeconds(row)) : '—'}</Row>
            <Row label="Round Up">{Number(row.billed_minutes) > 0 ? `${row.billed_minutes} min` : '—'}</Row>
            <Row label="Total Duration">{formatDurationHMS(row.total_duration)}</Row>
            <Row label="Start">{formatCallTime(start, true)}</Row>
            <Row label="End">{formatCallTime(row.call_end, true)}</Row>
            <Row label="Status">{formatStatusLabel(row.call_status, row)}</Row>
            <Row label="Disconnected by">
              {resolveDisconnectParty(row) ||
                (['disconnected', 'customer_cut'].includes(
                  String(row.hangup_cause || '').toLowerCase().replace(/[\s-]+/g, '_')
                )
                  ? 'Disconnected by customer'
                  : row.call_answer
                    ? '—'
                    : 'N/A — not connected')}
            </Row>
            <Row label="Reason">
              {row.hangup_cause ? (
                <span className="text-slate-800" title={String(row.hangup_cause)}>
                  {formatHangupReason(row)}
                  {String(row.hangup_cause) !== formatHangupReason(row) ? (
                    <span className="mt-0.5 block font-mono text-[10px] text-slate-400">
                      {row.hangup_cause}
                    </span>
                  ) : null}
                </span>
              ) : (
                '—'
              )}
            </Row>
            <Row label="Audio quality">
              {(() => {
                const aq = formatAudioQuality(row);
                return (
                  <span
                    className={`inline-flex rounded-md px-2 py-0.5 text-[11px] font-medium ring-1 ring-inset ${audioQualityBadgeClasses(aq.tone)}`}
                  >
                    {aq.text}
                  </span>
                );
              })()}
            </Row>
            <Row label="Call ID">
              <div className="flex items-start gap-2">
                <span className="font-mono text-xs">{row.call_sid || '—'}</span>
                {row.call_sid ? (
                  <button
                    type="button"
                    onClick={() => copy(row.call_sid, 'Call ID')}
                    className="shrink-0 rounded p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
                    title="Copy Call ID"
                  >
                    <DocumentDuplicateIcon className="h-4 w-4" />
                  </button>
                ) : null}
              </div>
            </Row>
            {row.websocket_url ? (
              <Row label="WebSocket">
                <div className="space-y-2">
                  <span className="font-mono text-xs text-slate-600">{row.websocket_url}</span>
                  <button
                    type="button"
                    className="block rounded-md bg-rose-50 px-2 py-1 text-xs font-semibold text-rose-700 ring-1 ring-inset ring-rose-600/15"
                    onClick={() => {
                      onClose();
                      navigate('/ws-health', { state: { url: row.websocket_url } });
                    }}
                  >
                    Check this WebSocket
                  </button>
                </div>
              </Row>
            ) : null}
            <Row label="Webhook">
              {row.status_callback_url ? (
                <div className="flex items-start gap-2">
                  <span className="font-mono text-xs text-slate-600">
                    {row.status_callback_url}
                  </span>
                  <button
                    type="button"
                    onClick={() => copy(row.status_callback_url, 'Webhook URL')}
                    className="shrink-0 rounded p-0.5 text-slate-400 hover:bg-slate-100"
                  >
                    <DocumentDuplicateIcon className="h-4 w-4" />
                  </button>
                </div>
              ) : (
                '—'
              )}
            </Row>
          </dl>

          <div className="mt-5 rounded-lg border border-slate-200 bg-slate-50 p-4">
            <div className="mb-3 flex items-center gap-2 text-sm font-medium text-slate-700">
              <PlayCircleIcon className="h-5 w-5 text-slate-500" />
              Recording
            </div>
            {recordingSrc ? (
              <audio controls preload="metadata" src={recordingSrc} className="w-full h-10" />
            ) : (
              <p className="text-sm text-slate-400">No recording available for this call.</p>
            )}
          </div>
        </div>
      </aside>
    </div>
  );
};

export default CallHistoryDetailDrawer;
