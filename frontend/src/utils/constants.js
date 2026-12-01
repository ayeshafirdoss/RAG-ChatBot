// API Configuration
import { normalizeWsUrl } from './wsUrl';

const isBrowser = typeof window !== 'undefined';
const defaultOrigin = isBrowser
  ? `${window.location.protocol}//${window.location.hostname}${window.location.port ? `:${window.location.port}` : ''}`
  : '';
// Same origin as the page — nginx proxies /api/ to the backend (no :8002 in browser).
// Host comes from the browser URL (or VITE_*), not a hardcoded localhost.
export const API_BASE_URL = defaultOrigin || import.meta.env.VITE_API_URL || '';
const wsProtocol = isBrowser && window.location.protocol === 'https:' ? 'wss' : 'ws';
const wsHost = isBrowser
  ? window.location.hostname
  : (import.meta.env.VITE_PUBLIC_HOST || import.meta.env.VITE_WS_HOST || '');
export const DEFAULT_WS_URL = normalizeWsUrl(
  import.meta.env.VITE_WS_URL || (wsHost ? `${wsProtocol}://${wsHost}:9180` : '')
);
export const API_KEY = import.meta.env.VITE_API_KEY || 'DEEPIJA-7F3A9C2D-4B91-8E6A-A1D4C92F7B8E';

// Polling Intervals (in milliseconds)
export const POLL_INTERVALS = {
  DASHBOARD_METRICS: 5000,
  CAMPAIGN_QUEUE: 10000,
  JOB_STATUS: 2000,
  ACTIVE_CALLS: 3000,
};

// Call Statuses
export const CALL_STATUS = {
  INITIATED: 'initiated',
  RINGING: 'ringing',
  CONNECTED: 'connected',
  COMPLETED: 'completed',
  FAILED: 'failed',
  BUSY: 'busy',
  NO_ANSWER: 'no_answer',
  NOT_CONNECTED: 'not_connected',
  CANCELLED: 'cancelled',
};

// Campaign Statuses
export const CAMPAIGN_STATUS = {
  RUNNING: 'running',
  STOPPED: 'stopped',
  PAUSED: 'paused',
};

// Job Statuses
export const JOB_STATUS = {
  PENDING: 'pending',
  PROCESSING: 'processing',
  COMPLETED: 'completed',
  FAILED: 'failed',
};

// Status Colors
export const STATUS_COLORS = {
  initiated: 'bg-blue-100 text-blue-800',
  ringing: 'bg-yellow-100 text-yellow-800',
  connected: 'bg-green-100 text-green-800',
  completed: 'bg-green-100 text-green-800',
  failed: 'bg-red-100 text-red-800',
  busy: 'bg-orange-100 text-orange-800',
  no_answer: 'bg-purple-100 text-purple-800',
  not_connected: 'bg-slate-100 text-slate-700',
  cancelled: 'bg-gray-100 text-gray-800',
  new: 'bg-blue-100 text-blue-800',
  active: 'bg-emerald-100 text-emerald-800',
  inactive: 'bg-gray-100 text-gray-700',
  maintenance: 'bg-amber-100 text-amber-800',
  running: 'bg-green-100 text-green-800',
  stopped: 'bg-gray-100 text-gray-800',
  paused: 'bg-yellow-100 text-yellow-800',
  pending: 'bg-yellow-100 text-yellow-800',
  processing: 'bg-blue-100 text-blue-800',
};
