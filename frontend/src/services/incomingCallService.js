import api from './api';

export const getIncomingLiveCalls = async () => {
  const response = await api.get('/api/v1/incoming/live-calls');
  return response.data;
};

export const hangupIncomingCall = async (callSid) => {
  const response = await api.post(`/api/v1/live-calls/${encodeURIComponent(callSid)}/hangup`);
  return response.data;
};

export const getIncomingIvrMode = async () => {
  const response = await api.get('/api/v1/incoming/flags');
  const mode = (response.data?.INCOMING_MODE || 'bot').toLowerCase();
  return { mode };
};

export const updateIncomingIvrMode = async (mode) => {
  const normalized = String(mode || '').toLowerCase();
  const response = await api.post(`/api/v1/incoming/flags/mode/${encodeURIComponent(normalized)}`);
  return response.data;
};

export const getIncomingRecordingMode = async () => {
  const response = await api.get('/api/v1/incoming/flags');
  const enabled = String(response.data?.ENABLE_RECORDING || 'true').toLowerCase();
  const recordingEnabled = ['1', 'true', 'yes', 'on'].includes(enabled);
  return { recording_enabled: recordingEnabled };
};

export const updateIncomingRecordingMode = async (enabled) => {
  const state = enabled ? 'on' : 'off';
  const response = await api.post(`/api/v1/incoming/flags/recording/${state}`);
  const raw = response.data?.enabled ?? response.data?.recording_enabled ?? response.data?.ENABLE_RECORDING ?? state;
  const normalized = String(raw).toLowerCase();
  return { recording_enabled: ['1', 'true', 'yes', 'on'].includes(normalized) };
};
