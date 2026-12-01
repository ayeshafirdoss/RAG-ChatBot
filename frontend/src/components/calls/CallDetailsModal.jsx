import Modal from '../common/Modal';
import StatusBadge from '../common/StatusBadge';
import { formatDate, formatPhoneNumber } from '../../utils/formatters';

const CallDetailsModal = ({ isOpen, onClose, call }) => {
  if (!call) return null;

  return (
    <Modal isOpen={isOpen} onClose={onClose} title="Call Details" size="lg">
      <div className="space-y-4">
        <div>
          <label className="block text-sm font-medium text-gray-700">Status</label>
          <div className="mt-1">
            <StatusBadge status={call.status} />
          </div>
        </div>
        <div>
          <label className="block text-sm font-medium text-gray-700">From</label>
          <div className="mt-1 text-sm text-gray-900">
            {formatPhoneNumber(call.from_number)}
          </div>
        </div>
        <div>
          <label className="block text-sm font-medium text-gray-700">To</label>
          <div className="mt-1 text-sm text-gray-900">
            {formatPhoneNumber(call.to_number)}
          </div>
        </div>
        <div>
          <label className="block text-sm font-medium text-gray-700">Created At</label>
          <div className="mt-1 text-sm text-gray-900">
            {formatDate(call.created_at)}
          </div>
        </div>
        {call.call_id && (
          <div>
            <label className="block text-sm font-medium text-gray-700">Call ID</label>
            <div className="mt-1 text-sm text-gray-900 font-mono">{call.call_id}</div>
          </div>
        )}
      </div>
    </Modal>
  );
};

export default CallDetailsModal;
