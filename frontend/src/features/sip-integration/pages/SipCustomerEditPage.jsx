import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import toast from 'react-hot-toast';
import LoadingSpinner from '../../../components/common/LoadingSpinner';
import SipProvisioningForm from '../components/SipProvisioningForm';
import {
  DEFAULT_CONTEXT,
  DEFAULT_DIALPLAN,
  normalizeStatus,
  statusToApi,
} from '../utils/sipProvisioningUtils';
import {
  getSipCustomer,
  recordSipOperation,
  updateSipCustomer,
} from '../sipIntegrationService';

export default function SipCustomerEditPage({ customerId }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const [customerName, setCustomerName] = useState('');
  const [server, setServer] = useState('Mediant');
  const [serverIp, setServerIp] = useState('');
  const [status, setStatus] = useState('Active');
  const [context, setContext] = useState(DEFAULT_CONTEXT);
  const [dialplan, setDialplan] = useState(DEFAULT_DIALPLAN);

  const { data, isLoading, isError } = useQuery({
    queryKey: ['sipCustomer', customerId],
    queryFn: () => getSipCustomer(customerId),
    enabled: Boolean(customerId),
  });

  const customer = data?.customer;

  useEffect(() => {
    if (!customer) return;
    setCustomerName(customer.name || '');
    setServer(customer.serverType || 'Mediant');
    setServerIp(customer.serverIp || '');
    setStatus(normalizeStatus(customer.status));
    setContext({ ...DEFAULT_CONTEXT, ...(customer.context || {}) });
    setDialplan({ ...DEFAULT_DIALPLAN, ...(customer.dialplan || {}) });
  }, [customer]);

  const saveMutation = useMutation({
    mutationFn: () =>
      updateSipCustomer(customerId, {
        customer_name: customerName.trim(),
        server_type: server,
        server_ip: serverIp,
        status: statusToApi(status),
        context,
        dialplan,
      }),
    onSuccess: () => {
      toast.success('Customer provisioning updated');
      queryClient.invalidateQueries({ queryKey: ['sipCustomer', customerId] });
      queryClient.invalidateQueries({ queryKey: ['sipCustomers'] });
      navigate(`/sip/customers/${customerId}`);
    },
    onError: (error) =>
      toast.error(error?.response?.data?.detail || error.message || 'Failed to update customer'),
  });

  const operationMutation = useMutation({
    mutationFn: (operation) =>
      recordSipOperation({
        operation,
        customer_name: customerName.trim(),
        payload: { server_type: server, server_ip: serverIp },
      }),
    onSuccess: (_, operation) => toast.success(`${operation.replace(/_/g, ' ')} queued`),
    onError: (error) =>
      toast.error(error?.response?.data?.detail || error.message || 'Failed to queue operation'),
  });

  if (isLoading) {
    return (
      <div className="flex justify-center py-16">
        <LoadingSpinner size="lg" />
      </div>
    );
  }

  if (isError || !customer) {
    return (
      <div className="rounded-xl border border-gray-200 bg-white p-8 text-center text-sm text-gray-500">
        Customer not found.
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-gray-900">Edit {customer.name}</h1>
        <p className="mt-1 text-sm text-gray-500">Modify SIP context and dialplan configuration.</p>
      </div>

      <SipProvisioningForm
        mode="edit"
        customerName={customerName}
        onCustomerNameChange={setCustomerName}
        customerNameReadOnly
        server={server}
        onServerChange={setServer}
        serverIp={serverIp}
        onServerIpChange={setServerIp}
        status={status}
        onStatusChange={setStatus}
        context={context}
        onContextChange={setContext}
        dialplan={dialplan}
        onDialplanChange={setDialplan}
        savingAll={saveMutation.isPending}
        onSaveAll={() => saveMutation.mutate()}
        onOperation={(operation) => operationMutation.mutate(operation)}
      />
    </div>
  );
}
