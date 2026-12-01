import { useMemo, useState } from 'react';

const ListMappingForm = ({
  preview,
  onBack,
  onContinue,
  loading = false,
  duplicateCheck = false,
  onDuplicateCheckChange,
  dupKeys = {},
  onDupKeyChange,
  fieldOptions = [],
}) => {
  const [mapping, setMapping] = useState({});
  const columns = preview?.columns || [];
  const rows = preview?.rows || [];

  const sampleRows = useMemo(() => {
    const filled = [];
    for (let i = 0; i < 3; i += 1) {
      filled.push(rows[i] || []);
    }
    return filled;
  }, [rows]);

  const handleContinue = () => {
    const mobileColumn = Object.keys(mapping).find(
      (col) => mapping[col] === 'Mobile Number'
    );
    const duplicateColumns = Object.keys(dupKeys).filter((col) => dupKeys[col]);
    onContinue({ mobileColumn, duplicateCheck, duplicateColumns, mapping });
  };

  return (
    <div className="space-y-4 text-sm">
      <div />

      <div className="overflow-x-auto border border-gray-200 rounded-lg">
        <table className="min-w-full border-collapse table-fixed">
          <thead>
            <tr className="bg-blue-700 text-white text-xs uppercase tracking-wide">
              {columns.map((col) => (
                <th key={col} className="px-3 py-2 text-left font-semibold">
                  {col}
                </th>
              ))}
            </tr>
            <tr className="bg-blue-50 text-xs">
              {columns.map((col) => {
                const enabled = duplicateCheck;
                const checked = !!dupKeys[col];
                return (
                  <th key={`${col}-dup`} className="px-3 py-2 text-left">
                    <label className={`inline-flex items-center gap-2 ${enabled ? 'text-blue-700' : 'text-gray-400'}`}>
                      <input
                        type="checkbox"
                        disabled={!enabled}
                        checked={checked}
                        onChange={(e) => onDupKeyChange(col, e.target.checked)}
                        className={`h-4 w-4 ${enabled ? 'accent-blue-600' : 'opacity-50'}`}
                      />
                      <span className={`${enabled && checked ? 'font-semibold' : ''}`}>
                        Dup Key
                      </span>
                    </label>
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-200">
            {sampleRows.map((row, idx) => (
              <tr key={`row-${idx}`} className="text-xs text-gray-700">
                {columns.map((col, colIndex) => (
                  <td key={`${col}-${idx}`} className="px-3 py-2">
                    {row[colIndex] ?? ''}
                  </td>
                ))}
              </tr>
            ))}
            <tr className="bg-gray-50">
              {columns.map((col) => (
                <td key={`map-${col}`} className="px-3 py-2">
                  <select
                    value={mapping[col] || ''}
                    onChange={(e) =>
                      setMapping((prev) => ({ ...prev, [col]: e.target.value }))
                    }
                    className="w-full rounded-md border-gray-300 shadow-sm focus:border-primary focus:ring-primary text-xs"
                  >
                    <option value="">-- Basic Fields --</option>
                    {fieldOptions.map((opt) => (
                      <option key={opt} value={opt}>
                        {opt}
                      </option>
                    ))}
                  </select>
                </td>
              ))}
            </tr>
          </tbody>
        </table>
      </div>

      <div className="flex items-center justify-center gap-4">
        <button
          type="button"
          onClick={onBack}
          className="px-6 py-2 bg-gray-600 text-white rounded-md hover:bg-gray-700"
        >
          Back
        </button>
        <button
          type="button"
          onClick={handleContinue}
          disabled={loading}
          className="px-6 py-2 bg-blue-600 text-white rounded-md hover:bg-blue-700 disabled:opacity-50"
        >
          Continue
        </button>
      </div>
    </div>
  );
};

export default ListMappingForm;
