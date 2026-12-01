import { ChevronRightIcon, DocumentDuplicateIcon } from '@heroicons/react/24/outline';
import toast from 'react-hot-toast';
import LoadingSpinner from '../common/LoadingSpinner';
import {
  formatCategoryLabel,
  formatOutcomeLabel,
  formatSmsTime,
  getOutcomeBadgeClasses,
  truncateText,
} from './smsReportUtils';

const SmsReportTable = ({ rows, loading, onOpenRow }) => {
  const copyPhone = async (e, phone) => {
    e.stopPropagation();
    if (!phone) return;
    try {
      await navigator.clipboard.writeText(String(phone));
      toast.success('Phone copied');
    } catch {
      toast.error('Could not copy');
    }
  };

  return (
    <div className="app-panel overflow-hidden">
      <div className="overflow-x-auto">
        <table className="app-table w-full min-w-[920px] border-collapse text-left">
          <thead>
            <tr className="border-b border-slate-200 bg-slate-50/80">
              <th>Time</th>
              <th>Phone</th>
              <th>Type</th>
              <th>Outcome</th>
              <th>Issue / detail</th>
              <th>Code</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {loading && (
              <tr>
                <td colSpan={7} className="py-16 text-center">
                  <LoadingSpinner />
                </td>
              </tr>
            )}

            {!loading && rows.length === 0 && (
              <tr>
                <td colSpan={7} className="py-16 text-center">
                  <p className="font-medium text-slate-700">No SMS attempts in this range</p>
                  <p className="mt-1 text-xs text-slate-400">
                    New OTP sends are logged automatically. Try widening the date range.
                  </p>
                </td>
              </tr>
            )}

            {!loading &&
              rows.map((row) => {
                const issue =
                  row.error_message ||
                  (row.success ? 'Accepted by provider' : formatCategoryLabel(row.error_category));
                return (
                  <tr
                    key={row.id}
                    onClick={() => onOpenRow?.(row)}
                    className="cursor-pointer transition-colors hover:bg-slate-50/80"
                  >
                    <td className="whitespace-nowrap text-slate-700">
                      {formatSmsTime(row.created_datetime)}
                    </td>
                    <td>
                      <div className="flex items-center gap-1.5">
                        <span className="font-mono text-slate-800">
                          {row.phone_number || '—'}
                        </span>
                        {row.phone_number ? (
                          <button
                            type="button"
                            onClick={(e) => copyPhone(e, row.phone_number)}
                            className="rounded p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
                            title="Copy phone"
                          >
                            <DocumentDuplicateIcon className="h-3.5 w-3.5" />
                          </button>
                        ) : null}
                      </div>
                    </td>
                    <td className="text-slate-600">
                      {row.message_type || 'OTP'}
                    </td>
                    <td>
                      <span
                        className={`inline-flex rounded-md px-2 py-0.5 text-[10px] font-medium ring-1 ring-inset ${getOutcomeBadgeClasses(
                          row.outcome,
                          row.success
                        )}`}
                      >
                        {formatOutcomeLabel(row.outcome, row.success)}
                      </span>
                    </td>
                    <td className="max-w-[280px] text-slate-700">
                      <span title={issue}>{truncateText(issue, 56)}</span>
                      {row.error_category && !row.success ? (
                        <p className="mt-0.5 text-[10px] text-slate-400">
                          {formatCategoryLabel(row.error_category)}
                        </p>
                      ) : null}
                    </td>
                    <td className="font-mono text-slate-600">
                      {row.provider_code || '—'}
                      {row.http_status != null ? (
                        <span className="ml-1 text-slate-400">HTTP {row.http_status}</span>
                      ) : null}
                    </td>
                    <td>
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          onOpenRow?.(row);
                        }}
                        className="inline-flex items-center gap-0.5 text-[10px] font-medium text-slate-600 hover:text-slate-900"
                      >
                        Details
                        <ChevronRightIcon className="h-3.5 w-3.5" />
                      </button>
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

export default SmsReportTable;
