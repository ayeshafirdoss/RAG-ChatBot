import { useState } from 'react';
import { useAuth } from '../context/AuthContext';
import { initiateBulkCalls } from '../services/callService';
import { useMutation, useQuery } from '@tanstack/react-query';
import toast from 'react-hot-toast';
import BulkCallForm from '../components/calls/BulkCallForm';
import { getBots } from '../services/botService';

const BulkCalls = ({ headerActions = null }) => {
  const { accountId } = useAuth();
  const [bulkResult, setBulkResult] = useState(null);

  const mutation = useMutation({
    mutationFn: (bulkCallData) => initiateBulkCalls(accountId, bulkCallData),
    onSuccess: (data) => {
      toast.success(`Successfully initiated ${data.Calls?.length || 0} calls`);
      setBulkResult(data);
    },
    onError: (error) => {
      if (error?.status === 413) {
        toast.error('Payload too large. For 5 lac leads, use List Upload (Campaign).');
        return;
      }
      toast.error(error.message || 'Failed to initiate bulk calls');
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
          <h2 className="app-page-title">Initiate Multi Calls</h2>
          <p className="app-page-subtitle">
            Initiate multiple calls at once
          </p>
        </div>
        {headerActions}
      </div>

      <BulkCallForm
        onSubmit={handleSubmit}
        loading={mutation.isPending}
        bots={bots}
        botsLoading={botsLoading}
      />

      {bulkResult && (
        <div className="bg-white shadow rounded-lg p-6">
          <h3 className="text-lg font-medium text-gray-900 mb-4">Multi Call Result</h3>
          <div className="text-sm text-gray-600">
            Total calls initiated: {bulkResult.Calls?.length || 0}
          </div>
        </div>
      )}
    </div>
  );
};

export default BulkCalls;
