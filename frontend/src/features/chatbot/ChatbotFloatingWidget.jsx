import { useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import { getBots } from '../../services/botService';
import ChatbotWidget from './ChatbotWidget';

/**
 * Floating chatbot bubble shown on every authenticated page.
 * Always renders the icon; active bots are filtered on the client
 * because /api/bots ignores the status query param.
 */
export default function ChatbotFloatingWidget() {
  const { data: bots = [] } = useQuery({
    queryKey: ['bots', 'chatbot-widget'],
    queryFn: () => getBots(),
    staleTime: 120000,
    retry: 2,
  });

  const activeBots = useMemo(
    () => (bots || []).filter((bot) => String(bot?.status || '').toLowerCase() === 'active'),
    [bots],
  );

  return <ChatbotWidget bots={activeBots} />;
}
