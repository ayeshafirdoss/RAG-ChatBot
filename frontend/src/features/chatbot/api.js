/**
 * Chatbot feature API client — re-uses the shared axios instance
 * so auth headers and token refresh behave like the rest of the app.
 */
import api from '../../services/api';

export default api;
