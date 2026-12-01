import { formatInTimeZone, parseUtcDate } from '../../utils/formatters';

export const CALL_TYPE_OPTIONS = [
  { value: '', label: 'All Types' },
  { value: 'OUTBOUND', label: 'Outbound' },
  { value: 'INCOMING', label: 'Inbound' },
];

export const MEDIA_MODE_OPTIONS = [
  { value: '', label: 'All channels' },
  { value: 'phone', label: 'Phone' },
  { value: 'webrtc', label: 'WebRTC' },
];

export const DATE_PRESETS = [
  { id: 'today', label: 'Today' },
  { id: '15d', label: '15 days' },
  { id: '30d', label: '30 days' },
  { id: '90d', label: '90 days' },
  { id: 'all', label: 'All time' },
  { id: 'custom', label: 'Custom' },
];

export const filtersEqual = (a = {}, b = {}) => {
  const keys = new Set([...Object.keys(a), ...Object.keys(b)]);
  for (const key of keys) {
    if (String(a[key] ?? '') !== String(b[key] ?? '')) return false;
  }
  return true;
};

export const emptyFilters = {
  start_date: '',
  end_date: '',
  campaign_id: '',
  list_id: '',
  mobile_number: '',
  call_sid: '',
  call_type: '',
  did_number: '',
  media_mode: '',
  website_call: false,
};

const _epochSec = (value) => {
  if (value == null || value === '') return null;
  if (typeof value === 'number' && Number.isFinite(value)) {
    return value > 1e12 ? value / 1000 : value;
  }
  const parsed = parseUtcDate(value);
  if (!parsed || Number.isNaN(parsed.getTime())) return null;
  return parsed.getTime() / 1000;
};

export const ringingSeconds = (row) => {
  if (!row) return 0;
  // Prefer wall-clock start→answer when both exist (fixes zero ringing when epochs were equal)
  const start = _epochSec(row.call_start);
  const answer = _epochSec(row.call_answer);
  if (start != null && answer != null && answer >= start) {
    return Math.max(0, Math.round(answer - start));
  }
  if (row.ringing_duration != null && Number(row.ringing_duration) >= 0) {
    return Number(row.ringing_duration);
  }
  // Never answered: ringing ≈ total call attempt time
  if (!row.call_answer && Number(row.total_duration) > 0) {
    return Number(row.total_duration);
  }
  const end = _epochSec(row.call_end);
  if (start != null && end != null && !row.call_answer && end >= start) {
    return Math.max(0, Math.round(end - start));
  }
  return 0;
};

export const talkSeconds = (row) => {
  if (!row) return 0;
  const answer = _epochSec(row.call_answer);
  const end = _epochSec(row.call_end);
  if (answer != null && end != null && end >= answer) {
    return Math.max(0, Math.round(end - answer));
  }
  if (row.answer_duration != null && Number(row.answer_duration) >= 0) {
    // If never answered, talk must be 0 even if stale answer_duration exists
    if (!row.call_answer) return 0;
    return Number(row.answer_duration);
  }
  if (row.call_answer && Number(row.total_duration) > 0) {
    const ring = ringingSeconds(row);
    return Math.max(0, Number(row.total_duration) - ring);
  }
  return 0;
};

export const billedSeconds = (row) => {
  if (!row) return 0;
  if (row.billed_minutes != null && Number(row.billed_minutes) >= 0) {
    return Number(row.billed_minutes) * 60;
  }
  const talk = talkSeconds(row);
  if (talk > 0) {
    return Math.ceil(talk / 60) * 60;
  }
  return 0;
};

export const formatDurationHMS = (value) => {
  const totalSeconds = Number(value);
  if (!Number.isFinite(totalSeconds) || totalSeconds < 0) return '—';
  const seconds = Math.floor(totalSeconds);
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const s = seconds % 60;
  const pad = (n) => String(n).padStart(2, '0');
  return `${pad(h)}:${pad(m)}:${pad(s)}`;
};

export const formatCallTypeLabel = (value) => {
  const normalized = String(value || '').trim().toUpperCase();
  if (normalized === 'OUTBOUND') return 'Outbound';
  if (normalized === 'INCOMING' || normalized === 'INBOUND') return 'Inbound';
  return value || '—';
};

/** Phone (g711/livekit) vs WebRTC browser talk — for Call Reports. */
export const formatMediaModeLabel = (value, row = null) => {
  let raw = String(value || row?.media_mode || '')
    .trim()
    .toLowerCase();
  if (!raw && row) {
    const room = String(row.room_name || '');
    if (room.startsWith('ws-talk-')) raw = 'webrtc';
    else if (room.startsWith('g711-')) raw = 'g711';
    else {
      try {
        const cf =
          typeof row.custom_fields === 'string'
            ? JSON.parse(row.custom_fields)
            : row.custom_fields;
        raw = String(cf?.media_mode || cf?.channel || '')
          .trim()
          .toLowerCase();
      } catch {
        /* ignore */
      }
    }
  }
  if (['webrtc', 'browser_ws', 'ws-talk', 'ws_talk'].includes(raw)) return 'WebRTC';
  if (['g711', 'g.711'].includes(raw)) return 'Phone (G.711)';
  if (raw === 'livekit') return 'Phone (LiveKit)';
  if (['phone', 'sip'].includes(raw)) return 'Phone';
  return raw ? String(value || raw) : 'Phone';
};

export const isWebRtcMedia = (row) => {
  const label = formatMediaModeLabel(row?.media_mode, row);
  return label === 'WebRTC';
};

export const isOutbound = (value) => String(value || '').trim().toUpperCase() === 'OUTBOUND';

export const isInbound = (value) => {
  const n = String(value || '').trim().toUpperCase();
  return n === 'INCOMING' || n === 'INBOUND';
};

const normalizeStatus = (status) =>
  String(status || '')
    .trim()
    .toLowerCase()
    .replace(/[\s-]+/g, '_');

const callReachedRinging = (row) => {
  if (!row) return false;
  if (row.ringing_duration != null && Number(row.ringing_duration) >= 0) return true;
  return normalizeStatus(row.call_status) === 'ringing';
};

/** Who ended the call — for detail drawer, not the main Status badge. */
export const resolveDisconnectParty = (row = null) => {
  const hangup = String(row?.hangup_cause || '')
    .trim()
    .toLowerCase()
    .replace(/[\s-]+/g, '_');
  if (!hangup) return null;

  if (
    [
      'caller_disconnected',
      'customer_disconnected',
      'caller',
      'caller_hungup',
      'user_hangup',
      'caller_bye',
      'caller_left',
      'customer_cut',
      'disconnected',
    ].includes(hangup)
  ) {
    return 'Disconnected by customer';
  }
  if (
    [
      'bot_requested_stop',
      'bot_disconnected',
      'bot',
      'agent_stopped',
      'bot_stop',
      'ws_closed',
      'no_websockets',
    ].includes(hangup)
  ) {
    return 'Disconnected by bot';
  }
  if (['agent_disconnected', 'agent', 'agent_hungup'].includes(hangup)) {
    return 'Disconnected by agent';
  }
  return null;
};

const isRingDisconnectHangup = (hangup) =>
  [
    'disconnected',
    'customer_cut',
    'caller_disconnected',
    'customer_disconnected',
    'caller_bye',
    'caller_left',
    'caller_hungup',
    'user_hangup',
  ].includes(hangup);

/** Talk time in seconds (for “cut without lifting” heuristics). */
const talkSecondsForStatus = (row) => {
  if (!row?.call_answer) return 0;
  if (row.answer_duration != null && Number(row.answer_duration) >= 0) {
    return Number(row.answer_duration);
  }
  return 0;
};

export const resolveCallOutcomeLabel = (status, row = null) => {
  const hangup = String(row?.hangup_cause || '').trim().toLowerCase().replace(/[\s-]+/g, '_');
  const key = normalizeStatus(status || row?.call_status);
  const hasAnswer = Boolean(row?.call_answer);
  const talk = talkSecondsForStatus(row);

  // Switched Off only for explicit carrier causes — NOT SIP 480
  // (480 = Temporarily Unavailable / SIP did not take the call → Failed)
  if (
    ['switched_off', 'subscriber_absent', 'user_not_registered', 'not_reachable'].includes(hangup) ||
    ['switched_off', 'switched_off_unreachable'].includes(key)
  ) {
    return 'Switched Off';
  }

  if (
    ['busy', 'user_busy'].includes(key) ||
    ['user_busy', 'busy'].includes(hangup) ||
    hangup === 'invite_rejected_486' ||
    hangup === 'dial_rejected_486'
  ) {
    return 'Busy';
  }

  if (hangup === 'invite_rejected_603' || hangup === 'dial_rejected_603') {
    return 'Declined';
  }

  if (hangup === 'invite_rejected_487' || hangup === 'dial_rejected_487') {
    return 'Cancelled';
  }

  // Answered + completed / caller hung up after a real answer → Connected
  // (who hung up is only in the detail drawer)
  if (
    hasAnswer &&
    (['connected', 'answered', 'completed'].includes(key) ||
      ['caller_disconnected', 'bot_disconnected', 'agent_disconnected', 'normal_clearing'].includes(
        hangup
      ))
  ) {
    return 'Connected';
  }

  // True ring-cut (stored hangup=disconnected, no answer) — not SIP 480
  if (hangup === 'disconnected' || (isRingDisconnectHangup(hangup) && !hasAnswer)) {
    return 'Disconnected';
  }

  // Very short answered cut without lift (≤8s) still Disconnected
  if (isRingDisconnectHangup(hangup) && hasAnswer && talk > 0 && talk <= 8) {
    return 'Disconnected';
  }

  if (
    ['no_answer', 'noanswer', 'missed'].includes(key) ||
    hangup === 'no_user_response' ||
    hangup === 'dial_timeout' ||
    hangup === 'invite_rejected_408' ||
    hangup === 'dial_rejected_408'
  ) {
    if (isRingDisconnectHangup(hangup) && !hasAnswer) {
      return 'Disconnected';
    }
    if (row && !hasAnswer && !callReachedRinging(row) && hangup !== 'no_user_response' && hangup !== 'dial_timeout') {
      return 'Not Connected';
    }
    return 'No Answer';
  }

  if (['not_connected', 'notconnected'].includes(key)) {
    return 'Not Connected';
  }

  // SIP 480 = trunk temporarily unavailable (Failed), not Disconnected
  if (
    key === 'failed' ||
    hangup.includes('g711_dial') ||
    hangup.startsWith('invite_rejected') ||
    hangup.startsWith('dial_rejected') ||
    hangup.includes('sip_call_creation') ||
    hangup.includes('call_initiation') ||
    hangup.includes('websocket_connection') ||
    hangup === 'client_not_found'
  ) {
    return 'Failed';
  }

  if (key === 'completed' && !hasAnswer) {
    if (isRingDisconnectHangup(hangup) || hangup === 'disconnected') {
      return 'Disconnected';
    }
    return 'Not Connected';
  }

  return null;
};

export const getStatusBadgeClasses = (status, row = null) => {
  const label = resolveCallOutcomeLabel(status, row);
  const key = normalizeStatus(status || row?.call_status);

  if (label === 'Connected' || ['connected', 'answered', 'success'].includes(key)) {
    return 'bg-emerald-50 text-emerald-700 ring-emerald-600/15';
  }
  if (
    label === 'Disconnected' ||
    label === 'Customer cut the call' ||
    label === 'Cancelled'
  ) {
    return 'bg-amber-50 text-amber-800 ring-amber-600/20';
  }
  if (label === 'Disconnected by customer') {
    return 'bg-amber-50 text-amber-700 ring-amber-600/15';
  }
  if (label === 'Disconnected by bot') {
    return 'bg-sky-50 text-sky-700 ring-sky-600/15';
  }
  if (label === 'Disconnected by agent') {
    return 'bg-purple-50 text-purple-700 ring-purple-600/15';
  }
  if (label === 'Switched Off') {
    return 'bg-slate-100 text-slate-700 ring-slate-500/15';
  }
  if (label === 'Cancelled' || label === 'Declined' || ['failed', 'error', 'cancelled', 'canceled'].includes(key)) {
    return 'bg-rose-50 text-rose-700 ring-rose-600/15';
  }
  if (label === 'Busy' || ['busy'].includes(key)) {
    return 'bg-amber-50 text-amber-800 ring-amber-600/15';
  }
  if (label === 'No Answer') {
    return 'bg-violet-50 text-violet-700 ring-violet-600/15';
  }
  if (label === 'Not Connected' || ['not_connected', 'notconnected'].includes(key)) {
    return 'bg-slate-100 text-slate-600 ring-slate-500/15';
  }
  if (['ringing', 'initiated', 'queued', 'in_progress', 'inprogress'].includes(key)) {
    return 'bg-sky-50 text-sky-700 ring-sky-600/15';
  }
  return 'bg-slate-100 text-slate-600 ring-slate-500/10';
};

export const formatStatusLabel = (status, row = null) => {
  if (!status) return '—';
  const resolved = resolveCallOutcomeLabel(status, row);
  if (resolved) return resolved;
  return String(status)
    .replace(/[_-]+/g, ' ')
    .replace(/\b\w/g, (c) => c.toUpperCase());
};

/** Human-readable failure / hangup reason for reports (any cause). */
export const formatHangupReason = (row = null) => {
  const raw = String(row?.hangup_cause || '').trim();
  if (!raw) return '';
  const key = raw.toLowerCase().replace(/[\s-]+/g, '_');

  // Normalize dial_rejected_XXX → invite_rejected_XXX for the same meanings
  const sipKey = key.startsWith('dial_rejected_')
    ? `invite_rejected_${key.replace('dial_rejected_', '')}`
    : key;

  const known = {
    // SIP / dial failures (exact report meanings)
    invite_rejected_480: 'SIP 480 Temporarily Unavailable',
    invite_rejected_486: 'Busy',
    invite_rejected_487: 'Cancelled / terminated',
    invite_rejected_503: 'Carrier/service unavailable',
    invite_rejected_603: 'Decline',
    invite_rejected_404: 'Not found',
    invite_rejected_408: 'Timeout',
    g711_dial_failed: 'G.711 dial failed',
    dial_timeout: 'No SIP answer in time',
    sip_call_creation_failed: 'LiveKit SIP create failed',
    websocket_connection_failed: 'Bot WS failed before dial',
    call_initiation_failed: 'Generic initiate error',
    client_not_found: 'Bad ClientId',
    // Other hangups
    no_user_response: 'No Answer',
    user_busy: 'Busy',
    busy: 'Busy',
    normal_clearing: 'Normal clearing',
    caller_bye: 'Disconnected by customer',
    caller_disconnected: 'Disconnected by customer',
    caller_left: 'Disconnected by customer',
    customer_cut: 'Disconnected (did not answer)',
    disconnected: 'Disconnected',
    bot_stop: 'Disconnected by bot',
    bot_disconnected: 'Disconnected by bot',
    bot_requested_stop: 'Disconnected by bot',
    ws_closed: 'Disconnected by bot (WebSocket closed)',
    no_websockets: 'Disconnected by bot (WebSocket unavailable)',
    switched_off: 'Switched Off / Not Reachable',
    not_reachable: 'Not Reachable',
    subscriber_absent: 'Switched Off / Not Reachable',
    user_not_registered: 'Switched Off / Not Reachable',
    websocket_connection_closed: 'WebSocket connection closed',
    watchdog_timeout_queued: 'Queued timeout (watchdog)',
    watchdog_timeout_initiated: 'Dialing timeout (watchdog)',
    watchdog_timeout_ringing: 'Ringing timeout (watchdog)',
  };
  if (known[sipKey]) return known[sipKey];
  if (known[key]) return known[key];
  if (sipKey.startsWith('invite_rejected_')) {
    const code = sipKey.replace('invite_rejected_', '');
    return `SIP ${code} rejected`;
  }
  if (key.startsWith('dial_rejected_')) {
    const code = key.replace('dial_rejected_', '');
    return `SIP ${code} rejected`;
  }
  return raw.replace(/[_-]+/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
};

export const formatAudioQuality = (row = null) => {
  const quality = String(row?.audio_quality || '').trim().toLowerCase();
  const label = String(row?.audio_quality_label || '').trim();
  const reason = String(row?.audio_quality_reason || '').trim();
  if (quality === 'good') {
    return { tone: 'good', text: label || 'Good quality' };
  }
  if (quality === 'issue') {
    return { tone: 'issue', text: label || reason || 'Audio issue' };
  }
  if (quality === 'n/a' || quality === 'na') {
    return { tone: 'na', text: label || 'N/A — not connected' };
  }
  // Dial/setup failures never reached media — treat as N/A
  const hangup = String(row?.hangup_cause || '').toLowerCase();
  if (
    hangup.includes('g711_dial') ||
    hangup.includes('invite_rejected') ||
    hangup.includes('sip_call_creation') ||
    hangup.includes('call_initiation')
  ) {
    return { tone: 'na', text: 'N/A — dial failed' };
  }
  if (!quality && !label) {
    return { tone: 'unknown', text: '—' };
  }
  return { tone: 'unknown', text: label || reason || quality || '—' };
};

export const audioQualityBadgeClasses = (tone) => {
  if (tone === 'good') return 'bg-emerald-50 text-emerald-700 ring-emerald-600/15';
  if (tone === 'issue') return 'bg-rose-50 text-rose-700 ring-rose-600/15';
  if (tone === 'na') return 'bg-slate-100 text-slate-600 ring-slate-500/15';
  return 'bg-slate-50 text-slate-500 ring-slate-400/15';
};

export const shouldShowHangupReason = (row = null) => {
  // Table Status: only show failure reasons under the badge (not disconnect party).
  // Disconnect party belongs in the detail drawer.
  if (resolveDisconnectParty(row) && Boolean(row?.call_answer)) {
    return false;
  }
  const status = normalizeStatus(row?.call_status);
  const hangup = String(row?.hangup_cause || '').trim();
  if (!hangup) return false;
  if (['failed', 'busy', 'no_answer', 'noanswer', 'cancelled', 'canceled', 'error'].includes(status)) {
    return true;
  }
  const key = hangup.toLowerCase().replace(/[\s-]+/g, '_');
  return (
    key.includes('g711') ||
    key.includes('invite_rejected') ||
    key.includes('dial_rejected') ||
    key === 'dial_timeout' ||
    key.includes('sip_call_creation') ||
    key.includes('call_initiation') ||
    key.includes('websocket') ||
    key === 'client_not_found' ||
    key.includes('watchdog')
  );
};

export const toLocalDateInput = (date) => {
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

  if (presetId === '7d') {
    const start = new Date(today);
    start.setDate(start.getDate() - 6);
    return { start_date: toLocalDateInput(start), end_date: end };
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

  if (presetId === '90d') {
    const start = new Date(today);
    start.setDate(start.getDate() - 89);
    return { start_date: toLocalDateInput(start), end_date: end };
  }

  if (presetId === 'all') {
    return { start_date: '', end_date: '' };
  }

  return { start_date: '', end_date: '' };
};

export const detectPreset = (startDate, endDate) => {
  if (!startDate && !endDate) return 'all';
  for (const id of ['today', '15d', '30d', '90d', '7d']) {
    const range = getPresetDateRange(id);
    if (range.start_date === startDate && range.end_date === endDate) return id;
  }
  return null;
};

export const computePageStats = (rows = []) => {
  let outbound = 0;
  let inbound = 0;
  let completed = 0;
  let failed = 0;
  let durationSum = 0;
  let durationCount = 0;

  rows.forEach((row) => {
    if (isOutbound(row.call_type)) outbound += 1;
    else if (isInbound(row.call_type)) inbound += 1;

    const status = normalizeStatus(row.call_status);
    const outcome = resolveCallOutcomeLabel(row.call_status, row);
    if (outcome === 'Connected' || ['connected', 'answered', 'success'].includes(status)) completed += 1;
    if (
      ['failed', 'error', 'busy', 'no_answer', 'noanswer', 'not_connected', 'notconnected', 'cancelled', 'canceled'].includes(status)
      || outcome === 'Not Connected'
      || outcome === 'No Answer'
    ) {
      failed += 1;
    }

    const dur = Number(row.total_duration);
    if (Number.isFinite(dur) && dur >= 0) {
      durationSum += dur;
      durationCount += 1;
    }
  });

  return {
    outbound,
    inbound,
    completed,
    failed,
    avgDuration: durationCount ? durationSum / durationCount : null,
  };
};

export const truncateMiddle = (value, head = 10, tail = 8) => {
  const text = String(value || '');
  if (text.length <= head + tail + 1) return text || '—';
  return `${text.slice(0, head)}…${text.slice(-tail)}`;
};

/** Prefer compact display in the selected country timezone. */
export const formatCallTime = (value, withSeconds = false) => {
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
