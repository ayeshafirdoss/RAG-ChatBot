import api from './api';

/**
 * Start a campaign
 */
export const startCampaign = async (campaignId) => {
  const response = await api.post(`/api/v1/campaigns/${campaignId}/start`);
  return response.data;
};

/**
 * Stop a campaign
 */
export const stopCampaign = async (campaignId) => {
  const response = await api.post(`/api/v1/campaigns/${campaignId}/stop`);
  return response.data;
};

/**
 * Get queue status for a campaign
 */
export const getCampaignQueueStatus = async (campaignId) => {
  const response = await api.get(`/api/v1/campaigns/${campaignId}/queue/status`);
  return response.data;
};

/**
 * Get active campaigns
 */
export const getActiveCampaigns = async () => {
  const response = await api.get('/api/v1/campaigns/active');
  return response.data;
};

/**
 * Get all campaigns
 */
export const getAllCampaigns = async () => {
  const response = await api.get('/api/v1/getcampaigns');
  return response.data;
};

/**
 * Get DIDs available for the tenant to assign to campaigns
 */
export const getAvailableDids = async (vendorId) => {
  const params = vendorId != null ? { vendor_id: vendorId } : {};
  const response = await api.get('/api/v1/campaigns/available-dids', { params });
  return response.data;
};

/**
 * Create a campaign
 */
export const createCampaign = async (payload) => {
  const response = await api.post('/api/v1/campaigns', payload);
  return response.data;
};

/**
 * Update a campaign
 */
export const updateCampaign = async (campaignId, payload) => {
  const response = await api.put(`/api/v1/campaigns/${campaignId}`, payload);
  return response.data;
};

/**
 * Delete a campaign
 */
export const deleteCampaign = async (campaignId) => {
  const response = await api.delete(`/api/v1/campaigns/${campaignId}`);
  return response.data;
};
