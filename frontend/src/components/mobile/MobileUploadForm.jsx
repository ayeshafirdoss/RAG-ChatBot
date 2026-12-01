import { useState } from 'react';
import LoadingSpinner from '../common/LoadingSpinner';

const MobileUploadForm = ({ onSubmit, loading = false, campaigns = [], onCancel }) => {
  const [formData, setFormData] = useState({
    list_name: '',
    campaign_id: '',
    list_active: true,
    start_time: '00:00',
    end_time: '23:59',
    multiple_dialing: false,
    duplicate_check: false,
  });
  const [selectedFile, setSelectedFile] = useState(null);
  const [errors, setErrors] = useState({});

  const handleChange = (e) => {
    const { name, value, type, checked, files } = e.target;
    if (type === 'checkbox') {
      setFormData((prev) => ({ ...prev, [name]: checked }));
    } else if (name === 'list_active') {
      setFormData((prev) => ({ ...prev, [name]: value === 'true' }));
    } else if (name === 'multiple_dialing') {
      setFormData((prev) => ({ ...prev, [name]: value === 'true' }));
    } else if (type === 'file') {
      const file = files && files[0] ? files[0] : null;
      setSelectedFile(file);
      if (errors.file) {
        setErrors((prev) => ({ ...prev, file: '' }));
      }
    } else {
      setFormData((prev) => ({ ...prev, [name]: value }));
    }
    if (errors[name]) {
      setErrors((prev) => ({ ...prev, [name]: '' }));
    }
  };

  const validate = () => {
    const newErrors = {};

    if (!formData.list_name.trim()) {
      newErrors.list_name = 'List name is required';
    }

    if (!formData.campaign_id) {
      newErrors.campaign_id = 'Campaign ID is required';
    }

    if (!selectedFile) {
      newErrors.file = 'Please upload a CSV, Excel, or TXT file';
    }

    setErrors(newErrors);
    return Object.keys(newErrors).length === 0;
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    if (validate()) {
      const submitData = new FormData();
      submitData.append('file', selectedFile);
      submitData.append('list_name', formData.list_name.trim());
      submitData.append('campaign_id', formData.campaign_id);
      submitData.append('list_active', formData.list_active);
      submitData.append('start_time', formData.start_time);
      submitData.append('end_time', formData.end_time);
      submitData.append('multiple_dialing', formData.multiple_dialing);
      submitData.append('duplicate_check', formData.duplicate_check);
      onSubmit(submitData);
    }
  };

  const inputBase =
    'w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm text-gray-800 shadow-sm focus:border-blue-500 focus:ring-2 focus:ring-blue-100';
  const inputError = 'border-red-500 focus:border-red-500 focus:ring-red-100';

  return (
    <div className="bg-white rounded-xl border border-gray-200 p-5">
      <form onSubmit={handleSubmit} className="space-y-5">
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          <div className="flex items-center gap-3">
            <label htmlFor="list_name" className="w-32 text-sm font-medium text-gray-700">
              List Name <span className="text-red-500">*</span>
            </label>
            <span className="text-gray-400">:</span>
            <div className="flex-1">
              <input
                type="text"
                id="list_name"
                name="list_name"
                value={formData.list_name}
                onChange={handleChange}
                className={`${inputBase} ${errors.list_name ? inputError : ''}`}
                placeholder="LIST_Normal"
              />
              {errors.list_name && (
                <p className="mt-1 text-sm text-red-600">{errors.list_name}</p>
              )}
            </div>
          </div>

          <div className="flex items-center gap-3">
            <label htmlFor="campaign_id" className="w-32 text-sm font-medium text-gray-700">
              Process <span className="text-red-500">*</span>
            </label>
            <span className="text-gray-400">:</span>
            <div className="flex-1">
              <select
                id="campaign_id"
                name="campaign_id"
                value={formData.campaign_id}
                onChange={handleChange}
                className={`${inputBase} ${errors.campaign_id ? inputError : ''}`}
              >
                <option value="">Select process</option>
                {campaigns.map((campaign) => (
                  <option key={campaign.campaign_id} value={campaign.campaign_id}>
                    {campaign.campaign_name || `Campaign #${campaign.campaign_id}`}
                  </option>
                ))}
              </select>
              {errors.campaign_id && (
                <p className="mt-1 text-sm text-red-600">{errors.campaign_id}</p>
              )}
            </div>
          </div>

          <div className="flex items-center gap-3">
            <label htmlFor="start_time" className="w-32 text-sm font-medium text-gray-700">
              Start Time
            </label>
            <span className="text-gray-400">:</span>
            <input
              type="time"
              id="start_time"
              name="start_time"
              value={formData.start_time}
              onChange={handleChange}
              className={`flex-1 ${inputBase}`}
            />
          </div>

          <div className="flex items-center gap-3">
            <label htmlFor="end_time" className="w-32 text-sm font-medium text-gray-700">
              End Time
            </label>
            <span className="text-gray-400">:</span>
            <input
              type="time"
              id="end_time"
              name="end_time"
              value={formData.end_time}
              onChange={handleChange}
              className={`flex-1 ${inputBase}`}
            />
          </div>

          <div className="flex items-center gap-3">
            <label htmlFor="multiple_dialing" className="w-32 text-sm font-medium text-gray-700">
              Multiple No's Dialing
            </label>
            <span className="text-gray-400">:</span>
            <select
              id="multiple_dialing"
              name="multiple_dialing"
              value={String(formData.multiple_dialing)}
              onChange={handleChange}
              className={`flex-1 ${inputBase}`}
            >
              <option value="false">No</option>
              <option value="true">Yes</option>
            </select>
          </div>
        </div>

        <div className="flex items-center gap-3">
          <label htmlFor="file" className="w-32 text-sm font-medium text-gray-700">
            Upload File <span className="text-red-500">*</span>
          </label>
          <span className="text-gray-400">:</span>
          <div className="flex-1">
            <input
              type="file"
              id="file"
              name="file"
              accept=".csv,.txt,.xlsx,.xls"
              onChange={handleChange}
              className={`block w-full ${inputBase} ${errors.file ? inputError : ''}`}
            />
            {errors.file && <p className="mt-1 text-sm text-red-600">{errors.file}</p>}
          </div>
        </div>

        <div className="flex items-center justify-center gap-4">
          <div className="flex items-center mr-auto">
            <input
              id="duplicate_check"
              name="duplicate_check"
              type="checkbox"
              checked={formData.duplicate_check}
              onChange={handleChange}
              className="h-4 w-4 text-primary focus:ring-primary border-gray-300 rounded"
            />
            <label htmlFor="duplicate_check" className="ml-2 block text-sm text-gray-900">
              Skip duplicate numbers
            </label>
          </div>
          <button
            type="submit"
            disabled={loading}
            className="px-6 py-2 rounded-md border border-emerald-200 bg-emerald-100 text-emerald-700 hover:bg-emerald-300 disabled:opacity-50 disabled:cursor-not-allowed flex items-center"
          >
            {loading ? (
              <>
                <LoadingSpinner size="sm" className="mr-2" />
                Adding...
              </>
            ) : (
              'ADD'
            )}
          </button>
          <button
            type="button"
            onClick={() => {
              setFormData({
                list_name: '',
                campaign_id: '',
                list_active: true,
                start_time: '00:00',
                end_time: '23:59',
                multiple_dialing: false,
                duplicate_check: false,
              });
              setSelectedFile(null);
              if (onCancel) {
                onCancel();
              }
            }}
            className="px-6 py-2 rounded-md border border-red-200 bg-red-100 text-red-700 hover:bg-red-300"
          >
            CANCEL
          </button>
        </div>
      </form>
    </div>
  );
};

export default MobileUploadForm;
