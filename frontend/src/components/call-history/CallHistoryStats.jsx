import { formatDurationHMS } from './callHistoryUtils';
import { formatNumber } from '../../utils/formatters';

const CallHistoryStats = ({
  total = 0,
  billedMinutes = null,
  outboundCount = null,
  inboundCount = null,
  completedCount = null,
  unsuccessfulCount = null,
  avgDurationSeconds = null,
  pageStats,
  loading,
}) => {
  const avgSource = avgDurationSeconds ?? pageStats?.avgDuration;
  const avg = avgSource == null ? '—' : formatDurationHMS(avgSource);
  const billed =
    billedMinutes == null || billedMinutes === '' ? '—' : formatNumber(billedMinutes);

  const stats = [
    { label: 'Total', value: formatNumber(total), hint: 'Filtered' },
    { label: 'Billed minutes', value: billed, hint: 'Filtered, rounded up' },
    { label: 'Completed', value: formatNumber(completedCount ?? pageStats?.completed ?? 0), hint: 'Filtered' },
    { label: 'Unsuccessful', value: formatNumber(unsuccessfulCount ?? pageStats?.failed ?? 0), hint: 'Filtered' },
    { label: 'Avg duration', value: avg, hint: 'Filtered' },
    {
      label: 'Outbound',
      value: formatNumber(outboundCount ?? pageStats?.outbound ?? 0),
      hint: 'Filtered',
    },
    {
      label: 'Inbound',
      value: formatNumber(inboundCount ?? pageStats?.inbound ?? 0),
      hint: 'Filtered',
    },
  ];

  return (
    <div className={`grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-7 ${loading ? 'opacity-60' : ''}`}>
      {stats.map((stat) => (
        <div key={stat.label} className="app-stat-card">
          <p className="app-stat-label">{stat.label}</p>
          <p className="app-stat-value">{stat.value}</p>
          {stat.hint ? <p className="mt-0.5 text-[11px] text-slate-400">{stat.hint}</p> : null}
        </div>
      ))}
    </div>
  );
};

export default CallHistoryStats;
