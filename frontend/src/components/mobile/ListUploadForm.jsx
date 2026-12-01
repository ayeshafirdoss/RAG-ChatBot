import { useState } from 'react';

const SAMPLE_CSV = [
  'name,mobile_number',
  'Rahul Sharma,9876543210',
  'Priya Nair,919876543210',
  'Amit Verma,09876543210',
].join('\n');

const downloadSampleCsv = () => {
  const blob = new Blob([SAMPLE_CSV], { type: 'text/csv;charset=utf-8;' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = 'campaign_list_sample.csv';
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
};

const ListUploadForm = ({ list, onNext, loading = false, onCancel }) => {
  const [file, setFile] = useState(null);
  const [errors, setErrors] = useState({});

  const handleSubmit = (e) => {
    e.preventDefault();
    const nextErrors = {};
    if (!file) {
      nextErrors.file = 'File is required';
    }
    setErrors(nextErrors);
    if (Object.keys(nextErrors).length > 0) {
      return;
    }

    const formData = new FormData();
    formData.append('file', file);
    onNext(formData);
  };

  const inputBase =
    'flex-1 rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm text-gray-800 shadow-sm focus:border-blue-500 focus:ring-2 focus:ring-blue-100';
  const inputError = 'border-red-500 focus:border-red-500 focus:ring-red-100';

  return (
    <form onSubmit={handleSubmit} className="space-y-4 text-sm">
      <div className="flex items-center gap-3">
        <label className="w-20 text-gray-700">List</label>
        <span className="text-gray-400">:</span>
        <input
          type="text"
          value={list?.list_name || ''}
          readOnly
          className={`${inputBase} bg-gray-100`}
        />
      </div>
      <div className="flex items-center gap-3">
        <label className="w-20 text-gray-700">Crm</label>
        <span className="text-gray-400">:</span>
        <input
          type="text"
          value={list?.campaign_name || list?.campaign_id || ''}
          readOnly
          className={`${inputBase} bg-gray-100`}
        />
      </div>
      <div className="flex items-center gap-3">
        <label className="w-20 text-gray-700">File</label>
        <span className="text-gray-400">:</span>
        <div className="flex-1">
          <input
            type="file"
            accept=".csv,.txt,.xlsx,.xls"
            onChange={(e) => setFile(e.target.files?.[0] || null)}
            className={`block w-full ${inputBase} ${errors.file ? inputError : ''}`}
          />
          {errors.file && <div className="text-red-600 text-xs mt-1">{errors.file}</div>}
        </div>
      </div>
      <div className="text-[11px] text-gray-600 text-center space-y-1">
        <p>Use .csv (comma), .txt (tab), or .xlsx/.xls. The header must include mobile_number.</p>
        <p>
          Number can be 10 digits starting with 6, 7, 8, or 9. A 91 country code or a leading 0 is
          accepted and removed. Name is optional and mapped on the next step.
        </p>
        <button
          type="button"
          onClick={downloadSampleCsv}
          className="text-blue-700 underline hover:text-blue-900"
        >
          Download sample CSV
        </button>
      </div>
      <div className="flex items-center justify-center gap-4">
        <button
          type="submit"
          disabled={loading}
          className="px-6 py-2 rounded-md border border-emerald-200 bg-emerald-100 text-emerald-700 hover:bg-emerald-300 disabled:opacity-50"
        >
          Next
        </button>
        <button
          type="button"
          onClick={onCancel}
          className="px-6 py-2 rounded-md border border-red-200 bg-red-100 text-red-700 hover:bg-red-300"
        >
          CANCEL
        </button>
      </div>
    </form>
  );
};

export default ListUploadForm;
