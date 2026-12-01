import StatusBadge from '../common/StatusBadge';
import { formatDate, formatPhoneNumber } from '../../utils/formatters';

const CallCard = ({ call }) => {
  return (
    <div className="bg-white shadow rounded-lg p-4">
      <div className="flex items-center justify-between mb-2">
        <StatusBadge status={call.status} />
        <span className="text-xs text-gray-500">
          {formatDate(call.created_at, 'HH:mm')}
        </span>
      </div>
      <div className="space-y-1">
        <div className="text-sm">
          <span className="text-gray-500">From: </span>
          <span className="font-medium">{formatPhoneNumber(call.from_number)}</span>
        </div>
        <div className="text-sm">
          <span className="text-gray-500">To: </span>
          <span className="font-medium">{formatPhoneNumber(call.to_number)}</span>
        </div>
      </div>
    </div>
  );
};

export default CallCard;
