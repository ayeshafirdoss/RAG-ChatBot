import { useMemo, useState } from 'react';
import StatusBadge from '../common/StatusBadge';
import LoadingSpinner from '../common/LoadingSpinner';
import { formatNumber } from '../../utils/formatters';
import {
  PlayIcon,
  StopIcon,
  PencilSquareIcon,
  TrashIcon,
} from '@heroicons/react/24/outline';

const CampaignList = ({ campaigns, loading, onStart, onStop, onEdit, onDelete }) => {
  const [page, setPage] = useState(1);
  const [pageInput, setPageInput] = useState('1');
  const [pageSize, setPageSize] = useState(10);
  const [searchTerm, setSearchTerm] = useState('');

  const campaignList = campaigns || [];
  const filteredCampaigns = useMemo(() => {
    const term = searchTerm.trim().toLowerCase();
    if (!term) return campaignList;
    return campaignList.filter((campaign) => {
      const haystack = [
        campaign?.campaign_name,
        campaign?.vendor_name,
        campaign?.websocket_url,
        campaign?.status,
        campaign?.campaign_id,
        campaign?.dial_queue_length,
        campaign?.processed_numbers,
        campaign?.successful_calls,
        campaign?.failed_calls,
        campaign?.leads_to_be_dialed,
        campaign?.total_leads,
        campaign?.is_running ? 'running' : 'stopped',
      ]
        .map((value) => String(value ?? '').toLowerCase())
        .join(' ');
      return haystack.includes(term);
    });
  }, [campaignList, searchTerm]);

  if (loading) {
    return (
      <div className="flex justify-center items-center h-64">
        <LoadingSpinner size="lg" />
      </div>
    );
  }

  const totalPages = Math.max(1, Math.ceil(filteredCampaigns.length / pageSize));
  const safePage = Math.min(page, totalPages);
  const startIndex = (safePage - 1) * pageSize;
  const paginatedCampaigns = filteredCampaigns.slice(startIndex, startIndex + pageSize);
  const showingFrom = filteredCampaigns.length === 0 ? 0 : startIndex + 1;
  const showingTo = Math.min(startIndex + pageSize, filteredCampaigns.length);

  if (campaignList.length === 0) {
    return (
      <div className="bg-white shadow rounded-lg p-6">
        <p className="text-center text-gray-500">No campaigns found</p>
      </div>
    );
  }

  return (
    <div className="bg-white shadow rounded-lg overflow-hidden border border-gray-200">
      <div className="px-4 py-3 flex flex-col gap-3 border-b border-gray-200 sm:flex-row sm:items-center sm:justify-between">
        <div className="text-xs text-gray-600">
          Showing {showingFrom}-{showingTo} of {filteredCampaigns.length} campaigns
        </div>
        <div className="w-full sm:w-auto">
          <div className="relative">
            <input
              type="text"
              value={searchTerm}
              onChange={(e) => {
                setSearchTerm(e.target.value);
                setPage(1);
                setPageInput('1');
              }}
              placeholder="Search by campaign or vendor..."
              className="app-filter-search w-full sm:w-64 pl-9 pr-3"
            />
            <span className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-gray-400">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none">
                <path d="M21 21l-4.3-4.3" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
                <circle cx="11" cy="11" r="7" stroke="currentColor" strokeWidth="2" />
              </svg>
            </span>
          </div>
        </div>
      </div>
      <div className="overflow-x-auto">
        <table className="app-table border-collapse">
          <thead>
            <tr className="bg-white border-b border-gray-200">
              <th>Sno</th>
              <th>Process</th>
              <th className="text-center">Active</th>
              <th>Vendor</th>
              <th>Process Type</th>
              <th className="text-right">Dialed Leads</th>
              <th className="text-right">Leads To Be Dialed</th>
              <th className="text-right">Total Leads</th>
              <th className="text-center">Dial Status</th>
              <th className="text-center">Action</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-200">
            {paginatedCampaigns.map((campaign, index) => {
              const isRunning = Boolean(campaign?.is_running);
              const status = isRunning ? 'running' : (campaign?.status || 'stopped');
              const queueLength = Number(campaign?.dial_queue_length || 0);
              const processed = Number(campaign?.processed_numbers || 0);
              const successful = Number(campaign?.successful_calls || 0);
              const failed = Number(campaign?.failed_calls || 0);
              const dialedLeads = processed || (successful + failed);
              const leadsToBeDialed = Number(campaign?.leads_to_be_dialed ?? queueLength);
              const totalLeads = Number(campaign?.total_leads ?? (dialedLeads + leadsToBeDialed));
              return (
                <tr key={campaign.campaign_id} className="hover:bg-gray-50">
                  <td>{startIndex + index + 1}</td>
                  <td className="font-medium text-gray-900">
                    {campaign.campaign_name || `Campaign #${campaign.campaign_id}`}
                  </td>
                  <td className="text-center">{isRunning ? 'Y' : 'N'}</td>
                  <td>
                    {campaign.vendor_name || '-'}
                  </td>
                  <td>
                    <div className="flex flex-col gap-0.5">
                      <span>{campaign.status || '-'}</span>
                      {campaign.did_management_enabled && (
                        <span className="inline-flex w-fit rounded-full bg-indigo-50 px-1.5 py-0.5 text-[10px] font-medium text-indigo-700 border border-indigo-200">
                          DID Mgmt ({campaign.selected_dids?.length || 0})
                        </span>
                      )}
                    </div>
                  </td>
                  <td className="text-right">{formatNumber(dialedLeads)}</td>
                  <td className="text-right">{formatNumber(leadsToBeDialed)}</td>
                  <td className="text-right">{formatNumber(totalLeads)}</td>
                  <td className="text-center">
                    <StatusBadge status={status} />
                  </td>
                  <td className="text-center">
                    <div className="flex items-center justify-center gap-1">
                      {isRunning ? (
                        <button
                          onClick={() => onStop?.(campaign.campaign_id)}
                          className="group p-1 bg-amber-300 text-white rounded-md hover:bg-amber-400"
                          title="Stop"
                          aria-label="Stop campaign"
                        >
                          <StopIcon className="h-3.5 w-3.5 text-white/70 group-hover:text-white/90" />
                        </button>
                      ) : (
                        <button
                          onClick={() => onStart?.(campaign.campaign_id)}
                          className="group p-1 bg-blue-600 text-white rounded-md hover:bg-blue-500"
                          title="Start"
                          aria-label="Start campaign"
                        >
                          <PlayIcon className="h-3.5 w-3.5 text-white/70 group-hover:text-white/90" />
                        </button>
                      )}
                      <button
                        onClick={() => onEdit?.(campaign)}
                        className="group p-1 rounded-md border border-emerald-200 bg-emerald-600 text-emerald-700 hover:bg-emerald-500"
                        title="Edit"
                        aria-label="Edit campaign"
                      >
                        <PencilSquareIcon className="h-3.5 w-3.5 text-white/70 group-hover:text-white/90" />
                      </button>
                      <button
                        onClick={() => onDelete?.(campaign)}
                        className="group p-1 rounded-md border border-red-200 bg-red-300 text-red-700 hover:bg-red-400 focus:outline-none focus-visible:ring-0"
                        title="Delete"
                        aria-label="Delete campaign"
                      >
                        <TrashIcon className="h-3.5 w-3.5 text-white/70 group-hover:text-white/90" />
                      </button>
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <div className="px-4 py-3 border-t border-gray-200 flex flex-col gap-3 text-sm sm:flex-row sm:items-center sm:justify-between">
        <div className="text-gray-600">
          Showing {showingFrom}-{showingTo} of {filteredCampaigns.length} records
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <div className="text-gray-600">Page {safePage} of {totalPages}</div>
          <div className="flex items-center gap-2">
            <span className="text-gray-500">Go to page:</span>
            <input
              type="number"
              min="1"
              max={totalPages}
              value={pageInput}
              onChange={(e) => setPageInput(e.target.value)}
              onBlur={() => {
                const next = Math.min(totalPages, Math.max(1, Number(pageInput) || 1));
                setPage(next);
                setPageInput(String(next));
              }}
              onKeyDown={(e) => {
                if (e.key === 'Enter') {
                  const next = Math.min(totalPages, Math.max(1, Number(pageInput) || 1));
                  setPage(next);
                  setPageInput(String(next));
                }
              }}
              className="w-16 rounded-md border border-gray-300 px-2 py-1 text-sm"
            />
          </div>
          <select
            value={pageSize}
            onChange={(e) => {
              setPageSize(Number(e.target.value));
              setPage(1);
              setPageInput('1');
            }}
            className="rounded-md border border-gray-300 px-2 py-1 text-sm"
          >
            {[10, 20, 30].map((size) => (
              <option key={size} value={size}>
                {size}
              </option>
            ))}
          </select>
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={() => {
                setPage(1);
                setPageInput('1');
              }}
              disabled={safePage <= 1}
              className="px-2 py-1 rounded border border-gray-300 disabled:opacity-50"
            >
              «
            </button>
            <button
              type="button"
              onClick={() => {
                setPage((prev) => Math.max(1, prev - 1));
                setPageInput((prev) => String(Math.max(1, Number(prev) - 1)));
              }}
              disabled={safePage <= 1}
              className="px-2 py-1 rounded border border-gray-300 disabled:opacity-50"
            >
              ‹
            </button>
            <button
              type="button"
              onClick={() => {
                setPage((prev) => Math.min(totalPages, prev + 1));
                setPageInput((prev) => String(Math.min(totalPages, Number(prev) + 1)));
              }}
              disabled={safePage >= totalPages}
              className="px-2 py-1 rounded border border-gray-300 disabled:opacity-50"
            >
              ›
            </button>
            <button
              type="button"
              onClick={() => {
                setPage(totalPages);
                setPageInput(String(totalPages));
              }}
              disabled={safePage >= totalPages}
              className="px-2 py-1 rounded border border-gray-300 disabled:opacity-50"
            >
              »
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};

export default CampaignList;
