import api from './api';

const messageFrom = (error) => {
  const detail = error?.message ?? error?.data?.detail;
  if (Array.isArray(detail)) {
    return detail.map((item) => item?.msg || String(item)).join(', ');
  }
  if (detail && typeof detail === 'object') {
    return detail.message || detail.detail || 'Request failed';
  }
  return detail || 'Request failed';
};

export const listChatbotEmbedKeys = async (botId) => {
  const response = await api.get('/api/chatbot-embed/keys', { params: { bot_id: botId } });
  return response.data?.result || [];
};

export const createChatbotEmbedKey = async (payload) => {
  const response = await api.post('/api/chatbot-embed/keys', payload);
  return response.data;
};

export const updateChatbotEmbedKey = async (keyId, payload) => {
  const response = await api.patch(`/api/chatbot-embed/keys/${keyId}`, payload);
  return response.data?.result;
};

export const deleteChatbotEmbedKey = async (keyId) => {
  const response = await api.delete(`/api/chatbot-embed/keys/${keyId}`);
  return response.data;
};

export { messageFrom as chatbotEmbedErrorMessage };
