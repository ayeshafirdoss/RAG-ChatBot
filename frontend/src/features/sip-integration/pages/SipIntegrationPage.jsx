import { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import toast from 'react-hot-toast';
import SipProvisioningForm from '../components/SipProvisioningForm';
import {
  DEFAULT_CONTEXT,
  DEFAULT_DIALPLAN,
  statusToApi,
} from '../utils/sipProvisioningUtils';
import { recordSipOperation, saveSipContext, saveSipDialplan } from '../sipIntegrationService';

export default function SipIntegrationPage() {
  const [customerName, setCustomerName] = useState('');
  const [server, setServer] = useState('Mediant');
  const [serverIp, setServerIp] = useState('192.168.0.252');
  const [status, setStatus] = useState('Active');
  const [context, setContext] = useState(DEFAULT_CONTEXT);
  const [dialplan, setDialplan] = useState(DEFAULT_DIALPLAN);

  const buildMeta = () => ({
    customer_name: customerName.trim(),
    server_type: server,
    server_ip: serverIp,
    status: statusToApi(status),
  });

  const validateCustomer = () => {
    if (!customerName.trim()) {
      toast.error('Customer name is required.');
      return false;
    }
    return true;
  };

  const contextMutation = useMutation({
    mutationFn: () =>
      saveSipContext({
        ...buildMeta(),
        context,
      }),
    onSuccess: () => toast.success('Context saved successfully'),
    onError: (error) =>
      toast.error(error?.response?.data?.detail || error.message || 'Failed to save context'),
  });

  const dialplanMutation = useMutation({
    mutationFn: () =>
      saveSipDialplan({
        ...buildMeta(),
        dialplan,
      }),
    onSuccess: () => toast.success('Dialplan saved successfully'),
    onError: (error) =>
      toast.error(error?.response?.data?.detail || error.message || 'Failed to save dialplan'),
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

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-gray-900">SIP Integration</h1>
        <p className="mt-1 text-sm text-gray-500">
          Create SIP peer context and dialplan configuration for a customer.
        </p>
      </div>

      <SipProvisioningForm
        mode="create"
        customerName={customerName}
        onCustomerNameChange={setCustomerName}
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
        savingContext={contextMutation.isPending}
        savingDialplan={dialplanMutation.isPending}
        onSaveContext={() => {
          if (!validateCustomer()) return;
          contextMutation.mutate();
        }}
        onSaveDialplan={() => {
          if (!validateCustomer()) return;
          dialplanMutation.mutate();
        }}
        onOperation={(operation) => {
          if (!validateCustomer()) return;
          operationMutation.mutate(operation);
        }}
      />
    </div>
  );
}
