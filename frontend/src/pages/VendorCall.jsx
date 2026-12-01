import { useEffect, useRef, useState } from 'react';
import { useAuth } from '../context/AuthContext';
import { getSipLogByCallSid, initiateVendorCall } from '../services/callService';
import { useMutation, useQuery } from '@tanstack/react-query';
import toast from 'react-hot-toast';
import VendorCallForm from '../components/calls/VendorCallForm';
import { listVendors } from '../services/vendorService';
import usePermissions from '../hooks/usePermissions';

const TERMINAL_HANGUP_CAUSES = new Set([
  'NO_USER_RESPONSE',
  'USER_BUSY',
  'CALL_REJECTED',
  'NORMAL_CLEARING',
  'SERVICE_UNAVAILABLE',
  'SERVER_ERROR',
]);

const VendorCall = () => {
  const { accountId } = useAuth();
  const [callResult, setCallResult] = useState(null);
  const [callStatus, setCallStatus] = useState(null);
  const [trackingCall, setTrackingCall] = useState(false);
  const pollTimerRef = useRef(null);
  const { canView, loading: permissionsLoading } = usePermissions({
    featureName: 'Vendor Call',
    allowIfUnregistered: true,
  });

  const mutation = useMutation({
    mutationFn: (callData) => initiateVendorCall(accountId, callData),
    onSuccess: (data) => {
      const callSid = data?.Calls?.Sid;
      setCallResult(data);
      setCallStatus({
        callSid,
        status: data?.Calls?.Status || 'initiated',
        hangupCause: null,
        sipEvents: [],
      });
      setTrackingCall(Boolean(callSid));
      toast.success('Call request accepted — connecting phone line...');
    },
    onError: (error) => {
      toast.error(error.message || 'Failed to initiate call');
    },
  });

  const { data: vendorsData, isLoading: vendorsLoading } = useQuery({
    queryKey: ['vendors', 'active'],
    queryFn: () => listVendors({ limit: 100, status: 'active' }),
  });

  const vendors = vendorsData?.vendors || [];

  useEffect(() => {
    if (!trackingCall || !callStatus?.callSid) {
      return undefined;
    }

    let attempts = 0;
    const maxAttempts = 45;

    const poll = async () => {
      attempts += 1;
      try {
        const sipLog = await getSipLogByCallSid(callStatus.callSid, 50);
        const records = sipLog?.records || [];
        const latest = records[records.length - 1];
        const hangupDisposition = latest?.hangup_disposition || {};
        const hangupCause = hangupDisposition.hangup_cause || null;
        const sipStatus = latest?.sip_status || null;

        setCallStatus((prev) => ({
          ...prev,
          sipEvents: records,
          hangupCause,
          status: sipStatus || prev?.status,
        }));

        if (sipStatus === 'active') {
          setTrackingCall(false);
          toast.success('Call answered');
          return;
        }

        if (hangupCause && TERMINAL_HANGUP_CAUSES.has(hangupCause)) {
          setTrackingCall(false);
          if (hangupCause === 'NORMAL_CLEARING') {
            toast.success('Call completed');
          } else {
            toast.error(`Call failed: ${hangupCause.replace(/_/g, ' ').toLowerCase()}`);
          }
          return;
        }

        if (latest?.reason === 'sip_guard_timeout' || latest?.sip_status === 'no-answer') {
          setTrackingCall(false);
          toast.error('Call failed: no answer from phone network');
          return;
        }
      } catch {
        // Keep polling while the call is still being set up.
      }

      if (attempts >= maxAttempts) {
        setTrackingCall(false);
      }
    };

    poll();
    pollTimerRef.current = window.setInterval(poll, 2000);

    return () => {
      if (pollTimerRef.current) {
        window.clearInterval(pollTimerRef.current);
        pollTimerRef.current = null;
      }
    };
  }, [trackingCall, callStatus?.callSid]);

  const handleSubmit = (formData) => {
    setCallResult(null);
    setCallStatus(null);
    setTrackingCall(false);
    mutation.mutate(formData);
  };

  if (permissionsLoading) {
    return null;
  }

  if (!canView) {
    return <div>Access Denied</div>;
  }

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-xl font-bold text-gray-900">Vendor Call</h2>
        <p className="mt-1 text-xs text-gray-500">
          Initiate an outbound call using a vendor&apos;s configured WebSocket URL
        </p>
      </div>

      <VendorCallForm
        onSubmit={handleSubmit}
        loading={mutation.isPending}
        vendors={vendors}
        vendorsLoading={vendorsLoading}
      />

      {callResult && (
        <div className="bg-white shadow rounded-lg p-6 space-y-4">
          <h3 className="text-lg font-medium text-gray-900">Call Result</h3>

          {callStatus && (
            <div className="rounded-lg border border-gray-200 bg-gray-50 px-4 py-3 text-sm text-gray-700">
              <p>
                <span className="font-medium">Call SID:</span> {callStatus.callSid || '-'}
              </p>
              <p className="mt-1">
                <span className="font-medium">Latest SIP status:</span>{' '}
                {callStatus.status || callResult?.Calls?.Status || 'initiated'}
              </p>
              {callStatus.hangupCause && (
                <p className="mt-1 text-red-600">
                  <span className="font-medium">Hangup cause:</span> {callStatus.hangupCause}
                </p>
              )}
              {trackingCall && (
                <p className="mt-1 text-blue-600">Waiting for phone network response...</p>
              )}
            </div>
          )}

          <pre className="bg-gray-50 p-4 rounded-md overflow-auto text-xs">
            {JSON.stringify(callResult, null, 2)}
          </pre>
        </div>
      )}
    </div>
  );
};

export default VendorCall;
