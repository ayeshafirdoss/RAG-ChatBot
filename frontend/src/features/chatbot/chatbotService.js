import api from './api';

export const sendChatbotMessage = async (botId, payload) => {
  const response = await api.post(`/api/chatbot/${botId}/chat`, payload);
  return response.data?.result;
};

export const sendChatbotVoice = async (
  botId,
  audioBlob,
  { sessionId, includeAudio = true, interactionMode = null } = {},
) => {
  const formData = new FormData();
  formData.append('audio', audioBlob, 'recording.webm');
  if (sessionId) formData.append('session_id', sessionId);
  formData.append('include_audio', String(includeAudio));
  if (interactionMode) formData.append('interaction_mode', interactionMode);

  const response = await api.post(`/api/chatbot/${botId}/voice`, formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
  return response.data?.result;
};

export const closeChatbotSession = async (botId, { sessionId, interactionMode = null } = {}) => {
  if (!sessionId) return null;
  const response = await api.post(`/api/chatbot/${botId}/session/close`, {
    session_id: sessionId,
    interaction_mode: interactionMode,
  });
  return response.data;
};

export const synthesizeChatbotSpeech = async (botId, text) => {
  const response = await api.post(`/api/chatbot/${botId}/synthesize`, { text });
  return response.data?.result;
};

export const transcribeChatbotAudio = async (botId, audioBlob) => {
  const formData = new FormData();
  formData.append('audio', audioBlob, 'recording.webm');

  const response = await api.post(`/api/chatbot/${botId}/transcribe`, formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
  return response.data?.transcript;
};
