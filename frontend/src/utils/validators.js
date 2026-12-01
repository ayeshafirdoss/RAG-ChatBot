/**
 * Validate phone number format
 */
export const validatePhoneNumber = (phone) => {
  if (!phone) return false;
  // Remove all non-digit characters
  const cleaned = phone.replace(/\D/g, '');
  // Check if it's a valid length (10-15 digits for international)
  return cleaned.length >= 10 && cleaned.length <= 15;
};

/**
 * Validate URL format
 */
export const validateURL = (url) => {
  if (!url) return false;
  try {
    new URL(url);
    return true;
  } catch {
    return false;
  }
};

/**
 * Validate WebSocket URL
 */
export const validateWebSocketURL = (url) => {
  if (!url) return false;
  try {
    const urlObj = new URL(url);
    return ['ws:', 'wss:', 'http:', 'https:'].includes(urlObj.protocol);
  } catch {
    return false;
  }
};

/**
 * Validate email format
 */
export const validateEmail = (email) => {
  if (!email) return false;
  const emailRegex = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
  return emailRegex.test(email);
};

/**
 * Validate required field
 */
export const validateRequired = (value) => {
  if (typeof value === 'string') {
    return value.trim().length > 0;
  }
  return value !== null && value !== undefined;
};
