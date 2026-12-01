import { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { ArrowPathIcon } from '@heroicons/react/24/outline';
import { getSmsReports } from '../services/smsReportService';
import SmsReportStats from '../components/sms-reports/SmsReportStats';
import SmsReportFilters from '../components/sms-reports/SmsReportFilters';
import SmsReportTable from '../components/sms-reports/SmsReportTable';
import SmsReportDetailDrawer from '../components/sms-reports/SmsReportDetailDrawer';
import CallHistoryPagination from '../components/call-history/CallHistoryPagination';
import {
  emptyFilters,
  filtersEqual,
  getPresetDateRange,
} from '../components/sms-reports/smsReportUtils';

const defaultFilters = () => ({
  ...emptyFilters,
  ...getPresetDateRange('15d'),
});

const SmsReports = () => {
  const [filters, setFilters] = useState(defaultFilters);
  const [appliedFilters, setAppliedFilters] = useState(defaultFilters);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);
  const [selectedRow, setSelectedRow] = useState(null);

  const queryParams = useMemo(
    () => ({
      page,
      size: pageSize,
      ...Object.fromEntries(
        Object.entries(appliedFilters).filter(([, value]) => {
          if (value === '' || value === null || value === false || value === undefined) return false;
          return true;
        })
      ),
    }),
    [page, pageSize, appliedFilters]
  );

  const {
    data: reportData,
    isLoading,
    isFetching,
    refetch,
  } = useQuery({
    queryKey: ['sms-reports', queryParams],
    queryFn: () => getSmsReports(queryParams),
    placeholderData: (prev) => prev,
  });

  const rows = reportData?.records || [];
  const total = reportData?.total || 0;
  const totalPages = reportData?.total_pages || 0;
  const summary = reportData?.summary || {
    total,
    success_count: rows.filter((r) => r.success).length,
    error_count: rows.filter((r) => !r.success).length,
  };
  const isApplying = isFetching;

  const handleApply = () => {
    if (isApplying) return;
    if (filtersEqual(filters, appliedFilters)) return;
    setPage(1);
    setAppliedFilters({ ...filters });
  };

  const handleReset = () => {
    const next = defaultFilters();
    if (filtersEqual(next, appliedFilters) && filtersEqual(next, filters)) return;
    setFilters(next);
    setAppliedFilters(next);
    setPage(1);
  };

  const handleRemoveChip = (key) => {
    if (key === 'start_date') {
      const nextFilters = { ...filters, start_date: '', end_date: '' };
      const nextApplied = { ...appliedFilters, start_date: '', end_date: '' };
      setFilters(nextFilters);
      setAppliedFilters(nextApplied);
      setPage(1);
      return;
    }
    const nextFilters = { ...filters, [key]: '' };
    const nextApplied = { ...appliedFilters, [key]: '' };
    setFilters(nextFilters);
    setAppliedFilters(nextApplied);
    setPage(1);
  };

  const activeChips = useMemo(() => {
    const chips = [];
    if (appliedFilters.start_date || appliedFilters.end_date) {
      chips.push({
        key: 'start_date',
        label: 'Dates',
        value: `${appliedFilters.start_date || '…'} → ${appliedFilters.end_date || '…'}`,
      });
    }
    if (appliedFilters.outcome) {
      chips.push({
        key: 'outcome',
        label: 'Outcome',
        value: appliedFilters.outcome === 'error' ? 'Error' : 'Success',
      });
    }
    if (appliedFilters.phone_number) {
      chips.push({
        key: 'phone_number',
        label: 'Phone',
        value: appliedFilters.phone_number,
      });
    }
    if (appliedFilters.provider_code) {
      chips.push({
        key: 'provider_code',
        label: 'Code',
        value: appliedFilters.provider_code,
      });
    }
    if (appliedFilters.message_type) {
      chips.push({
        key: 'message_type',
        label: 'Type',
        value: appliedFilters.message_type,
      });
    }
    if (appliedFilters.account_id) {
      chips.push({
        key: 'account_id',
        label: 'Account',
        value: appliedFilters.account_id,
      });
    }
    return chips;
  }, [appliedFilters]);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3 app-page-header">
        <div>
          <h2 className="app-page-title">SMS Reports</h2>
          <p className="app-page-subtitle">
            Monitor OTP SMS deliveries and inspect provider errors
          </p>
        </div>
        <button
          type="button"
          onClick={() => refetch()}
          className="inline-flex items-center gap-1.5 rounded-md border border-slate-200 bg-white px-2.5 py-1.5 text-[13px] font-medium text-slate-600 hover:bg-slate-50"
        >
          <ArrowPathIcon className={`h-4 w-4 ${isFetching ? 'animate-spin' : ''}`} />
          Refresh
        </button>
      </div>

      <SmsReportStats summary={summary} loading={isLoading} />

      <SmsReportFilters
        filters={filters}
        setFilters={setFilters}
        onApply={handleApply}
        onReset={handleReset}
        isApplying={isApplying}
        activeChips={activeChips}
        onRemoveChip={handleRemoveChip}
      />

      <SmsReportTable rows={rows} loading={isLoading} onOpenRow={setSelectedRow} />

      <CallHistoryPagination
        page={page}
        pageSize={pageSize}
        total={total}
        totalPages={totalPages}
        rowsOnPage={rows.length}
        onPageChange={(next) => setPage(Math.max(1, next))}
        onPageSizeChange={(size) => {
          setPageSize(size);
          setPage(1);
        }}
      />

      <SmsReportDetailDrawer row={selectedRow} onClose={() => setSelectedRow(null)} />
    </div>
  );
};

export default SmsReports;
