import api from './api';

export const login = async (clientId, password) => {
  const response = await api.post('/api/v1/auth/login', {
    client_id: clientId,
    password,
  });
  return response.data;
};

export const logout = async () => {
  const response = await api.post('/api/v1/auth/logout');
  return response.data;
};
