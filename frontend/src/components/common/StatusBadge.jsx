import { STATUS_COLORS } from '../../utils/constants';

const StatusBadge = ({ status, className = '' }) => {
  const colorClass = STATUS_COLORS[status?.toLowerCase()] || 'bg-gray-100 text-gray-800';
  
  return (
    <span
      className={`inline-flex items-center px-2 py-0.5 rounded-md text-[11px] font-medium ${colorClass} ${className}`}
    >
      {status || 'Unknown'}
    </span>
  );
};

export default StatusBadge;
