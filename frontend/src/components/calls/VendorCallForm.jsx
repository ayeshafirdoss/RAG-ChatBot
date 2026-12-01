import { useEffect, useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { validatePhoneNumber, validateRequired, validateURL } from '../../utils/validators';
import { collectOutboundCallerIds } from '../../utils/outboundCallerIds';
import { listTrunks } from '../../services/trunkService';
import LoadingSpinner from '../common/LoadingSpinner';

const VendorCallForm = ({
  onSubmit,
  loading = false,
  vendors = [],
  vendorsLoading = false,
}) => {
  const inputBaseClass =
    'mt-2 block w-full rounded-xl border border-blue-100 bg-white px-3 py-2.5 text-sm text-gray-900 shadow-sm outline-none transition hover:border-blue-200 focus:border-blue-400 focus:ring-1 focus:ring-blue-100';

  const fallbackFrom = import.meta.env.VITE_DEFAULT_FROM || '';
  const [formData, setFormData] = useState({ From: '', To: '' });
  const [selectedVendorId, setSelectedVendorId] = useState('');
  const [errors, setErrors] = useState({});

  const { data: trunksData, isLoading: trunksLoading } = useQuery({
    queryKey: ['trunks', 'outbound', 'active'],
    queryFn: () =>
      listTrunks({
        limit: 500,
        status: 'active',
        route_type: 'outbound',
      }),
  });

  const fromOptions = useMemo(
    () => collectOutboundCallerIds(trunksData?.trunks || []),
    [trunksData]
  );

  const selectedFromOption = useMemo(
    () => fromOptions.find((opt) => opt.value === formData.From),
    [fromOptions, formData.From]
  );

  useEffect(() => {
    if (formData.From) return;
    if (fromOptions.length) {
      setFormData((prev) => ({ ...prev, From: fromOptions[0].value }));
      return;
    }
    if (!trunksLoading && fallbackFrom) {
      setFormData((prev) => ({ ...prev, From: fallbackFrom }));
    }
  }, [fromOptions, formData.From, trunksLoading, fallbackFrom]);

  const selectedVendor = useMemo(
    () => vendors.find((vendor) => String(vendor.vendor_id) === String(selectedVendorId)),
    [vendors, selectedVendorId]
  );

  const vendorEndpointLabel = useMemo(() => {
    if (!selectedVendor) return '';
    const urlType = (selectedVendor.url_type || 'direct').toLowerCase();
    if (urlType === 'dynamic') {
      return selectedVendor.resolve_api_url || '';
    }
    return selectedVendor.websocket_url || '';
  }, [selectedVendor]);

  const validate = () => {
    const newErrors = {};

    if (!validateRequired(formData.From)) {
      newErrors.From = 'From number is required';
    } else if (
      !fromOptions.some((opt) => opt.value === formData.From) &&
      !validatePhoneNumber(formData.From)
    ) {
      newErrors.From = 'Invalid phone number format';
    }

    if (!validateRequired(formData.To)) {
      newErrors.To = 'To number is required';
    } else if (!validatePhoneNumber(formData.To)) {
      newErrors.To = 'Invalid phone number format';
    }

    if (!validateRequired(selectedVendorId)) {
      newErrors.vendor_id = 'Please select a vendor';
    } else if (selectedVendor) {
      const urlType = (selectedVendor.url_type || 'direct').toLowerCase();
      if (urlType === 'dynamic' && !selectedVendor.resolve_api_url) {
        newErrors.vendor_id = 'Selected vendor has no resolve API URL configured';
      }
      if (urlType === 'direct' && !selectedVendor.websocket_url) {
        newErrors.vendor_id = 'Selected vendor has no WebSocket URL configured';
      }
    }

    if (selectedVendor?.callback_url && !validateURL(selectedVendor.callback_url)) {
      newErrors.vendor_id = 'Selected vendor has an invalid callback URL';
    }

    setErrors(newErrors);
    return Object.keys(newErrors).length === 0;
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    if (!validate()) {
      return;
    }

    onSubmit({
      vendor_id: Number(selectedVendorId),
      From: formData.From,
      To: formData.To,
    });
  };

  return (
    <div className="rounded-2xl border border-gray-200 bg-white shadow-sm overflow-hidden min-h-[640px] flex flex-col">
      <div className="px-6 py-5 border-b border-gray-200 bg-white">
        <h3 className="text-lg font-semibold text-gray-900">Call Details</h3>
        <p className="mt-1 text-sm text-gray-500">
          Select a vendor. The server resolves the WebSocket URL using your tenant vendor configuration.
        </p>
      </div>
      <form onSubmit={handleSubmit} className="p-6 space-y-8">
        <div className="grid grid-cols-1 gap-6 md:grid-cols-2">
          <div>
            <label htmlFor="To" className="block text-sm font-medium text-gray-700">
              To Number (Destination) <span className="text-red-500">*</span>
            </label>
            <input
              type="text"
              id="To"
              name="To"
              value={formData.To}
              onChange={(e) => {
                setFormData((prev) => ({ ...prev, To: e.target.value }));
                if (errors.To) {
                  setErrors((prev) => ({ ...prev, To: '' }));
                }
              }}
              className={`${inputBaseClass} ${errors.To ? 'border-red-500' : ''}`}
              placeholder="+1234567890"
            />
            {errors.To && <p className="mt-1 text-sm text-red-600">{errors.To}</p>}
          </div>
          <div>
            <label htmlFor="From" className="block text-sm font-medium text-gray-700">
              From Number (Caller ID) <span className="text-red-500">*</span>
            </label>
            <select
              id="From"
              name="From"
              value={formData.From}
              onChange={(e) => {
                setFormData((prev) => ({ ...prev, From: e.target.value }));
                if (errors.From) {
                  setErrors((prev) => ({ ...prev, From: '' }));
                }
              }}
              disabled={trunksLoading}
              className={`${inputBaseClass} ${errors.From ? 'border-red-500' : ''}`}
            >
              <option value="">
                {trunksLoading
                  ? 'Loading outbound numbers...'
                  : fromOptions.length
                    ? 'Select outbound number'
                    : 'No outbound route numbers found'}
              </option>
              {fromOptions.map((opt) => (
                <option key={`${opt.trunkId}-${opt.value}`} value={opt.value}>
                  {opt.label}
                </option>
              ))}
              {!fromOptions.length && fallbackFrom ? (
                <option value={fallbackFrom}>{fallbackFrom} (default)</option>
              ) : null}
            </select>
            {errors.From && <p className="mt-1 text-sm text-red-600">{errors.From}</p>}
            {selectedFromOption?.prefix ? (
              <p className="mt-1 text-xs text-gray-500">
                Outbound prefix from Routes: {selectedFromOption.prefix} (applied to the destination when the call is placed)
              </p>
            ) : (
              <p className="mt-1 text-xs text-gray-500">
                Numbers come from active outbound routes. Prefix is the route Add Digits value.
              </p>
            )}
          </div>
        </div>

        <div>
          <label htmlFor="vendor_id" className="block text-sm font-medium text-gray-700">
            Select Vendor <span className="text-red-500">*</span>
          </label>
          <select
            id="vendor_id"
            name="vendor_id"
            value={selectedVendorId}
            onChange={(e) => {
              setSelectedVendorId(e.target.value);
              if (errors.vendor_id) {
                setErrors((prev) => ({ ...prev, vendor_id: '' }));
              }
            }}
            className={`${inputBaseClass} ${errors.vendor_id ? 'border-red-500' : ''}`}
            disabled={vendorsLoading}
          >
            <option value="">
              {vendorsLoading ? 'Loading vendors...' : 'Select a vendor'}
            </option>
            {vendors.map((vendor) => (
              <option key={vendor.vendor_id} value={vendor.vendor_id}>
                {vendor.vendor_name}
              </option>
            ))}
          </select>
          {errors.vendor_id && <p className="mt-1 text-sm text-red-600">{errors.vendor_id}</p>}
        </div>

        <div className="grid grid-cols-1 gap-6 md:grid-cols-2">
          <div>
            <label className="block text-sm font-medium text-gray-700">URL Type</label>
            <input
              type="text"
              value={selectedVendor ? (selectedVendor.url_type || 'direct') : ''}
              disabled
              className={`${inputBaseClass} bg-gray-50 text-gray-700 cursor-not-allowed capitalize`}
              placeholder="Select a vendor"
            />
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700">
              {selectedVendor?.url_type === 'dynamic' ? 'Resolve API URL' : 'WebSocket URL'}
            </label>
            <input
              type="text"
              value={vendorEndpointLabel}
              disabled
              className={`${inputBaseClass} bg-gray-50 text-gray-700 cursor-not-allowed`}
              placeholder="Select a vendor to load URL"
            />
          </div>
        </div>

        <div>
          <label htmlFor="vendor_callback_url" className="block text-sm font-medium text-gray-700">
            Status Callback URL
          </label>
          <input
            type="text"
            id="vendor_callback_url"
            value={selectedVendor?.callback_url || ''}
            disabled
            className={`${inputBaseClass} bg-gray-50 text-gray-700 cursor-not-allowed`}
            placeholder="Select a vendor to load URL"
          />
        </div>

        <div className="flex flex-col gap-3 sm:flex-row sm:justify-end">
          <button
            type="button"
            onClick={() => {
              setFormData({ From: fromOptions[0]?.value || fallbackFrom || '', To: '' });
              setSelectedVendorId('');
            }}
            className="px-4 py-2 border border-gray-300 rounded-lg text-gray-700 hover:bg-gray-50"
          >
            Clear
          </button>
          <button
            type="submit"
            disabled={loading}
            className="px-5 py-2.5 rounded-lg border border-blue-200 bg-blue-100 text-blue-700 hover:bg-blue-200 disabled:opacity-50 disabled:cursor-not-allowed flex items-center justify-center"
          >
            {loading ? (
              <>
                <LoadingSpinner size="sm" className="mr-2" />
                Initiating...
              </>
            ) : (
              'Initiate Call'
            )}
          </button>
        </div>
      </form>
    </div>
  );
};

export default VendorCallForm;
