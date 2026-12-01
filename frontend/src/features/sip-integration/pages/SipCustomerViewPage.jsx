import { useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import LoadingSpinner from '../../../components/common/LoadingSpinner';
import SipProvisioningForm from '../components/SipProvisioningForm';
import {
  DEFAULT_CONTEXT,
  DEFAULT_DIALPLAN,
  normalizeStatus,
} from '../utils/sipProvisioningUtils';
import { getSipCustomer } from '../sipIntegrationService';

export default function SipCustomerViewPage({ customerId }) {
  const navigate = useNavigate();

  const { data, isLoading, isError } = useQuery({
    queryKey: ['sipCustomer', customerId],
    queryFn: () => getSipCustomer(customerId),
    enabled: Boolean(customerId),
  });

  const customer = data?.customer;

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
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-gray-900">{customer.name}</h1>
          <p className="mt-1 text-sm text-gray-500">View SIP context and dialplan configuration.</p>
        </div>
        <button
          type="button"
          onClick={() => navigate(`/sip/customers/${customerId}/edit`)}
          className="rounded-md bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-700"
        >
          Edit
        </button>
      </div>

      {!customer.dialplan ? (
        <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800">
          No dialplan configured yet for this customer.
        </div>
      ) : null}

      <SipProvisioningForm
        mode="view"
        customerName={customer.name}
        server={customer.serverType || 'Mediant'}
        serverIp={customer.serverIp || ''}
        status={normalizeStatus(customer.status)}
        context={{ ...DEFAULT_CONTEXT, ...(customer.context || {}) }}
        onContextChange={() => {}}
        dialplan={
          customer.dialplan
            ? { ...DEFAULT_DIALPLAN, ...customer.dialplan }
            : { ...DEFAULT_DIALPLAN, inboundDid: '', outboundCallerIdNumber: '' }
        }
        onDialplanChange={() => {}}
      />
    </div>
  );
}
