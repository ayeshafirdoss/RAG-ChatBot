import api from '../../services/api';

export const listSipCustomers = async () => {
  const response = await api.get('/api/v1/sip/customers');
  return response.data;
};

export const getSipCustomer = async (customerId) => {
  const response = await api.get(`/api/v1/sip/customers/${customerId}`);
  return response.data;
};

export const saveSipContext = async (payload) => {
  const response = await api.post('/api/v1/sip/customers/context', payload);
  return response.data;
};

export const saveSipDialplan = async (payload) => {
  const response = await api.post('/api/v1/sip/customers/dialplan', payload);
  return response.data;
};

export const updateSipCustomer = async (customerId, payload) => {
  const response = await api.put(`/api/v1/sip/customers/${customerId}`, payload);
  return response.data;
};

export const recordSipOperation = async (payload) => {
  const response = await api.post('/api/v1/sip/operations', payload);
  return response.data;
};
