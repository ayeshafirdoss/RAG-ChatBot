import api from './api';

/** Outbound dial path: g711 bridge (not LiveKit SIP). Override with VITE_CALL_MODE. */
const CALL_MODE = (import.meta.env.VITE_CALL_MODE || 'g711').trim() || 'g711';

/**
 * Initiate a vendor-based call (server resolves WebSocket URL from vendor config).
 */
export const initiateVendorCall = async (accountId, callData) => {
  const resolvedAccountId = (accountId || '').trim() || 'convox';
  const requestData = {
    vendor_id: Number(callData.vendor_id),
    From: callData.From,
    To: callData.To,
    StatusCallback: callData.StatusCallback || null,
    Mode: callData.Mode || CALL_MODE,
  };
  const response = await api.post(
    `/api/v1/Accounts/${resolvedAccountId}/VendorCalls/connect`,
    requestData
  );
  return response.data;
};

/**
 * Initiate a single call
 */
export const initiateCall = async (accountId, callData) => {
  const resolvedAccountId = (accountId || '').trim() || 'convox';
  const requestData = {
    ClientId: resolvedAccountId,
    From: callData.From,
    To: callData.To,
    WebsocketUrl: callData.WebsocketUrl,
    StatusCallback: callData.StatusCallback || null,
    custom_field: callData.custom_field || null,
    Mode: callData.Mode || CALL_MODE,
  };
  const response = await api.post(
    `/api/v1/Accounts/${resolvedAccountId}/Calls/connect`,
    requestData
  );
  return response.data;
};

/**
 * Initiate multiple calls (bulk)
 */
export const initiateBulkCalls = async (accountId, bulkCallData) => {
  const resolvedAccountId = (accountId || '').trim() || 'convox';
  const requestData = {
    ClientId: resolvedAccountId,
    From: bulkCallData.From,
    To: bulkCallData.To,
    WebsocketUrl: bulkCallData.WebsocketUrl,
    StatusCallback: bulkCallData.StatusCallback || null,
    custom_field: bulkCallData.custom_field || null,
    Mode: bulkCallData.Mode || CALL_MODE,
  };
  const response = await api.post(
    `/api/v1/Accounts/${resolvedAccountId}/MultipleCalls/connect`,
    requestData
  );
  return response.data;
};

/**
 * Get health status
 */
export const getHealth = async () => {
  const response = await api.get('/api/v1/health/status');
  return response.data;
};

/**
 * Get metrics
 */
export const getMetrics = async () => {
  const response = await api.get('/metrics');
  return response.data;
};

/**
 * Get active calls count directly from live_calls table
 */
export const getLiveCallsCount = async () => {
  const response = await api.get('/api/v1/live-calls/count');
  return response.data;
};

/**
 * Get live call details for dashboard table
 */
export const getLiveCallsDetails = async () => {
  const response = await api.get('/api/v1/live-calls');
  return response.data;
};

export const getLiveKitMonitorToken = async (callSid) => {
  const response = await api.get(`/api/v1/live-calls/${encodeURIComponent(callSid)}/monitor/livekit`);
  return response.data;
};

export const getLiveCallTranscript = async (callSid) => {
  const response = await api.get(`/api/v1/live-calls/${encodeURIComponent(callSid)}/transcript`, {
    params: { ts: Date.now() },
    headers: { 'Cache-Control': 'no-cache' },
  });
  return response.data;
};
/**
 * Hangup an active live call
 */
export const hangupLiveCall = async (callSid) => {
  const response = await api.post(`/api/v1/live-calls/${encodeURIComponent(callSid)}/hangup`);
  return response.data;
};

/**
 * Get SIP log events for a call SID
 */
export const getSipLogByCallSid = async (callSid, limit = 200) => {
  const response = await api.get(`/api/v1/live-calls/${encodeURIComponent(callSid)}/sip-log`, {
    params: { limit },
  });
  return response.data;
};

/**
 * Get current IVR/Bot mode
 */
export const getIvrMode = async () => {
  const response = await api.get('/api/v1/system/ivr-mode');
  return response.data;
};

/**
 * Update IVR/Bot mode
 */
export const updateIvrMode = async (mode) => {
  const response = await api.post('/api/v1/system/ivr-mode', { mode });
  return response.data;
};

/**
 * Get current Recording mode
 */
export const getRecordingMode = async () => {
  const response = await api.get('/api/v1/system/recording-mode');
  return response.data;
};

/**
 * Update Recording mode
 */
export const updateRecordingMode = async (mode) => {
  const response = await api.post('/api/v1/system/recording-mode', { mode });
  return response.data;
};
