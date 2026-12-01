import { formatDistanceToNow } from 'date-fns';
import { getSelectedTimeZone } from '../context/TimezoneContext';

const hasExplicitZone = (raw) => /[zZ]$/.test(raw) || /[+-]\d{2}:\d{2}$/.test(raw);

/**
 * Parse API datetimes as UTC. Naive values (no Z/offset) are treated as UTC.
 */
export const parseUtcDate = (date) => {
  if (!date && date !== 0) return null;
  if (date instanceof Date) return Number.isNaN(date.getTime()) ? null : date;
  const raw = String(date).trim();
  if (!raw) return null;
  const normalized = raw.includes('T') ? raw : raw.replace(' ', 'T');
  const parsed = new Date(hasExplicitZone(normalized) ? normalized : `${normalized}Z`);
  return Number.isNaN(parsed.getTime()) ? null : parsed;
};

export const formatInTimeZone = (date, options = {}) => {
  const parsed = parseUtcDate(date);
  if (!parsed) return date ? String(date) : 'N/A';
  const timeZone = options.timeZone || getSelectedTimeZone();
  const { timeZone: _ignored, ...intlOptions } = options;
  return parsed.toLocaleString(undefined, {
    timeZone,
    ...intlOptions,
  });
};

/**
 * Format date to readable string in the selected country timezone.
 */
export const formatDate = (date, formatStr = 'PPp') => {
  if (!date) return 'N/A';
  const parsed = parseUtcDate(date);
  if (!parsed) return 'Invalid Date';
  const timeZone = getSelectedTimeZone();
  try {
    if (formatStr === 'HH:mm') {
      return parsed.toLocaleString(undefined, {
        timeZone,
        hour: '2-digit',
        minute: '2-digit',
        hour12: false,
      });
    }
    if (formatStr === 'yyyy-MM-dd' || formatStr === 'P') {
      return parsed.toLocaleDateString('en-CA', {
        timeZone,
        year: 'numeric',
        month: '2-digit',
        day: '2-digit',
      });
    }
    return parsed.toLocaleString(undefined, {
      timeZone,
      year: 'numeric',
      month: 'short',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
    });
  } catch (error) {
    return 'Invalid Date';
  }
};

/**
 * Format date as relative time (e.g., "2 hours ago")
 */
export const formatRelativeTime = (date) => {
  if (!date) return 'N/A';
  try {
    const dateObj = parseUtcDate(date);
    if (!dateObj) return 'Invalid Date';
    return formatDistanceToNow(dateObj, { addSuffix: true });
  } catch (error) {
    return 'Invalid Date';
  }
};

/**
 * Format phone number
 */
export const formatPhoneNumber = (phone) => {
  if (!phone) return '';
  // Remove all non-digit characters
  const cleaned = phone.replace(/\D/g, '');
  // Format as (XXX) XXX-XXXX for US numbers
  if (cleaned.length === 10) {
    return `(${cleaned.slice(0, 3)}) ${cleaned.slice(3, 6)}-${cleaned.slice(6)}`;
  }
  return phone;
};

/**
 * Format file size
 */
export const formatFileSize = (bytes) => {
  if (bytes === 0) return '0 Bytes';
  const k = 1024;
  const sizes = ['Bytes', 'KB', 'MB', 'GB'];
  const i = Math.floor(Math.log(bytes) / Math.log(k));
  return Math.round(bytes / Math.pow(k, i) * 100) / 100 + ' ' + sizes[i];
};

/**
 * Format number with commas
 */
export const formatNumber = (num) => {
  if (num === null || num === undefined) return '0';
  return num.toString().replace(/\B(?=(\d{3})+(?!\d))/g, ',');
};
