import { formatNumber } from '../../utils/formatters';
import StatIcon from '../common/StatIcon';

const formatPercent = (value) => {
  if (typeof value !== 'number') {
    return '—';
  }
  return `${value.toFixed(1)}%`;
};

const DashboardStats = ({
  metrics,
  outboundCallsCount,
  incomingCallsCount,
  incomingRedisQueued,
  outboundRedisQueued,
  activeCampaigns,
  ivrMode,
  onChangeIvrMode,
  ivrUpdating,
  systemLoad,
}) => {
  const outboundCalls = typeof outboundCallsCount === 'number'
    ? outboundCallsCount
    : (metrics?.calls?.outbound_live_calls ?? 0);
  const incomingCalls = typeof incomingCallsCount === 'number' ? incomingCallsCount : 0;
  const activeCalls = outboundCalls + incomingCalls;

  const campaignList = activeCampaigns?.active_campaigns || [];
  const activeCampaignCount = campaignList.length;
  const campaignRedisQueue = campaignList.reduce(
    (acc, campaign) => acc + Number(campaign?.dial_queue_length || 0),
    0
  );
  const incomingQueue = Number(incomingRedisQueued || 0);
  const outgoingQueue = outboundRedisQueued == null
    ? campaignRedisQueue
    : Number(outboundRedisQueued || 0);
  const cpsLimit = metrics?.calls?.cps_limit || 0;

  const stats = [
    {
      name: 'Active Calls',
      value: formatNumber(activeCalls),
      icon: 'phone',
      iconBg: 'bg-indigo-50 text-indigo-600',
      hint: 'Inbound + outbound',
    },
    {
      name: 'Outbound Calls',
      value: formatNumber(outboundCalls),
      icon: 'phone',
      iconBg: 'bg-sky-50 text-sky-600',
      hint: 'Campaign / dialer live',
    },
    {
      name: 'Incoming Calls',
      value: formatNumber(incomingCalls),
      icon: 'phone',
      iconBg: 'bg-teal-50 text-teal-600',
      hint: 'Answered / in progress',
    },
    {
      name: 'Campaigns',
      value: formatNumber(activeCampaignCount),
      icon: 'users',
      iconBg: 'bg-emerald-50 text-emerald-600',
    },
    {
      name: 'Redis Queue',
      value: formatNumber(incomingQueue + outgoingQueue),
      icon: 'queue',
      iconBg: 'bg-violet-50 text-violet-600',
      isRedisQueueCard: true,
      incomingQueue,
      outgoingQueue,
    },
    {
      name: 'CPS Limit',
      value: formatNumber(cpsLimit),
      icon: 'bolt',
      iconBg: 'bg-amber-50 text-amber-600',
      hint: 'Operator limit',
    },
    {
      name: 'Mode',
      value: ivrMode === 'ivr' ? 'IVR' : 'Bot',
      icon: 'dial',
      iconBg: 'bg-slate-100 text-slate-600',
      isModeCard: true,
    },
    {
      name: 'System Load',
      value: formatPercent(systemLoad?.cpu_usage_percent),
      icon: 'list',
      iconBg: 'bg-slate-100 text-slate-600',
      isSystemLoadCard: true,
    },
  ];

  return (
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-4 xl:grid-cols-8">
      {stats.map((stat) => (
        <div key={stat.name} className="app-stat-card">
          <div className="flex items-start justify-between gap-2">
            <div className="min-w-0">
              <p className="app-stat-label">{stat.name}</p>
              <p className="app-stat-value">{stat.value}</p>
            </div>
            <div className={`shrink-0 rounded-md p-1.5 ${stat.iconBg}`}>
              <StatIcon name={stat.icon} className="h-4 w-4" />
            </div>
          </div>

          {stat.hint && (
            <p className="mt-1.5 text-[11px] text-slate-400">{stat.hint}</p>
          )}

          {stat.isModeCard && (
            <div className="mt-2 inline-flex rounded-md border border-slate-200 bg-slate-50 p-0.5">
              <button
                type="button"
                onClick={() => onChangeIvrMode?.('ivr')}
                disabled={ivrUpdating || ivrMode === 'ivr'}
                className={`rounded px-2 py-0.5 text-[11px] font-medium ${
                  ivrMode === 'ivr'
                    ? 'bg-white text-slate-900 shadow-sm'
                    : 'text-slate-500 hover:text-slate-700'
                } disabled:opacity-60`}
              >
                IVR
              </button>
              <button
                type="button"
                onClick={() => onChangeIvrMode?.('bot')}
                disabled={ivrUpdating || ivrMode === 'bot'}
                className={`rounded px-2 py-0.5 text-[11px] font-medium ${
                  ivrMode === 'bot'
                    ? 'bg-white text-slate-900 shadow-sm'
                    : 'text-slate-500 hover:text-slate-700'
                } disabled:opacity-60`}
              >
                Bot
              </button>
            </div>
          )}

          {stat.isRedisQueueCard && (
            <div className="mt-2 space-y-0.5 text-[11px] text-slate-500">
              <div className="flex justify-between gap-2">
                <span>Incoming</span>
                <span className="tabular-nums">{formatNumber(stat.incomingQueue)}</span>
              </div>
              <div className="flex justify-between gap-2">
                <span>Outgoing</span>
                <span className="tabular-nums">{formatNumber(stat.outgoingQueue)}</span>
              </div>
            </div>
          )}

          {stat.isSystemLoadCard && (
            <div className="mt-2 space-y-0.5 text-[11px] text-slate-500">
              <div className="flex justify-between">
                <span>CPU</span>
                <span className="tabular-nums">{formatPercent(systemLoad?.cpu_usage_percent)}</span>
              </div>
              <div className="flex justify-between">
                <span>RAM</span>
                <span className="tabular-nums">{formatPercent(systemLoad?.memory_usage_percent)}</span>
              </div>
              <div className="flex justify-between">
                <span>Disk</span>
                <span className="tabular-nums">{formatPercent(systemLoad?.disk_usage_percent)}</span>
              </div>
            </div>
          )}
        </div>
      ))}
    </div>
  );
};

export default DashboardStats;
