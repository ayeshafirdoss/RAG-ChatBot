/**
 * Knowledge-base chatbot feature — text + voice input, text + voice responses.
 *
 * Integration (add to App.jsx without touching other modules):
 *   import { KnowledgeChatbotPage, ChatbotFloatingWidget } from './features/chatbot';
 *   <Route path="/knowledge-chatbot" element={<KnowledgeChatbotPage />} />
 *   {isAuthenticated && <ChatbotFloatingWidget />}
 */
export { default as ChatbotWidget } from './ChatbotWidget';
export { default as ChatbotFloatingWidget } from './ChatbotFloatingWidget';
export { default as KnowledgeChatbotPage } from './KnowledgeChatbotPage';
export {
  sendChatbotMessage,
  sendChatbotVoice,
  transcribeChatbotAudio,
} from './chatbotService';
