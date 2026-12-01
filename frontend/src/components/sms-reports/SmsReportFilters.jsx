import { useRef, useState } from 'react';
import { FunnelIcon, MagnifyingGlassIcon, XMarkIcon } from '@heroicons/react/24/outline';
import {
  DATE_PRESETS,
  OUTCOME_OPTIONS,
  detectPreset,
  getPresetDateRange,
} from './smsReportUtils';

const fieldClass = 'app-filter w-full bg-white';

const openDatePicker = (input) => {
  if (!input) return;
  input.focus();
  if (typeof input.showPicker === 'function') {
    try {
      input.showPicker();
    } catch {
      // ignore
    }
  }
};

const SmsReportFilters = ({
  filters,
  setFilters,
  onApply,
  onReset,
  isApplying = false,
  activeChips = [],
  onRemoveChip,
}) => {
  const startDateRef = useRef(null);
  const [forceCustom, setForceCustom] = useState(false);

  const matchedPreset = detectPreset(filters.start_date, filters.end_date);
  const activePreset = forceCustom || !matchedPreset ? 'custom' : matchedPreset;

  const handleChange = (e) => {
    const { name, value } = e.target;
    if (name === 'start_date' || name === 'end_date') setForceCustom(true);
    setFilters((prev) => ({ ...prev, [name]: value }));
  };

  const handleRangeChange = (e) => {
    const presetId = e.target.value;
    if (presetId === 'custom') {
      setForceCustom(true);
      requestAnimationFrame(() => openDatePicker(startDateRef.current));
      return;
    }
    setForceCustom(false);
    const range = getPresetDateRange(presetId);
    setFilters((prev) => ({ ...prev, ...range }));
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    if (isApplying) return;
    onApply();
  };

  return (
    <form onSubmit={handleSubmit} className="app-panel p-4 space-y-3">
      <div className="flex flex-col gap-3 lg:flex-row lg:items-end">
        <div className="grid flex-1 grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <div className="space-y-1">
            <label className="text-xs font-medium text-slate-500">Date range</label>
            <select value={activePreset} onChange={handleRangeChange} className={fieldClass}>
              {DATE_PRESETS.map((preset) => (
                <option key={preset.id} value={preset.id}>
                  {preset.label}
                </option>
              ))}
            </select>
          </div>

          <div className="space-y-1">
            <label className="text-xs font-medium text-slate-500">From</label>
            <input
              ref={startDateRef}
              type="date"
              name="start_date"
              value={filters.start_date}
              onChange={handleChange}
              className={fieldClass}
            />
          </div>

          <div className="space-y-1">
            <label className="text-xs font-medium text-slate-500">To</label>
            <input
              type="date"
              name="end_date"
              value={filters.end_date}
              onChange={handleChange}
              className={fieldClass}
            />
          </div>

          <div className="space-y-1">
            <label className="text-xs font-medium text-slate-500">Outcome</label>
            <select
              name="outcome"
              value={filters.outcome}
              onChange={handleChange}
              className={fieldClass}
            >
              {OUTCOME_OPTIONS.map((opt) => (
                <option key={opt.value || 'all'} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>

          <div className="space-y-1">
            <label className="text-xs font-medium text-slate-500">Phone</label>
            <div className="relative">
              <MagnifyingGlassIcon className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
              <input
                type="text"
                name="phone_number"
                value={filters.phone_number}
                onChange={handleChange}
                placeholder="Last 10 digits"
                className="app-filter-search w-full pl-8"
              />
            </div>
          </div>

          <div className="space-y-1">
            <label className="text-xs font-medium text-slate-500">Provider code</label>
            <input
              type="text"
              name="provider_code"
              value={filters.provider_code}
              onChange={handleChange}
              placeholder="e.g. 6001"
              className={fieldClass}
            />
          </div>

          <div className="space-y-1">
            <label className="text-xs font-medium text-slate-500">Type</label>
            <input
              type="text"
              name="message_type"
              value={filters.message_type}
              onChange={handleChange}
              placeholder="OTP"
              className={fieldClass}
            />
          </div>

          <div className="space-y-1">
            <label className="text-xs font-medium text-slate-500">Account ID</label>
            <input
              type="text"
              name="account_id"
              value={filters.account_id}
              onChange={handleChange}
              placeholder="Optional"
              className={fieldClass}
            />
          </div>
        </div>

        <div className="flex shrink-0 items-center gap-2">
          <button
            type="submit"
            disabled={isApplying}
            className="inline-flex items-center gap-1.5 rounded-md bg-slate-800 px-3 py-1.5 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-50"
          >
            <FunnelIcon className="h-3.5 w-3.5" />
            Apply
          </button>
          <button
            type="button"
            onClick={() => {
              setForceCustom(false);
              onReset();
            }}
            className="rounded-md border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-600 hover:bg-slate-50"
          >
            Reset
          </button>
        </div>
      </div>

      {activeChips.length > 0 && (
        <div className="flex flex-wrap gap-1.5 pt-1">
          {activeChips.map((chip) => (
            <span
              key={chip.key}
              className="inline-flex items-center gap-1 rounded-md bg-slate-100 px-2 py-1 text-[11px] text-slate-600"
            >
              <span className="font-medium text-slate-500">{chip.label}:</span>
              {chip.value}
              <button
                type="button"
                onClick={() => onRemoveChip(chip.key)}
                className="rounded p-0.5 text-slate-400 hover:bg-slate-200 hover:text-slate-600"
              >
                <XMarkIcon className="h-3 w-3" />
              </button>
            </span>
          ))}
        </div>
      )}
    </form>
  );
};

export default SmsReportFilters;
