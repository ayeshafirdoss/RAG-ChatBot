import api from './api';

export const listVendors = async (params = {}) => {
  const response = await api.get('/api/v1/vendors', { params });
  return response.data;
};

export const createVendor = async (payload) => {
  const response = await api.post('/api/v1/vendors', payload);
  return response.data;
};

export const updateVendor = async (vendorId, payload) => {
  const response = await api.put(`/api/v1/vendors/${vendorId}`, payload);
  return response.data;
};

export const getVendor = async (vendorId) => {
  const response = await api.get(`/api/v1/vendors/${vendorId}`);
  return response.data;
};

export const deleteVendor = async (vendorId) => {
  const response = await api.delete(`/api/v1/vendors/${vendorId}`);
  return response.data;
};

export const resolveVendorWebsocket = async (vendorId, params = {}) => {
  const response = await api.get(`/api/v1/vendors/${vendorId}/resolve-websocket`, { params });
  return response.data;
};

/** Create a browser↔vendor bot talk session (no phone call / LiveKit). */
export const createVendorWsTalkSession = async (vendorId, payload = {}) => {
  const response = await api.post(`/api/v1/vendors/${vendorId}/ws-talk/session`, payload);
  return response.data;
};

/** Create talk session from a pasted WebsocketUrl. */
export const createRawWsTalkSession = async (payload = {}) => {
  const response = await api.post('/api/v1/ws-talk/session', payload);
  return response.data;
};
