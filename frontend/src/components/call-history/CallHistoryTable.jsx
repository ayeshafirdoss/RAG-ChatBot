import {
  ChevronRightIcon,
  DocumentDuplicateIcon,
  PlayIcon,
} from '@heroicons/react/24/outline';
import toast from 'react-hot-toast';
import LoadingSpinner from '../common/LoadingSpinner';
import {
  audioQualityBadgeClasses,
  formatAudioQuality,
  formatCallTime,
  formatCallTypeLabel,
  formatMediaModeLabel,
  isWebRtcMedia,
  formatDurationHMS,
  formatStatusLabel,
  getStatusBadgeClasses,
  isOutbound,
  ringingSeconds,
  talkSeconds,
  billedSeconds,
  truncateMiddle,
} from './callHistoryUtils';

const CallHistoryTable = ({ rows, loading, onOpenRow }) => {
  const copySid = async (e, sid) => {
    e.stopPropagation();
    if (!sid) return;
    try {
      await navigator.clipboard.writeText(String(sid));
      toast.success('Call ID copied');
    } catch {
      toast.error('Could not copy');
    }
  };

  return (
    <div className="app-panel overflow-hidden">
      <div className="overflow-x-auto">
        <table className="app-table w-full min-w-[880px] border-collapse text-left">
          <thead>
            <tr className="border-b border-slate-200 bg-slate-50/80">
              <th>Time</th>
              <th>Direction</th>
              <th>Channel</th>
              <th>From → To</th>
              <th>Campaign</th>
              <th>Status</th>
              <th>Audio quality</th>
              <th>Ringing</th>
              <th>Talk</th>
              <th>Round Up</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {loading && (
              <tr>
                <td colSpan={11} className="py-16 text-center">
                  <LoadingSpinner />
                </td>
              </tr>
            )}

            {!loading && rows.length === 0 && (
              <tr>
                <td colSpan={11} className="py-16 text-center">
                  <p className="font-medium text-slate-700">No calls in this range</p>
                  <p className="mt-1 text-xs text-slate-400">
                    Try widening the date range or clearing filters
                  </p>
                </td>
              </tr>
            )}

            {!loading &&
              rows.map((row) => {
                const start = row.call_start || row.created_datetime;
                const directionOutbound = isOutbound(row.call_type);
                const audioQ = formatAudioQuality(row);
                const webrtc = isWebRtcMedia(row);
                return (
                  <tr
                    key={row.call_sid || `${row.from_number}-${start}`}
                    onClick={() => onOpenRow(row)}
                    className="cursor-pointer transition-colors hover:bg-slate-50"
                  >
                    <td>
                      <div className="font-medium text-slate-800">
                        {formatCallTime(start)}
                      </div>
                      <div
                        className="mt-0.5 font-mono text-[10px] text-slate-400"
                        title={row.call_sid || ''}
                      >
                        {truncateMiddle(row.call_sid, 8, 6)}
                      </div>
                    </td>
                    <td>
                      <span
                        className={`inline-flex rounded-md px-2 py-0.5 text-[10px] font-medium ring-1 ring-inset ${
                          directionOutbound
                            ? 'bg-sky-50 text-sky-700 ring-sky-600/15'
                            : 'bg-violet-50 text-violet-700 ring-violet-600/15'
                        }`}
                      >
                        {formatCallTypeLabel(row.call_type)}
                      </span>
                    </td>
                    <td>
                      <span
                        className={`inline-flex rounded-md px-2 py-0.5 text-[10px] font-medium ring-1 ring-inset ${
                          webrtc
                            ? 'bg-emerald-50 text-emerald-700 ring-emerald-600/15'
                            : 'bg-amber-50 text-amber-800 ring-amber-600/15'
                        }`}
                      >
                        {formatMediaModeLabel(row.media_mode, row)}
                      </span>
                    </td>
                    <td>
                      <div className="text-slate-800">
                        <span className="tabular-nums">{row.from_number || '—'}</span>
                        <span className="mx-1.5 text-slate-300">→</span>
                        <span className="tabular-nums">{row.to_number || '—'}</span>
                      </div>
                    </td>
                    <td className="max-w-[180px]">
                      <div className="truncate text-slate-700" title={row.campaign_name || ''}>
                        {row.campaign_name || row.campaign_id || '—'}
                      </div>
                      {(row.list_name || row.list_id) && (
                        <div className="truncate text-[10px] text-slate-400" title={row.list_name || ''}>
                          {row.list_name || `List #${row.list_id}`}
                        </div>
                      )}
                    </td>
                    <td>
                      <span
                        className={`inline-flex w-fit rounded-md px-2 py-0.5 text-[10px] font-medium ring-1 ring-inset ${getStatusBadgeClasses(row.call_status, row)}`}
                        title="Open call for disconnect reason"
                      >
                        {formatStatusLabel(row.call_status, row)}
                      </span>
                    </td>
                    <td>
                      <span
                        className={`inline-flex max-w-[180px] truncate rounded-md px-2 py-0.5 text-[10px] font-medium ring-1 ring-inset ${audioQualityBadgeClasses(audioQ.tone)}`}
                        title={audioQ.text}
                      >
                        {audioQ.text}
                      </span>
                    </td>
                    <td>
                      <span className="font-mono tabular-nums text-slate-700">
                        {formatDurationHMS(ringingSeconds(row))}
                      </span>
                    </td>
                    <td>
                      <span className="font-mono tabular-nums text-slate-700">
                        {talkSeconds(row) > 0 ? formatDurationHMS(talkSeconds(row)) : '—'}
                      </span>
                    </td>
                    <td>
                      <span className="font-mono tabular-nums text-slate-700">
                        {Number(row.billed_minutes) > 0 ? `${row.billed_minutes} min` : '—'}
                      </span>
                    </td>
                    <td>
                      <div className="flex items-center gap-1">
                        <button
                          type="button"
                          title="Play recording"
                          onClick={(e) => {
                            e.stopPropagation();
                            onOpenRow(row);
                          }}
                          className="rounded-md p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
                        >
                          <PlayIcon className="h-3.5 w-3.5" />
                        </button>
                        <button
                          type="button"
                          title="Copy Call ID"
                          onClick={(e) => copySid(e, row.call_sid)}
                          className="rounded-md p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
                        >
                          <DocumentDuplicateIcon className="h-3.5 w-3.5" />
                        </button>
                        <ChevronRightIcon className="ml-0.5 h-3.5 w-3.5 text-slate-300" />
                      </div>
                    </td>
                  </tr>
                );
              })}
          </tbody>
        </table>
      </div>
    </div>
  );
};

export default CallHistoryTable;
