import api from './api';

export const listAIProviders = async (providerType) => {
  const response = await api.get('/api/v1/ai-providers', {
    params: providerType ? { provider_type: providerType } : {},
  });
  return response.data?.providers || [];
};

export const getTenantProviderConfig = async () => {
  const response = await api.get('/api/v1/tenant/provider-config');
  return response.data?.config || {};
};

export const saveTenantProviderConfig = async (payload) => {
  const response = await api.put('/api/v1/tenant/provider-config', payload);
  return response.data?.config;
};
