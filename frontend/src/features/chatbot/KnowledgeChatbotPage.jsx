import { useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import { getBots } from '../../services/botService';
import LoadingSpinner from '../../components/common/LoadingSpinner';
import ChatbotWidget from './ChatbotWidget';

/**
 * Full-page knowledge-base chatbot view.
 * Uses the same widget component as the floating panel, embedded mode.
 */
export default function KnowledgeChatbotPage() {
  const { data: bots = [], isLoading } = useQuery({
    queryKey: ['bots', 'chatbot'],
    queryFn: () => getBots(),
  });

  const activeBots = useMemo(
    () => (bots || []).filter((bot) => String(bot?.status || '').toLowerCase() === 'active'),
    [bots],
  );

  if (isLoading) {
    return (
      <div className="flex justify-center py-16">
        <LoadingSpinner size="lg" />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-xl font-bold text-gray-900">Knowledge Chatbot</h2>
        <p className="mt-1 text-xs text-gray-500">
          Chat with your agents using their knowledge base. Send text or voice — responses include
          text and spoken audio.
        </p>
      </div>

      {activeBots.length === 0 ? (
        <div className="rounded-2xl border border-amber-200 bg-amber-50 px-6 py-8 text-center text-sm text-amber-800">
          No active agents found. Create an agent in Bot Management and upload knowledge-base
          documents first.
        </div>
      ) : (
        <ChatbotWidget bots={activeBots} embedded />
      )}
    </div>
  );
}
