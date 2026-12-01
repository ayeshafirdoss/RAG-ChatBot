import { useRef, useState } from 'react';
import { FunnelIcon, MagnifyingGlassIcon, XMarkIcon } from '@heroicons/react/24/outline';
import {
  CALL_TYPE_OPTIONS,
  DATE_PRESETS,
  MEDIA_MODE_OPTIONS,
  detectPreset,
  getPresetDateRange,
  toLocalDateInput,
} from './callHistoryUtils';

const fieldClass = 'app-filter w-full bg-white';

const openDatePicker = (input) => {
  if (!input) return;
  input.focus();
  if (typeof input.showPicker === 'function') {
    try {
      input.showPicker();
    } catch {
      // Some browsers only allow showPicker from a direct user gesture; focus is enough.
    }
  }
};

const CallHistoryFilters = ({
  filters,
  setFilters,
  campaigns,
  lists,
  dids = [],
  showMore,
  setShowMore,
  onApply,
  onReset,
  onQuickApply,
  isApplying = false,
  activeChips,
  onRemoveChip,
}) => {
  const startDateRef = useRef(null);
  const [forceCustom, setForceCustom] = useState(false);

  const matchedPreset = detectPreset(filters.start_date, filters.end_date);
  const activePreset = forceCustom || !matchedPreset ? 'custom' : matchedPreset;

  const today = toLocalDateInput(new Date());

  const handleChange = (e) => {
    const { name, value } = e.target;
    if (name === 'start_date' || name === 'end_date') {
      setForceCustom(true);
    }
    if (name === 'end_date' && value && value > today) {
      return;
    }
    setFilters((prev) => ({ ...prev, [name]: value }));
  };

  const handleCallTypeChange = (e) => {
    const value = e.target.value;
    const next = { ...filters, call_type: value };
    setFilters(next);
    onQuickApply?.(next);
  };

  const handleMediaModeChange = (e) => {
    const value = e.target.value;
    const next = { ...filters, media_mode: value };
    setFilters(next);
    onQuickApply?.(next);
  };

  const handleDidNumberChange = (e) => {
    const value = e.target.value;
    const next = { ...filters, did_number: value };
    setFilters(next);
    onQuickApply?.(next);
  };

  const handleWebsiteCallToggle = () => {
    setFilters((prev) => ({ ...prev, website_call: !prev.website_call }));
  };

  const handleRangeChange = (e) => {
    const presetId = e.target.value;

    if (presetId === 'custom') {
      setForceCustom(true);
      // Let Custom stay selected, then open the start-date calendar.
      requestAnimationFrame(() => openDatePicker(startDateRef.current));
      return;
    }

    setForceCustom(false);
    const range = getPresetDateRange(presetId);
    const next = { ...filters, ...range };
    setFilters(next);
    onQuickApply?.(next);
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    if (isApplying) return;
    onApply();
  };

  const handleResetClick = () => {
    setForceCustom(false);
    onReset();
  };

  const customDateClass =
    activePreset === 'custom'
      ? `${fieldClass} border-sky-300 ring-2 ring-sky-100`
      : fieldClass;

  return (
    <form onSubmit={handleSubmit} className="app-panel p-4 space-y-3">
      <div className="flex flex-col gap-3 lg:flex-row lg:items-end">
        <div className="grid flex-1 grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-5">
          <div className="space-y-1">
            <label className="text-xs font-medium text-slate-500">Date range</label>
            <select
              value={activePreset}
              onChange={handleRangeChange}
              className={fieldClass}
            >
              {DATE_PRESETS.map((preset) => (
                <option key={preset.id} value={preset.id}>
                  {preset.label}
                </option>
              ))}
            </select>
          </div>

          <div className="space-y-1">
            <label className="text-xs font-medium text-slate-500">Call type</label>
            <select
              name="call_type"
              value={filters.call_type}
              onChange={handleCallTypeChange}
              className={fieldClass}
            >
              {CALL_TYPE_OPTIONS.map((option) => (
                <option key={option.value || 'all'} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </div>

          <div className="space-y-1">
            <label className="text-xs font-medium text-slate-500">Channel</label>
            <select
              name="media_mode"
              value={filters.media_mode || ''}
              onChange={handleMediaModeChange}
              className={fieldClass}
            >
              {MEDIA_MODE_OPTIONS.map((option) => (
                <option key={option.value || 'all-channels'} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </div>

          <div className="space-y-1">
            <label className="text-xs font-medium text-slate-500">Search</label>
            <div className="relative">
              <MagnifyingGlassIcon className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
              <input
                type="text"
                name="mobile_number"
                value={filters.mobile_number}
                onChange={handleChange}
                className="app-filter-search w-full pl-8"
                placeholder="Mobile number"
              />
            </div>
          </div>

          <div className="space-y-1">
            <label className="text-xs font-medium text-slate-500">
              Start date
              {activePreset === 'custom' ? (
                <span className="ml-1 font-normal text-sky-600">· pick date</span>
              ) : null}
            </label>
            <input
              ref={startDateRef}
              type="date"
              name="start_date"
              value={filters.start_date}
              onChange={handleChange}
              onClick={(e) => openDatePicker(e.currentTarget)}
              className={customDateClass}
            />
          </div>

          <div className="space-y-1">
            <label className="text-xs font-medium text-slate-500">
              End date
              {activePreset === 'custom' ? (
                <span className="ml-1 font-normal text-sky-600">· pick date</span>
              ) : null}
            </label>
            <input
              type="date"
              name="end_date"
              value={filters.end_date}
              max={today}
              onChange={handleChange}
              onClick={(e) => openDatePicker(e.currentTarget)}
              className={customDateClass}
            />
          </div>
        </div>

        <div className="flex shrink-0 flex-wrap items-center gap-3">
          <div className="flex items-center gap-2 rounded-md border border-slate-200 bg-white px-3 py-1.5">
            <span className="text-xs font-medium text-slate-600 whitespace-nowrap">
              Website calls
            </span>
            <button
              type="button"
              role="switch"
              aria-checked={Boolean(filters.website_call)}
              aria-label="Website calls only"
              onClick={handleWebsiteCallToggle}
              className={`relative inline-flex h-5 w-9 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 ease-in-out focus:outline-none focus:ring-2 focus:ring-slate-300 focus:ring-offset-1 ${
                filters.website_call ? 'bg-slate-900' : 'bg-slate-200'
              }`}
            >
              <span
                className={`pointer-events-none inline-block h-4 w-4 transform rounded-full bg-white shadow ring-0 transition duration-200 ease-in-out ${
                  filters.website_call ? 'translate-x-4' : 'translate-x-0'
                }`}
              />
            </button>
          </div>
          <button
            type="button"
            onClick={() => setShowMore((v) => !v)}
            className={`inline-flex items-center gap-1.5 rounded-md border px-3 py-1.5 text-xs font-medium transition-colors ${
              showMore
                ? 'border-slate-300 bg-slate-50 text-slate-800'
                : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-50'
            }`}
          >
            <FunnelIcon className="h-3.5 w-3.5" />
            More
          </button>
          <button
            type="button"
            onClick={handleResetClick}
            className="rounded-md border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-600 hover:bg-slate-50"
          >
            Reset
          </button>
          <button
            type="submit"
            disabled={isApplying}
            className={`rounded-md px-3 py-1.5 text-sm font-medium transition-colors ${
              isApplying
                ? 'cursor-not-allowed bg-slate-200 text-slate-400'
                : 'bg-slate-900 text-white hover:bg-slate-800'
            }`}
          >
            {isApplying ? 'Loading…' : 'Apply'}
          </button>
        </div>
      </div>

      {showMore && (
        <div className="grid grid-cols-1 gap-3 border-t border-slate-100 pt-3 sm:grid-cols-2 lg:grid-cols-4">
          <div className="space-y-1">
            <label className="text-xs font-medium text-slate-500">DID number</label>
            <select
              name="did_number"
              value={filters.did_number || ''}
              onChange={handleDidNumberChange}
              className={fieldClass}
            >
              <option value="">All DIDs</option>
              {dids.map((did) => {
                const val = typeof did === 'string' ? did : (did?.did_number || did?.number || String(did));
                return (
                  <option key={val} value={val}>
                    {val}
                  </option>
                );
              })}
            </select>
          </div>
          <div className="space-y-1">
            <label className="text-xs font-medium text-slate-500">Campaign</label>
            <select
              name="campaign_id"
              value={filters.campaign_id}
              onChange={handleChange}
              className={fieldClass}
            >
              <option value="">All campaigns</option>
              {campaigns.map((c) => (
                <option key={c.campaign_id} value={c.campaign_id}>
                  {c.campaign_name || `Campaign #${c.campaign_id}`}
                </option>
              ))}
            </select>
          </div>
          <div className="space-y-1">
            <label className="text-xs font-medium text-slate-500">List</label>
            <select
              name="list_id"
              value={filters.list_id}
              onChange={handleChange}
              className={fieldClass}
            >
              <option value="">All lists</option>
              {lists.map((l) => (
                <option key={l.list_id} value={l.list_id}>
                  {l.list_name || `List #${l.list_id}`}
                </option>
              ))}
            </select>
          </div>
          <div className="space-y-1">
            <label className="text-xs font-medium text-slate-500">Call ID</label>
            <input
              type="text"
              name="call_sid"
              value={filters.call_sid}
              onChange={handleChange}
              className={fieldClass}
              placeholder="Exact call SID"
            />
          </div>
        </div>
      )}

      {activeChips.length > 0 && (
        <div className="flex flex-wrap gap-2 border-t border-slate-100 pt-3">
          {activeChips.map((chip) => (
            <button
              key={chip.key}
              type="button"
              onClick={() => onRemoveChip(chip.key)}
              className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-200"
            >
              <span className="text-slate-500">{chip.label}:</span>
              {chip.value}
              <XMarkIcon className="h-3.5 w-3.5 text-slate-400" />
            </button>
          ))}
        </div>
      )}
    </form>
  );
};

export default CallHistoryFilters;
