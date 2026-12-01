import api from './api';

/**
 * Fetch SMS / OTP notification attempt logs.
 * @param {Record<string, string|number|boolean|undefined|null>} params
 */
export const getSmsReports = async (params = {}) => {
  const response = await api.get('/api/v1/sms-reports', { params });
  return response.data;
};

/**
 * Fetch a single SMS report by id (full detail including provider body).
 * @param {number|string} logId
 */
export const getSmsReportDetail = async (logId) => {
  const response = await api.get(`/api/v1/sms-reports/${logId}`);
  return response.data;
};
