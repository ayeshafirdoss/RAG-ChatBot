import { formatInTimeZone, parseUtcDate } from '../../utils/formatters';

export const OUTCOME_OPTIONS = [
  { value: '', label: 'All outcomes' },
  { value: 'success', label: 'Success' },
  { value: 'error', label: 'Error' },
];

export const DATE_PRESETS = [
  { id: 'today', label: 'Today' },
  { id: '15d', label: '15 days' },
  { id: '30d', label: '30 days' },
  { id: 'custom', label: 'Custom' },
];

export const emptyFilters = {
  start_date: '',
  end_date: '',
  phone_number: '',
  outcome: '',
  message_type: '',
  provider_code: '',
  account_id: '',
};

export const filtersEqual = (a = {}, b = {}) => {
  const keys = new Set([...Object.keys(a), ...Object.keys(b)]);
  for (const key of keys) {
    if (String(a[key] ?? '') !== String(b[key] ?? '')) return false;
  }
  return true;
};

const toLocalDateInput = (date) => {
  const y = date.getFullYear();
  const m = String(date.getMonth() + 1).padStart(2, '0');
  const d = String(date.getDate()).padStart(2, '0');
  return `${y}-${m}-${d}`;
};

export const getPresetDateRange = (presetId) => {
  const today = new Date();
  const end = toLocalDateInput(today);

  if (presetId === 'today') {
    return { start_date: end, end_date: end };
  }

  if (presetId === '15d') {
    const start = new Date(today);
    start.setDate(start.getDate() - 14);
    return { start_date: toLocalDateInput(start), end_date: end };
  }

  if (presetId === '30d') {
    const start = new Date(today);
    start.setDate(start.getDate() - 29);
    return { start_date: toLocalDateInput(start), end_date: end };
  }

  return { start_date: '', end_date: '' };
};

export const detectPreset = (startDate, endDate) => {
  if (!startDate && !endDate) return null;
  for (const id of ['today', '15d', '30d']) {
    const range = getPresetDateRange(id);
    if (range.start_date === startDate && range.end_date === endDate) return id;
  }
  return null;
};

export const formatSmsTime = (value, withSeconds = false) => {
  if (!value) return '—';
  const parsed = parseUtcDate(value);
  if (!parsed) return String(value).trim();
  return formatInTimeZone(parsed, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    ...(withSeconds ? { second: '2-digit' } : {}),
  });
};

export const getOutcomeBadgeClasses = (outcome, success) => {
  const ok = success === true || String(outcome || '').toLowerCase() === 'success';
  if (ok) return 'bg-emerald-50 text-emerald-700 ring-emerald-600/15';
  return 'bg-rose-50 text-rose-700 ring-rose-600/15';
};

export const formatOutcomeLabel = (outcome, success) => {
  if (success === true || String(outcome || '').toLowerCase() === 'success') return 'Success';
  return 'Error';
};

export const formatCategoryLabel = (category) => {
  if (!category) return '—';
  return String(category)
    .replace(/[_-]+/g, ' ')
    .replace(/\b\w/g, (c) => c.toUpperCase());
};

export const truncateText = (value, max = 48) => {
  const text = String(value || '');
  if (!text) return '—';
  if (text.length <= max) return text;
  return `${text.slice(0, max)}…`;
};
