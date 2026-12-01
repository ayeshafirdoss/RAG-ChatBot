import { useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useMutation, useQuery } from '@tanstack/react-query';
import { ArrowLeftIcon } from '@heroicons/react/24/outline';
import toast from 'react-hot-toast';
import { useAuth } from '../context/AuthContext';
import { initiateCall } from '../services/callService';
import { getBot, getBots } from '../services/botService';
import SingleCallForm from '../components/calls/SingleCallForm';
import LoadingSpinner from '../components/common/LoadingSpinner';

const AgentTestCall = () => {
  const { botId } = useParams();
  const navigate = useNavigate();
  const { accountId } = useAuth();
  const [callResult, setCallResult] = useState(null);

  const { data: bot, isLoading: botLoading, isError: botError } = useQuery({
    queryKey: ['bot', botId],
    queryFn: () => getBot(botId),
    enabled: Boolean(botId),
  });

  const { data: bots = [], isLoading: botsLoading } = useQuery({
    queryKey: ['bots', 'active'],
    queryFn: () => getBots({ status: 'active' }),
  });

  const mutation = useMutation({
    mutationFn: (callData) => initiateCall(accountId, callData),
    onSuccess: (data) => {
      toast.success('Call initiated successfully');
      setCallResult(data);
    },
    onError: (error) => {
      toast.error(error.message || 'Failed to initiate call');
    },
  });

  const resolvedBot =
    bot || bots.find((item) => String(item.bot_id) === String(botId));

  if (botLoading || botsLoading) {
    return (
      <div className="flex justify-center py-16">
        <LoadingSpinner size="lg" />
      </div>
    );
  }

  if (!botId || (botError && !resolvedBot)) {
    return (
      <div className="rounded-2xl border border-gray-200 bg-white p-8 text-center shadow-sm">
        <p className="text-gray-700 font-medium">Agent not found</p>
        <Link
          to="/agent-panel"
          className="mt-4 inline-flex items-center gap-2 text-sm font-semibold text-blue-700 hover:text-blue-800"
        >
          <ArrowLeftIcon className="h-4 w-4" />
          Back to Agent Panel
        </Link>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <button
            type="button"
            onClick={() => navigate('/agent-panel')}
            className="mb-2 inline-flex items-center gap-1.5 text-sm font-medium text-blue-700 hover:text-blue-800"
          >
            <ArrowLeftIcon className="h-4 w-4" />
            Back to Agent Panel
          </button>
          <h2 className="text-2xl font-bold text-gray-900">
            Test Call — {resolvedBot?.bot_name || `Agent ${botId}`}
          </h2>
          <p className="mt-1 text-sm text-gray-500">
            Place an outgoing call using this agent. WebSocket connects with bot_id appended.
          </p>
        </div>
      </div>

      <SingleCallForm
        onSubmit={(formData) => mutation.mutate(formData)}
        loading={mutation.isPending}
        bots={resolvedBot ? [resolvedBot, ...bots.filter((b) => b.bot_id !== resolvedBot.bot_id)] : bots}
        botsLoading={false}
        initialBotId={botId}
        lockBotSelection
      />

      {callResult && (
        <div className="rounded-2xl border border-gray-200 bg-white p-6 shadow-sm">
          <h3 className="text-lg font-medium text-gray-900 mb-4">Call Result</h3>
          <pre className="overflow-auto rounded-xl bg-gray-50 p-4 text-sm">
            {JSON.stringify(callResult, null, 2)}
          </pre>
        </div>
      )}
    </div>
  );
};

export default AgentTestCall;
