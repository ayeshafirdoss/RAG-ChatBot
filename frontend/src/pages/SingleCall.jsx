import { useState } from 'react';
import { useAuth } from '../context/AuthContext';
import { initiateCall } from '../services/callService';
import { useMutation, useQuery } from '@tanstack/react-query';
import toast from 'react-hot-toast';
import SingleCallForm from '../components/calls/SingleCallForm';
import { getBots } from '../services/botService';

const SingleCall = ({ headerActions = null }) => {
  const { accountId } = useAuth();
  const [callResult, setCallResult] = useState(null);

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

  const { data: bots = [], isLoading: botsLoading } = useQuery({
    queryKey: ['bots', 'active'],
    queryFn: () => getBots({ status: 'active' }),
  });

  const handleSubmit = (formData) => {
    mutation.mutate(formData);
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 className="app-page-title">Initiate Single Call</h2>
          <p className="app-page-subtitle">
            Make an outbound call to a single phone number
          </p>
        </div>
        {headerActions}
      </div>

      <SingleCallForm
        onSubmit={handleSubmit}
        loading={mutation.isPending}
        bots={bots}
        botsLoading={botsLoading}
      />

      {callResult && (
        <div className="bg-white shadow rounded-lg p-6">
          <h3 className="text-lg font-medium text-gray-900 mb-4">Call Result</h3>
          <pre className="bg-gray-50 p-4 rounded-md overflow-auto">
            {JSON.stringify(callResult, null, 2)}
          </pre>
        </div>
      )}
    </div>
  );
};

export default SingleCall;
