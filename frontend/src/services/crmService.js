import api from './api';

export const getCRMDetails = async () => {
  const response = await api.get('/api/v1/crm-details');
  return response.data;
};

export const createCRMDetail = async (payload) => {
  const response = await api.post('/api/v1/crm-details', payload);
  return response.data;
};

export const updateCRMDetail = async (crmId, payload) => {
  const response = await api.put(`/api/v1/crm-details/${crmId}`, payload);
  return response.data;
};

export const deleteCRMDetail = async (crmId) => {
  const response = await api.delete(`/api/v1/crm-details/${crmId}`);
  return response.data;
};
