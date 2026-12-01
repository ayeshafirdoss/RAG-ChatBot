// import api from './api';

// export const getProviderModels = async (providerName) => {
//   const response = await api.get(`/api/providers/${providerName}/models`);
//   return response.data?.models;
// };

// export const createBot = async (payload) => {
//   const response = await api.post('/api/bots', payload);
//   return response.data;
// };

// export const deleteBot = async (botId) => {
//   const response = await api.delete(`/api/bots/${botId}`);
//   return response.data;
// };

// export const getBots = async (params = {}) => {
//   const response = await api.get('/api/bots', { params });
//   return response.data?.bots || [];
// };

// export const getBot = async (botId) => {
//   const response = await api.get(`/api/bots/${botId}`);
//   return response.data?.bot;
// };

// export const getBotUsage = async (botId) => {
//   const response = await api.get(`/api/bots/${botId}/usage`);
//   return response.data?.usage;
// };

// export const testBot = async (botId, payload) => {
//   const response = await api.post(`/api/bots/${botId}/test`, payload);
//   return response.data?.result;
// };

// export const createVoiceTestSession = async (botId) => {
//   const response = await api.post(`/api/bots/${botId}/voice-test/session`);
//   return response.data?.session;
// };

// export const updateBot = async (botId, payload) => {
//   const response = await api.put(`/api/bots/${botId}`, payload);
//   return response.data?.bot;
// };

// export const uploadDocuments = async (botId, files) => {
//   const formData = new FormData();
//   files.forEach((file) => formData.append('files', file));
//   const response = await api.post(`/api/bots/${botId}/documents`, formData, {
//     headers: { 'Content-Type': 'multipart/form-data' },
//   });
//   return response.data?.bot;
// };

// export const removeDocuments = async (botId, documents) => {
//   const response = await api.post(`/api/bots/${botId}/documents/remove`, { documents });
//   return response.data?.bot;
// };

import api from './api';

export const getProviderModels = async (providerName) => {
  const response = await api.get(`/api/providers/${providerName}/models`);
  return response.data?.models;
};

export const createBot = async (payload) => {
  const response = await api.post('/api/bots', payload);
  return response.data;
};

export const deleteBot = async (botId) => {
  const response = await api.delete(`/api/bots/${botId}`);
  return response.data;
};

export const getBots = async (params = {}) => {
  const response = await api.get('/api/bots', { params });
  return response.data?.bots || [];
};

export const getBot = async (botId) => {
  const response = await api.get(`/api/bots/${botId}`);
  return response.data?.bot;
};

export const getBotUsage = async (botId) => {
  const response = await api.get(`/api/bots/${botId}/usage`);
  return response.data?.usage;
};

export const testBot = async (botId, payload) => {
  const response = await api.post(`/api/bots/${botId}/test`, payload);
  return response.data?.result;
};

export const createVoiceTestSession = async (botId) => {
  const response = await api.post(`/api/bots/${botId}/voice-test/session`);
  return response.data?.session;
};

export const updateBot = async (botId, payload) => {
  const response = await api.put(`/api/bots/${botId}`, payload);
  return response.data?.bot;
};

export const uploadDocuments = async (botId, files) => {
  const formData = new FormData();
  files.forEach((file) => formData.append('files', file));
  const response = await api.post(`/api/bots/${botId}/documents`, formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
  return response.data?.bot;
};

export const removeDocuments = async (botId, documents) => {
  const response = await api.post(`/api/bots/${botId}/documents/remove`, { documents });
  return response.data?.bot;
};

export const addBotWebsite = async (botId, payload) => {
  const response = await api.post(`/api/bots/${botId}/websites`, payload);
  return response.data?.bot;
};

export const updateBotWebsite = async (botId, sourceId, payload) => {
  const response = await api.put(`/api/bots/${botId}/websites/${sourceId}`, payload);
  return response.data?.bot;
};

export const syncBotWebsite = async (botId, sourceId) => {
  const response = await api.post(`/api/bots/${botId}/websites/${sourceId}/sync`);
  return response.data?.bot;
};

export const removeBotWebsite = async (botId, sourceId) => {
  const response = await api.delete(`/api/bots/${botId}/websites/${sourceId}`);
  return response.data?.bot;
};

export const getToolCatalog = async () => {
  const response = await api.get('/api/tool-catalog');
  return {
    tools: response.data?.tools || [],
    validationPresets: response.data?.validation_presets || [],
  };
};

export const getVoiceCatalog = async () => {
  const response = await api.get('/api/voice-catalog');
  return {
    stt: response.data?.stt || null,
    voices: response.data?.voices || [],
  };
};

export const getPromptTemplates = async (channel = 'voice') => {
  const response = await api.get('/api/prompt-templates', { params: { channel } });
  return response.data?.templates || [];
};
