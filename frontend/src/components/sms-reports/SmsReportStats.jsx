import { formatNumber } from '../../utils/formatters';

const SmsReportStats = ({ summary = {}, loading }) => {
  const total = summary.total ?? 0;
  const success = summary.success_count ?? 0;
  const errors = summary.error_count ?? 0;
  const rate =
    total > 0 ? `${((success / total) * 100).toFixed(1)}%` : '—';

  const stats = [
    { label: 'Total sends', value: formatNumber(total), hint: 'Filtered' },
    { label: 'Delivered / accepted', value: formatNumber(success) },
    { label: 'Failed', value: formatNumber(errors) },
    { label: 'Success rate', value: rate },
  ];

  return (
    <div className={`grid grid-cols-2 gap-3 sm:grid-cols-4 ${loading ? 'opacity-60' : ''}`}>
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

export default SmsReportStats;
