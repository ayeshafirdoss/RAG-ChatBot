import api from './api';

/**
 * Upload mobile numbers file
 */
export const uploadMobileNumbers = async (formData) => {
  const response = await api.post('/api/v1/mobile-numbers/upload', formData, {
    headers: {
      'Content-Type': 'multipart/form-data',
    },
  });
  return response.data;
};

/**
 * Get job status
 */
export const getJobStatus = async (jobId) => {
  const response = await api.get(`/api/v1/mobile-numbers/job/${jobId}`);
  return response.data;
};

/**
 * Get mobile lists with progress
 */
export const getMobileListProgress = async () => {
  const response = await api.get('/api/v1/mobile-lists/progress');
  return response.data;
};

/**
 * Get mobile lists (details only)
 */
export const getMobileLists = async () => {
  const response = await api.get('/api/v1/mobile-lists');
  return response.data;
};

/**
 * Download latest uploaded file for list
 */
export const downloadMobileListFile = async (listId) => {
  const response = await api.get(`/api/v1/mobile-lists/${listId}/download`, {
    responseType: 'blob',
  });
  return response;
};

/**
 * Get jobs for list
 */
export const getMobileListJobs = async (listId) => {
  const response = await api.get(`/api/v1/mobile-lists/${listId}/jobs`);
  return response.data;
};

/**
 * Download job file
 */
export const downloadMobileJobFile = async (jobId) => {
  const response = await api.get(`/api/v1/mobile-numbers/job/${jobId}/download`, {
    responseType: 'blob',
  });
  return response;
};

/**
 * Delete job and its mobile numbers
 */
export const deleteMobileJob = async (jobId, listId) => {
  const response = await api.delete(`/api/v1/mobile-numbers/job/${jobId}`, {
    params: { list_id: listId },
  });
  return response.data;
};

/**
 * Update job status
 */
export const updateMobileJob = async (jobId, payload) => {
  const response = await api.put(`/api/v1/mobile-numbers/job/${jobId}`, payload);
  return response.data;
};

/**
 * Reset list (delete all mobile numbers for list)
 */
export const resetMobileList = async (listId) => {
  const response = await api.post(`/api/v1/mobile-lists/${listId}/reset`);
  return response.data;
};

/**
 * Reset mobile numbers by job IDs
 */
export const resetMobileNumbersByJobs = async (jobIds) => {
  const response = await api.post('/api/v1/mobile-numbers/jobs/reset', jobIds);
  return response.data;
};

/**
 * Update list details
 */
export const updateMobileList = async (listId, payload) => {
  const response = await api.put(`/api/v1/mobile-lists/${listId}`, payload);
  return response.data;
};

/**
 * Delete list and related data
 */
export const deleteMobileList = async (listId) => {
  const response = await api.delete(`/api/v1/mobile-lists/${listId}`);
  return response.data;
};

/**
 * Upload file to existing list
 */
export const uploadMobileNumbersToList = async (listId, formData) => {
  const response = await api.post(`/api/v1/mobile-lists/${listId}/upload`, formData, {
    headers: {
      'Content-Type': 'multipart/form-data',
    },
  });
  return response.data;
};

/**
 * Upload file for preview
 */
export const uploadMobileNumbersPreview = async (listId, formData) => {
  const response = await api.post(`/api/v1/mobile-lists/${listId}/upload/preview`, formData, {
    headers: {
      'Content-Type': 'multipart/form-data',
    },
  });
  return response.data;
};

/**
 * Commit upload after mapping
 */
export const commitMobileNumbersUpload = async (listId, formData) => {
  const response = await api.post(`/api/v1/mobile-lists/${listId}/upload/commit`, formData, {
    headers: {
      'Content-Type': 'multipart/form-data',
    },
  });
  return response.data;
};
