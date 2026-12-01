import api from './api';

export const getSystemLoad = async () => {
  try {
    const response = await api.get('/api/v1/system-load');
    return response.data;
  } catch (err) {
    if (err?.response?.status === 503) {
      return null;
    }
    throw err;
  }
};
