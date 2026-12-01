import api from './api';

export const listTrunks = async (params = {}) => {
  const response = await api.get('/api/v1/trunks', { params });
  return response.data;
};

export const createTrunk = async (payload) => {
  const response = await api.post('/api/v1/trunks', null, { params: payload });
  return response.data;
};

export const updateTrunk = async (trunkId, payload) => {
  const response = await api.put(`/api/v1/trunks/${trunkId}`, null, { params: payload });
  return response.data;
};

export const getTrunk = async (trunkId) => {
  const response = await api.get(`/api/v1/trunks/${trunkId}`);
  return response.data;
};

export const deleteTrunk = async (trunkId) => {
  const response = await api.delete(`/api/v1/trunks/${trunkId}`);
  return response.data;
};

export const uploadWaitingIvr = async (trunkId, file) => {
  const formData = new FormData();
  formData.append('file', file);
  const response = await api.post(`/api/v1/trunks/${trunkId}/ivr/waiting`, formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
  return response.data;
};

export const uploadTimeoutIvr = async (trunkId, file) => {
  const formData = new FormData();
  formData.append('file', file);
  const response = await api.post(`/api/v1/trunks/${trunkId}/ivr/timeout`, formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
  return response.data;
};