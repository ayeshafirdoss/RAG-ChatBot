import { useEffect } from 'react';
import { DocumentDuplicateIcon, XMarkIcon } from '@heroicons/react/24/outline';
import toast from 'react-hot-toast';
import {
  formatCategoryLabel,
  formatOutcomeLabel,
  formatSmsTime,
  getOutcomeBadgeClasses,
} from './smsReportUtils';

const Row = ({ label, children }) => (
  <div className="grid grid-cols-[120px_1fr] gap-3 border-b border-slate-100 py-2.5 last:border-0">
    <dt className="pt-0.5 text-xs font-medium text-slate-400">{label}</dt>
    <dd className="min-w-0 break-all text-sm text-slate-800">{children}</dd>
  </div>
);

const SmsReportDetailDrawer = ({ row, onClose }) => {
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

  const isOk = row.success === true || String(row.outcome || '').toLowerCase() === 'success';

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
              SMS notification detail
            </p>
            <h3 className="mt-1 truncate font-mono text-sm font-semibold text-slate-900">
              {row.phone_number || '—'}
            </h3>
            <div className="mt-2 flex flex-wrap gap-1.5">
              <span
                className={`inline-flex rounded-md px-2 py-0.5 text-[11px] font-medium ring-1 ring-inset ${getOutcomeBadgeClasses(
                  row.outcome,
                  row.success
                )}`}
              >
                {formatOutcomeLabel(row.outcome, row.success)}
              </span>
              <span className="inline-flex rounded-md bg-slate-50 px-2 py-0.5 text-[11px] font-medium text-slate-600 ring-1 ring-inset ring-slate-500/10">
                {row.message_type || 'OTP'}
              </span>
              {row.provider ? (
                <span className="inline-flex rounded-md bg-slate-50 px-2 py-0.5 text-[11px] font-medium text-slate-600 ring-1 ring-inset ring-slate-500/10">
                  {row.provider}
                </span>
              ) : null}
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
          {!isOk && (
            <div className="mb-4 rounded-md border border-rose-100 bg-rose-50 px-3 py-2.5">
              <p className="text-xs font-semibold uppercase tracking-wide text-rose-600">
                What went wrong
              </p>
              <p className="mt-1 text-sm text-rose-900">
                {row.error_message || formatCategoryLabel(row.error_category) || 'Unknown error'}
              </p>
              {row.error_category ? (
                <p className="mt-1 text-[11px] text-rose-700/80">
                  Category: {formatCategoryLabel(row.error_category)}
                </p>
              ) : null}
            </div>
          )}

          <dl>
            <Row label="Time">{formatSmsTime(row.created_datetime, true)}</Row>
            <Row label="Phone">
              <div className="flex items-start gap-2">
                <span className="font-mono">{row.phone_number || '—'}</span>
                {row.phone_number ? (
                  <button
                    type="button"
                    onClick={() => copy(row.phone_number, 'Phone')}
                    className="rounded p-0.5 text-slate-400 hover:bg-slate-100"
                  >
                    <DocumentDuplicateIcon className="h-4 w-4" />
                  </button>
                ) : null}
              </div>
            </Row>
            <Row label="HTTP status">{row.http_status ?? '—'}</Row>
            <Row label="Provider code">{row.provider_code || '—'}</Row>
            <Row label="Provider req ID">{row.provider_req_id || '—'}</Row>
            <Row label="Account">{row.account_id || '—'}</Row>
            <Row label="User key">{row.user_key || '—'}</Row>
            <Row label="Tenant">{row.tenant_id || '—'}</Row>
            <Row label="Log ID">{row.id ?? '—'}</Row>
            <Row label="Provider body">
              <pre className="max-h-48 overflow-auto whitespace-pre-wrap rounded-md bg-slate-50 p-2 font-mono text-[11px] text-slate-700">
                {row.provider_response || '—'}
              </pre>
            </Row>
          </dl>
        </div>
      </aside>
    </div>
  );
};

export default SmsReportDetailDrawer;
