import api from './api';

export const getChatbotReport = async (params) => {
  const response = await api.get('/api/chatbot/history', { params });
  return response.data;
};

export const getChatbotSession = async (sessionId) => {
  const response = await api.get(`/api/chatbot/history/${sessionId}`);
  return response.data?.result;
};
