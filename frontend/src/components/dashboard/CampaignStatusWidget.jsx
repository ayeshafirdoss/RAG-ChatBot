import { useMemo, useState } from 'react';
import { formatNumber } from '../../utils/formatters';
import StatusBadge from '../common/StatusBadge';

const CampaignStatusWidget = ({ campaigns }) => {
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const pageSize = 5;
  const activeCampaigns = campaigns?.active_campaigns || [];
  const normalizedSearch = search.trim().toLowerCase();

  const filteredCampaigns = useMemo(() => {
    if (!normalizedSearch) return activeCampaigns;
    return activeCampaigns.filter((campaign) => {
      const name = String(campaign?.campaign_name || '').toLowerCase();
      const id = String(campaign?.campaign_id || '');
      return name.includes(normalizedSearch) || id.includes(normalizedSearch);
    });
  }, [activeCampaigns, normalizedSearch]);

  const totalPages = Math.max(1, Math.ceil(filteredCampaigns.length / pageSize));
  const safePage = Math.min(page, totalPages);
  const startIndex = (safePage - 1) * pageSize;
  const paginatedCampaigns = filteredCampaigns.slice(startIndex, startIndex + pageSize);

  return (
    <div className="app-panel">
      <div className="app-panel-header">
        <h3 className="app-panel-title">Active Campaigns</h3>
        <input
          type="text"
          value={search}
          onChange={(e) => {
            setSearch(e.target.value);
            setPage(1);
          }}
          className="app-input w-52"
          placeholder="Search name or ID"
        />
      </div>
      <div className="app-panel-body">
        {filteredCampaigns.length === 0 ? (
          <p className="text-[13px] text-slate-500">No active campaigns</p>
        ) : (
          <div className="space-y-2">
            {paginatedCampaigns.map((campaign, index) => (
              <div
                key={campaign.campaign_id}
                className="flex items-center justify-between rounded-md border border-slate-100 bg-slate-50/80 px-3 py-2"
              >
                <div className="min-w-0">
                  <div className="truncate text-[13px] font-medium text-slate-800">
                    {startIndex + index + 1}.{' '}
                    {campaign.campaign_name || `Campaign #${campaign.campaign_id}`}
                  </div>
                  <div className="text-[11px] text-slate-500">
                    Queue: {formatNumber(campaign.dial_queue_length || 0)}
                  </div>
                </div>
                <StatusBadge status="running" />
              </div>
            ))}
            <div className="flex items-center justify-between pt-1 text-[12px] text-slate-500">
              <span>
                Page {safePage} of {totalPages}
              </span>
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => setPage((prev) => Math.max(1, prev - 1))}
                  disabled={safePage <= 1}
                  className="rounded border border-slate-200 px-2 py-0.5 disabled:opacity-40"
                >
                  Prev
                </button>
                <button
                  type="button"
                  onClick={() => setPage((prev) => Math.min(totalPages, prev + 1))}
                  disabled={safePage >= totalPages}
                  className="rounded border border-slate-200 px-2 py-0.5 disabled:opacity-40"
                >
                  Next
                </button>
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
};

export default CampaignStatusWidget;
