import { useMemo, useState, useCallback } from 'react';
import { useQuery } from '@tanstack/react-query';
import { ArrowDownTrayIcon, ArrowPathIcon } from '@heroicons/react/24/outline';
import Cookies from 'js-cookie';
import toast from 'react-hot-toast';
import { getCallHistory, downloadCallHistory } from '../services/callHistoryService';
import { getAllCampaigns, getAvailableDids } from '../services/campaignService';
import { getMobileLists } from '../services/mobileService';
import { API_BASE_URL } from '../utils/constants';
import { getSelectedTimeZone } from '../context/TimezoneContext';
import { useAuth } from '../context/AuthContext';
import CallHistoryStats from '../components/call-history/CallHistoryStats';
import CallHistoryFilters from '../components/call-history/CallHistoryFilters';
import CallHistoryTable from '../components/call-history/CallHistoryTable';
import CallHistoryPagination from '../components/call-history/CallHistoryPagination';
import CallHistoryDetailDrawer from '../components/call-history/CallHistoryDetailDrawer';
import {
  computePageStats,
  emptyFilters,
  filtersEqual,
  formatCallTypeLabel,
  formatMediaModeLabel,
  getPresetDateRange,
} from '../components/call-history/callHistoryUtils';

const defaultFilters = () => ({
  ...emptyFilters,
  ...getPresetDateRange('30d'),
});

/** Same token sources as services/api.js — cookie first (CPASS), then localStorage / AuthContext. */
const getPlaybackAccessToken = (contextToken) => {
  if (typeof window === 'undefined') return contextToken || '';
  return (
    Cookies.get('user_access_token') ||
    contextToken ||
    localStorage.getItem('accessToken') ||
    ''
  );
};

const CallHistory = () => {
  const { accessToken } = useAuth();

  const [filters, setFilters] = useState(defaultFilters);
  const [appliedFilters, setAppliedFilters] = useState(defaultFilters);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);
  const [showMore, setShowMore] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [selectedRow, setSelectedRow] = useState(null);

  const { data: campaignsData } = useQuery({
    queryKey: ['campaigns'],
    queryFn: getAllCampaigns,
  });

  const { data: listData } = useQuery({
    queryKey: ['mobile-lists'],
    queryFn: getMobileLists,
  });

  const { data: didsData } = useQuery({
    queryKey: ['available-dids'],
    queryFn: () => getAvailableDids(),
  });

  const queryParams = useMemo(
    () => ({
      page,
      size: pageSize,
      timezone: getSelectedTimeZone(),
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
    data: callHistoryData,
    isLoading,
    isFetching,
    refetch,
  } = useQuery({
    queryKey: ['call-history', queryParams],
    queryFn: () => getCallHistory(queryParams),
    placeholderData: (prev) => prev,
  });

  const rows = callHistoryData?.records || [];
  const total = callHistoryData?.total || 0;
  const totalPages = callHistoryData?.total_pages || 0;
  const campaigns = campaignsData?.campaigns || campaignsData?.active_campaigns || [];
  const lists = listData?.lists || [];
  const pageStats = useMemo(() => computePageStats(rows), [rows]);
  const isApplying = isFetching;

  const handleApply = () => {
    if (isApplying) return;
    // Same filters → no API call (rate-limit safe)
    if (filtersEqual(filters, appliedFilters)) return;
    setPage(1);
    setAppliedFilters({ ...filters });
  };

  const handleQuickApply = (nextFilters) => {
    setFilters(nextFilters);
    setAppliedFilters(nextFilters);
    setPage(1);
  };

  const handleReset = () => {
    const next = defaultFilters();
    if (filtersEqual(next, appliedFilters) && filtersEqual(next, filters)) return;
    setFilters(next);
    setAppliedFilters(next);
    setPage(1);
    setShowMore(false);
  };

  const handleDownload = async () => {
    if (downloading) return;
    setDownloading(true);
    try {
      const params = Object.fromEntries(
        Object.entries(appliedFilters).filter(([, value]) => {
          if (value === '' || value === null || value === false || value === undefined) return false;
          return true;
        })
      );
      params.timezone = getSelectedTimeZone();
      const blob = await downloadCallHistory(params);
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      const start = appliedFilters.start_date || 'all';
      const end = appliedFilters.end_date || 'all';
      link.href = url;
      link.download = `call-report-${start}-to-${end}.csv`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
    } catch (error) {
      toast.error(error?.message || 'Could not download the report');
    } finally {
      setDownloading(false);
    }
  };

  const handleRemoveChip = (key) => {
    const clearedValue = key === 'website_call' ? false : '';
    const nextFilters = { ...filters, [key]: clearedValue };
    const nextApplied = { ...appliedFilters, [key]: clearedValue };
    setFilters(nextFilters);
    setAppliedFilters(nextApplied);
    setPage(1);
  };

  const activeChips = useMemo(() => {
    const chips = [];
    if (appliedFilters.call_type) {
      chips.push({
        key: 'call_type',
        label: 'Type',
        value: formatCallTypeLabel(appliedFilters.call_type),
      });
    }
    if (appliedFilters.media_mode) {
      chips.push({
        key: 'media_mode',
        label: 'Channel',
        value: formatMediaModeLabel(appliedFilters.media_mode),
      });
    }
    if (appliedFilters.start_date || appliedFilters.end_date) {
      chips.push({
        key: 'start_date',
        label: 'Dates',
        value: `${appliedFilters.start_date || '…'} → ${appliedFilters.end_date || '…'}`,
      });
    }
    if (appliedFilters.campaign_id) {
      const campaign = campaigns.find(
        (c) => String(c.campaign_id) === String(appliedFilters.campaign_id)
      );
      chips.push({
        key: 'campaign_id',
        label: 'Campaign',
        value: campaign?.campaign_name || `#${appliedFilters.campaign_id}`,
      });
    }
    if (appliedFilters.list_id) {
      const list = lists.find((l) => String(l.list_id) === String(appliedFilters.list_id));
      chips.push({
        key: 'list_id',
        label: 'List',
        value: list?.list_name || `#${appliedFilters.list_id}`,
      });
    }
    if (appliedFilters.mobile_number) {
      chips.push({
        key: 'mobile_number',
        label: 'Mobile',
        value: appliedFilters.mobile_number,
      });
    }
    if (appliedFilters.call_sid) {
      chips.push({
        key: 'call_sid',
        label: 'Call ID',
        value: appliedFilters.call_sid,
      });
    }
    if (appliedFilters.did_number) {
      chips.push({
        key: 'did_number',
        label: 'DID',
        value: appliedFilters.did_number,
      });
    }
    if (appliedFilters.website_call) {
      chips.push({
        key: 'website_call',
        label: 'Website',
        value: 'Website calls only',
      });
    }
    return chips;
  }, [appliedFilters, campaigns, lists]);

  // Date chip clears both start and end
  const onRemoveChip = (key) => {
    if (key === 'start_date') {
      const nextFilters = { ...filters, start_date: '', end_date: '' };
      const nextApplied = { ...appliedFilters, start_date: '', end_date: '' };
      setFilters(nextFilters);
      setAppliedFilters(nextApplied);
      setPage(1);
      return;
    }
    handleRemoveChip(key);
  };

  const getRecordingSrc = useCallback(
    (rowOrValue) => {
      const tokenToUse = getPlaybackAccessToken(accessToken);

      const withToken = (url) => {
        if (tokenToUse) {
          url.searchParams.set('access_token', tokenToUse);
        }
        return url.toString();
      };

      // Prefer DB path; fall back to call_sid lookup when path is missing.
      let raw = '';
      let callSid = '';
      if (rowOrValue && typeof rowOrValue === 'object') {
        raw = String(rowOrValue.recording_url || '').trim();
        callSid = String(rowOrValue.call_sid || '').trim();
      } else {
        raw = String(rowOrValue || '').trim();
      }

      if (raw) {
        if (raw.startsWith('http://') || raw.startsWith('https://')) {
          // Absolute third-party URL — leave as-is.
          try {
            const abs = new URL(raw);
            if (tokenToUse && abs.origin === window.location.origin) {
              abs.searchParams.set('access_token', tokenToUse);
              return abs.toString();
            }
          } catch {
            /* ignore */
          }
          return raw;
        }
        const url = new URL(`${API_BASE_URL}/api/v1/call-history/recording-file`);
        url.searchParams.set('path', raw);
        return withToken(url);
      }

      if (callSid) {
        const url = new URL(
          `${API_BASE_URL}/api/v1/call-history/${encodeURIComponent(callSid)}/recording`
        );
        return withToken(url);
      }

      return '';
    },
    [accessToken]
  );

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3 app-page-header">
        <div>
          <h2 className="app-page-title">Call Reports</h2>
          <p className="app-page-subtitle">Inspect, filter, and review call outcomes</p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={handleDownload}
            disabled={downloading || isLoading}
            className="inline-flex items-center gap-1.5 rounded-md border border-slate-200 bg-white px-2.5 py-1.5 text-[13px] font-medium text-slate-600 hover:bg-slate-50 disabled:opacity-60"
          >
            <ArrowDownTrayIcon className={`h-4 w-4 ${downloading ? 'animate-pulse' : ''}`} />
            {downloading ? 'Downloading' : 'Download'}
          </button>
          <button
            type="button"
            onClick={() => refetch()}
            className="inline-flex items-center gap-1.5 rounded-md border border-slate-200 bg-white px-2.5 py-1.5 text-[13px] font-medium text-slate-600 hover:bg-slate-50"
          >
            <ArrowPathIcon className={`h-4 w-4 ${isFetching ? 'animate-spin' : ''}`} />
            Refresh
          </button>
        </div>
      </div>

      <CallHistoryStats
        total={total}
        billedMinutes={callHistoryData?.billed_minutes ?? null}
        outboundCount={callHistoryData?.outbound_count ?? null}
        inboundCount={callHistoryData?.inbound_count ?? null}
        completedCount={callHistoryData?.completed_count ?? null}
        unsuccessfulCount={callHistoryData?.unsuccessful_count ?? null}
        avgDurationSeconds={callHistoryData?.avg_duration_seconds ?? null}
        pageStats={pageStats}
        loading={isLoading}
      />

      <CallHistoryFilters
        filters={filters}
        setFilters={setFilters}
        campaigns={campaigns}
        lists={lists}
        dids={didsData?.dids || []}
        showMore={showMore}
        setShowMore={setShowMore}
        onApply={handleApply}
        onReset={handleReset}
        onQuickApply={handleQuickApply}
        isApplying={isApplying}
        activeChips={activeChips}
        onRemoveChip={onRemoveChip}
      />

      <CallHistoryTable
        rows={rows}
        loading={isLoading}
        onOpenRow={setSelectedRow}
      />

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

      <CallHistoryDetailDrawer
        row={selectedRow}
        recordingSrc={selectedRow ? getRecordingSrc(selectedRow) : ''}
        onClose={() => setSelectedRow(null)}
      />
    </div>
  );
};


export default CallHistory;
