import Modal from '../common/Modal';
import StatusBadge from '../common/StatusBadge';
import { formatDate, formatNumber } from '../../utils/formatters';

const JobStatusModal = ({ isOpen, onClose, job }) => {
  if (!job) return null;

  return (
    <Modal isOpen={isOpen} onClose={onClose} title="Job Status" size="lg">
      <div className="space-y-4">
        <div>
          <label className="block text-sm font-medium text-gray-700">Status</label>
          <div className="mt-1">
            <StatusBadge status={job.status} />
          </div>
        </div>
        <div>
          <label className="block text-sm font-medium text-gray-700">File Name</label>
          <div className="mt-1 text-sm text-gray-900">{job.file_name}</div>
        </div>
        <div>
          <label className="block text-sm font-medium text-gray-700">Total Records</label>
          <div className="mt-1 text-sm text-gray-900">{formatNumber(job.total_records || 0)}</div>
        </div>
        <div className="grid grid-cols-2 gap-4">
          <div>
            <label className="block text-sm font-medium text-gray-700">Valid</label>
            <div className="mt-1 text-sm text-gray-900">{formatNumber(job.valid_mobile_numbers || 0)}</div>
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700">Invalid</label>
            <div className="mt-1 text-sm text-gray-900">{formatNumber(job.invalid_mobile_numbers || 0)}</div>
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700">Inserted</label>
            <div className="mt-1 text-sm text-gray-900">{formatNumber(job.inserted_count || 0)}</div>
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700">Skipped</label>
            <div className="mt-1 text-sm text-gray-900">{formatNumber(job.skipped_count || 0)}</div>
          </div>
        </div>
        {job.error_message && (
          <div>
            <label className="block text-sm font-medium text-gray-700">Error</label>
            <div className="mt-1 text-sm text-red-600">{job.error_message}</div>
          </div>
        )}
        <div>
          <label className="block text-sm font-medium text-gray-700">Created At</label>
          <div className="mt-1 text-sm text-gray-900">
            {formatDate(job.created_datetime)}
          </div>
        </div>
      </div>
    </Modal>
  );
};

export default JobStatusModal;
