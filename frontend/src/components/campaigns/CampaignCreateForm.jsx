import { useEffect, useMemo, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { getAvailableDids } from '../../services/campaignService';
import LoadingSpinner from '../common/LoadingSpinner';

const normalizeDid = (value) => String(value || '').replace(/\D/g, '');

const didMatches = (a, b) => {
  const left = normalizeDid(a);
  const right = normalizeDid(b);
  if (!left || !right) {
    return false;
  }
  if (left === right) {
    return true;
  }
  if (left.length >= 10 && right.length >= 10) {
    return left.slice(-10) === right.slice(-10);
  }
  return false;
};

const isDidInList = (did, list) => list.some((item) => didMatches(did, item));

const emptyForm = {
  campaign_name: '',
  vendor_id: '',
  websocket_url: '',
  status_callback_url: '',
  from_number: '',
  channels: 1,
  custom_fields: '',
  is_running: false,
  recording_enabled: true,
  did_management_enabled: false,
  did_retry_interval_minutes: 20,
  selected_dids: [],
};

const CampaignCreateForm = ({
  onSubmit,
  onCancel,
  loading = false,
  initialData = null,
  vendors = [],
}) => {
  const [formData, setFormData] = useState(emptyForm);
  const [customFieldsOpen, setCustomFieldsOpen] = useState(false);
  const [errors, setErrors] = useState({});
  const vendorDraftsRef = useRef({});
  const initialSnapshotRef = useRef(null);

  const editKey = initialData?.campaign_id ?? 'create';

  useEffect(() => {
    vendorDraftsRef.current = {};
    if (!initialData) {
      initialSnapshotRef.current = null;
      setFormData(emptyForm);
      return;
    }
    initialSnapshotRef.current = {
      vendor_id: initialData.vendor_id ? String(initialData.vendor_id) : '',
      from_number: initialData.from_number || '',
      selected_dids: Array.isArray(initialData.selected_dids) ? [...initialData.selected_dids] : [],
      websocket_url: initialData.websocket_url || '',
      status_callback_url: initialData.status_callback_url || '',
    };
    setFormData({
      campaign_name: initialData.campaign_name || '',
      vendor_id: initialData.vendor_id ? String(initialData.vendor_id) : '',
      websocket_url: initialData.websocket_url || '',
      status_callback_url: initialData.status_callback_url || '',
      from_number: initialData.from_number || '',
      channels: initialData.channels ?? 1,
      custom_fields: initialData.custom_fields
        ? JSON.stringify(initialData.custom_fields, null, 2)
        : '',
      is_running: Boolean(initialData.is_running),
      recording_enabled: typeof initialData.recording_enabled === 'boolean'
        ? initialData.recording_enabled
        : true,
      did_management_enabled: Boolean(initialData.did_management_enabled),
      did_retry_interval_minutes: Number(initialData.did_retry_interval_minutes || 20),
      selected_dids: Array.isArray(initialData.selected_dids) ? [...initialData.selected_dids] : [],
    });
    setErrors({});
    setCustomFieldsOpen(false);
  }, [editKey]);

  const vendorIdNum = formData.vendor_id ? Number(formData.vendor_id) : null;
  const { data: availableDidsData, isLoading: didsLoading, isFetching: didsFetching } = useQuery({
    queryKey: ['campaign-available-dids', vendorIdNum],
    queryFn: () => getAvailableDids(vendorIdNum),
    enabled: Boolean(vendorIdNum),
    staleTime: 30_000,
  });
  const availableDids = availableDidsData?.dids || [];
  const didsReady = Boolean(vendorIdNum) && !didsLoading && !didsFetching;

  useEffect(() => {
    if (!didsReady) {
      return;
    }

    setFormData((prev) => {
      let changed = false;
      const next = { ...prev };

      const from = prev.from_number?.trim();
      if (from && !isDidInList(from, availableDids)) {
        next.from_number = '';
        changed = true;
      }

      const filteredSelected = (prev.selected_dids || []).filter((did) => isDidInList(did, availableDids));
      if (filteredSelected.length !== (prev.selected_dids || []).length) {
        next.selected_dids = filteredSelected;
        changed = true;
      }

      return changed ? next : prev;
    });
  }, [didsReady, availableDids, vendorIdNum]);

  const parsedCustomFields = useMemo(() => {
    if (!formData.custom_fields.trim()) {
      return null;
    }
    try {
      return JSON.parse(formData.custom_fields);
    } catch (err) {
      return undefined;
    }
  }, [formData.custom_fields]);

  const handleChange = (e) => {
    const { name, value } = e.target;
    let nextValue = value;
    if (name === 'is_running' || name === 'recording_enabled' || name === 'did_management_enabled') {
      nextValue = value === 'true';
    } else if (name === 'did_retry_interval_minutes' || name === 'channels') {
      nextValue = value;
    }
    setFormData((prev) => {
      const next = { ...prev, [name]: nextValue };
      if (name === 'did_management_enabled' && !nextValue) {
        next.selected_dids = [];
      }
      if (name === 'vendor_id') {
        const prevVendorId = String(prev.vendor_id || '');
        if (prevVendorId) {
          vendorDraftsRef.current[prevVendorId] = {
            from_number: prev.from_number || '',
            selected_dids: [...(prev.selected_dids || [])],
          };
        }

        const newVendorId = String(value || '');
        const vendor = vendors.find((item) => String(item.vendor_id) === newVendorId);
        let restored = vendorDraftsRef.current[newVendorId];
        if (!restored && initialSnapshotRef.current?.vendor_id === newVendorId) {
          restored = {
            from_number: initialSnapshotRef.current.from_number || '',
            selected_dids: [...(initialSnapshotRef.current.selected_dids || [])],
          };
        }

        if (vendor) {
          const isDynamic = (vendor.url_type || '').toLowerCase() === 'dynamic';
          next.websocket_url = isDynamic
            ? ''
            : (vendor.websocket_url || '');
          next.status_callback_url = vendor.callback_enabled
            ? vendor.callback_url || ''
            : '';
        } else {
          next.websocket_url = '';
          next.status_callback_url = '';
        }

        next.from_number = restored?.from_number ?? '';
        next.selected_dids = restored?.selected_dids ?? [];
      }
      return next;
    });
    if (errors[name]) {
      setErrors((prev) => ({ ...prev, [name]: '' }));
    }
  };

  const toggleDid = (did) => {
    setFormData((prev) => {
      const selected = [...(prev.selected_dids || [])];
      const idx = selected.indexOf(did);
      if (idx >= 0) {
        selected.splice(idx, 1);
      } else {
        selected.push(did);
      }
      return { ...prev, selected_dids: selected };
    });
    if (errors.selected_dids) {
      setErrors((prev) => ({ ...prev, selected_dids: '' }));
    }
  };

  const moveDid = (did, direction) => {
    setFormData((prev) => {
      const selected = [...(prev.selected_dids || [])];
      const idx = selected.indexOf(did);
      if (idx < 0) return prev;
      const target = direction === 'up' ? idx - 1 : idx + 1;
      if (target < 0 || target >= selected.length) return prev;
      [selected[idx], selected[target]] = [selected[target], selected[idx]];
      return { ...prev, selected_dids: selected };
    });
  };

  const validate = () => {
    const nextErrors = {};
    if (!formData.campaign_name.trim()) {
      nextErrors.campaign_name = 'Campaign name is required';
    }
    if (!formData.vendor_id) {
      nextErrors.vendor_id = 'Vendor is required';
    }
    const selectedVendor = vendors.find(
      (vendor) => String(vendor.vendor_id) === String(formData.vendor_id),
    );
    const isDynamicVendor = (selectedVendor?.url_type || '').toLowerCase() === 'dynamic';
    if (!isDynamicVendor && !formData.websocket_url.trim()) {
      nextErrors.websocket_url = 'WebSocket URL is required for the selected vendor';
    }
    if (formData.channels && Number(formData.channels) < 1) {
      nextErrors.channels = 'Channels must be at least 1';
    }
    if (formData.custom_fields.trim() && parsedCustomFields === undefined) {
      nextErrors.custom_fields = 'Custom fields must be valid JSON';
      setCustomFieldsOpen(true);
    }
    if (formData.did_management_enabled) {
      if (!formData.selected_dids?.length) {
        nextErrors.selected_dids = 'Select at least one DID for DID Management';
      }
      if (Number(formData.did_retry_interval_minutes) < 1) {
        nextErrors.did_retry_interval_minutes = 'Retry interval must be at least 1 minute';
      }
    }
    setErrors(nextErrors);
    return Object.keys(nextErrors).length === 0;
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    if (!validate()) {
      return;
    }
    const payload = {
      campaign_name: formData.campaign_name.trim(),
      vendor_id: Number(formData.vendor_id),
      websocket_url: formData.websocket_url.trim() || null,
      status_callback_url: formData.status_callback_url.trim() || null,
      from_number: formData.from_number.trim() || null,
      channels: Number(formData.channels) || 1,
      custom_fields: parsedCustomFields || null,
      is_running: formData.is_running,
      recording_enabled: formData.recording_enabled,
      did_management_enabled: formData.did_management_enabled,
      did_retry_interval_minutes: Number(formData.did_retry_interval_minutes) || 20,
    };
    if (formData.did_management_enabled) {
      payload.selected_dids = [...formData.selected_dids];
    } else if (isEdit) {
      payload.selected_dids = [];
    }
    onSubmit(payload);
  };

  const resetForm = () => {
    setFormData(emptyForm);
    setErrors({});
    setCustomFieldsOpen(false);
    vendorDraftsRef.current = {};
    initialSnapshotRef.current = null;
  };

  const isEdit = Boolean(initialData?.campaign_id);
  const labelClass = 'block text-xs font-medium text-gray-700';
  const inputBase =
    'mt-0.5 w-full rounded-md border border-gray-300 bg-white px-2.5 py-1.5 text-sm text-gray-800 shadow-sm focus:border-blue-500 focus:ring-1 focus:ring-blue-100';
  const inputError = 'border-red-500 focus:border-red-500 focus:ring-red-100';
  const didManagementOn = Boolean(formData.did_management_enabled);
  const unselectedDids = availableDids.filter((did) => !formData.selected_dids.includes(did));
  const selectedVendor = vendors.find(
    (vendor) => String(vendor.vendor_id) === String(formData.vendor_id),
  );
  const isDynamicVendor = (selectedVendor?.url_type || '').toLowerCase() === 'dynamic';
  const fromNumberOptions = useMemo(() => [...availableDids], [availableDids]);
  const fromNumberLoading = Boolean(formData.vendor_id) && (didsLoading || didsFetching);
  const fromNumberDisabled = didManagementOn || !formData.vendor_id || fromNumberLoading;

  return (
    <div className="flex w-full flex-col overflow-hidden rounded-xl border border-gray-200 bg-white shadow-2xl">
      <div className="flex-shrink-0 border-b border-gray-200 px-4 py-2">
        <h3 className="text-base font-semibold text-gray-900">
          {isEdit ? 'Edit Campaign' : 'Create Campaign'}
        </h3>
      </div>

      <form onSubmit={handleSubmit} className="flex flex-col">
        <div
          className={`space-y-2 px-3 py-2 sm:px-4 sm:py-2.5 ${
            didManagementOn || customFieldsOpen
              ? 'max-h-[calc(96dvh-7rem)] overflow-y-auto overscroll-contain'
              : ''
          }`}
        >
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
            <div>
              <label htmlFor="campaign_name" className={labelClass}>
                Campaign Name <span className="text-red-500">*</span>
              </label>
              <input
                id="campaign_name"
                name="campaign_name"
                value={formData.campaign_name}
                onChange={handleChange}
                className={`${inputBase} ${errors.campaign_name ? inputError : ''}`}
                placeholder="ConVox Campaign"
              />
              {errors.campaign_name && (
                <p className="mt-0.5 text-xs text-red-600">{errors.campaign_name}</p>
              )}
            </div>

            <div>
              <label htmlFor="vendor_id" className={labelClass}>
                Vendor <span className="text-red-500">*</span>
              </label>
              <select
                id="vendor_id"
                name="vendor_id"
                value={formData.vendor_id}
                onChange={handleChange}
                className={`${inputBase} ${errors.vendor_id ? inputError : ''}`}
              >
                <option value="">Select vendor</option>
                {vendors.map((vendor) => (
                  <option key={vendor.vendor_id} value={String(vendor.vendor_id)}>
                    {vendor.vendor_name}
                    {(vendor.url_type || '').toLowerCase() === 'dynamic' ? ' (Dynamic API)' : ' (Direct WS)'}
                  </option>
                ))}
              </select>
              {errors.vendor_id && (
                <p className="mt-0.5 text-xs text-red-600">{errors.vendor_id}</p>
              )}
            </div>

            <div>
              <label htmlFor="is_running" className={labelClass}>
                Active (Y/N)
              </label>
              <select
                id="is_running"
                name="is_running"
                value={String(formData.is_running)}
                onChange={handleChange}
                className={inputBase}
              >
                <option value="true">Y</option>
                <option value="false">N</option>
              </select>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            <div>
              <label htmlFor="websocket_url" className={labelClass}>
                {isDynamicVendor ? 'Resolve API URL' : 'WebSocket URL'}
                {!isDynamicVendor && <span className="text-red-500"> *</span>}
              </label>
              <input
                id="websocket_url"
                name="websocket_url"
                value={isDynamicVendor ? (selectedVendor?.resolve_api_url || '') : formData.websocket_url}
                onChange={handleChange}
                readOnly={isDynamicVendor}
                className={`${inputBase} ${isDynamicVendor ? 'bg-gray-50 text-gray-600' : ''} ${errors.websocket_url ? inputError : ''}`}
                placeholder={isDynamicVendor ? 'Resolved from vendor at call time' : 'wss://bot.example.com/ws'}
              />
              {errors.websocket_url && (
                <p className="mt-0.5 text-xs text-red-600">{errors.websocket_url}</p>
              )}
            </div>

            <div>
              <label htmlFor="status_callback_url" className={labelClass}>
                Status Callback URL
              </label>
              <input
                id="status_callback_url"
                name="status_callback_url"
                value={formData.status_callback_url}
                onChange={handleChange}
                className={inputBase}
                placeholder="https://example.com/webhook"
              />
            </div>
          </div>

          <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
            <div>
              <label htmlFor="recording_enabled" className={labelClass}>
                Recording
              </label>
              <select
                id="recording_enabled"
                name="recording_enabled"
                value={String(formData.recording_enabled)}
                onChange={handleChange}
                className={inputBase}
              >
                <option value="true">Enabled</option>
                <option value="false">Disabled</option>
              </select>
            </div>

            <div>
              <label htmlFor="from_number" className={labelClass}>
                From Number
              </label>
              <select
                id="from_number"
                name="from_number"
                value={formData.from_number}
                onChange={handleChange}
                disabled={fromNumberDisabled}
                className={`${inputBase} ${fromNumberDisabled ? 'bg-gray-50 text-gray-500' : ''}`}
              >
                <option value="">
                  {!formData.vendor_id
                    ? 'Select vendor first'
                    : fromNumberLoading
                      ? 'Loading DIDs...'
                      : fromNumberOptions.length
                        ? 'Select caller DID'
                        : 'No DIDs assigned to vendor'}
                </option>
                {fromNumberOptions.map((did) => (
                  <option key={did} value={did}>
                    {did}
                  </option>
                ))}
              </select>
              {didManagementOn ? (
                <p className="mt-0.5 text-[11px] leading-tight text-gray-500">
                  Caller ID uses DID Management order when enabled.
                </p>
              ) : !formData.vendor_id ? (
                <p className="mt-0.5 text-[11px] leading-tight text-gray-500">
                  Choose a vendor to load assigned DIDs.
                </p>
              ) : !fromNumberLoading && fromNumberOptions.length === 0 ? (
                <p className="mt-0.5 text-[11px] leading-tight text-amber-600">
                  Assign DIDs to this vendor&apos;s routes first.
                </p>
              ) : null}
            </div>

            <div>
              <label htmlFor="channels" className={labelClass}>
                Channels
              </label>
              <input
                id="channels"
                name="channels"
                type="number"
                min="1"
                value={formData.channels}
                onChange={handleChange}
                className={`${inputBase} ${errors.channels ? inputError : ''}`}
                placeholder="1"
              />
              {errors.channels && (
                <p className="mt-0.5 text-xs text-red-600">{errors.channels}</p>
              )}
            </div>
          </div>

          <div className="border-t border-gray-100 pt-2">
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
              <div>
                <label htmlFor="did_management_enabled" className={labelClass}>
                  DID Management
                </label>
                <select
                  id="did_management_enabled"
                  name="did_management_enabled"
                  value={String(formData.did_management_enabled)}
                  onChange={handleChange}
                  className={inputBase}
                >
                  <option value="false">Disabled</option>
                  <option value="true">Enabled</option>
                </select>
              </div>

              {didManagementOn && (
                <div>
                  <label htmlFor="did_retry_interval_minutes" className={labelClass}>
                    Retry Interval (min)
                  </label>
                  <input
                    id="did_retry_interval_minutes"
                    name="did_retry_interval_minutes"
                    type="number"
                    min="1"
                    value={formData.did_retry_interval_minutes}
                    onChange={handleChange}
                    className={`${inputBase} ${errors.did_retry_interval_minutes ? inputError : ''}`}
                  />
                  {errors.did_retry_interval_minutes && (
                    <p className="mt-0.5 text-xs text-red-600">{errors.did_retry_interval_minutes}</p>
                  )}
                </div>
              )}
            </div>

            {didManagementOn && (
              <div className="mt-2 space-y-2">
                {fromNumberLoading ? (
                  <div className="flex items-center gap-2 text-sm text-gray-500">
                    <LoadingSpinner size="sm" />
                    Loading available DIDs...
                  </div>
                ) : availableDids.length === 0 ? (
                  <p className="text-sm text-amber-700 bg-amber-50 border border-amber-200 rounded-lg px-3 py-2">
                    No DIDs are available for your tenant. Assign DIDs to trunks or the mall pool first.
                  </p>
                ) : (
                  <>
                    {formData.selected_dids.length > 0 && (
                      <div>
                        <p className={`${labelClass} mb-1`}>Dial order</p>
                        <ul className="max-h-20 space-y-1 overflow-y-auto">
                          {formData.selected_dids.map((did, index) => (
                            <li
                              key={did}
                              className="flex items-center justify-between gap-2 rounded border border-blue-200 bg-blue-50 px-2 py-1 text-xs"
                            >
                              <span className="font-medium text-blue-900 truncate">
                                {index + 1}. {did}
                              </span>
                              <div className="flex shrink-0 items-center gap-0.5">
                                <button
                                  type="button"
                                  onClick={() => moveDid(did, 'up')}
                                  disabled={index === 0}
                                  className="px-1.5 py-0.5 rounded border border-blue-200 text-blue-700 hover:bg-blue-100 disabled:opacity-40"
                                  aria-label={`Move ${did} up`}
                                >
                                  ↑
                                </button>
                                <button
                                  type="button"
                                  onClick={() => moveDid(did, 'down')}
                                  disabled={index === formData.selected_dids.length - 1}
                                  className="px-1.5 py-0.5 rounded border border-blue-200 text-blue-700 hover:bg-blue-100 disabled:opacity-40"
                                  aria-label={`Move ${did} down`}
                                >
                                  ↓
                                </button>
                                <button
                                  type="button"
                                  onClick={() => toggleDid(did)}
                                  className="px-1.5 py-0.5 rounded border border-red-200 text-red-700 hover:bg-red-50"
                                >
                                  ×
                                </button>
                              </div>
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}

                    <div>
                      <p className={`${labelClass} mb-1`}>Available DIDs</p>
                      <div className="grid max-h-20 grid-cols-2 gap-1 overflow-y-auto rounded border border-gray-200 p-1.5 lg:grid-cols-3">
                        {unselectedDids.map((did) => (
                          <label
                            key={did}
                            className="flex items-center gap-1.5 rounded border border-gray-200 px-2 py-0.5 text-xs hover:bg-gray-50 cursor-pointer"
                          >
                            <input
                              type="checkbox"
                              checked={false}
                              onChange={() => toggleDid(did)}
                              className="rounded border-gray-300 text-blue-600 focus:ring-blue-500"
                            />
                            <span className="text-gray-800">{did}</span>
                          </label>
                        ))}
                        {unselectedDids.length === 0 && formData.selected_dids.length > 0 && (
                          <p className="text-sm text-gray-500 col-span-full">All available DIDs are selected.</p>
                        )}
                      </div>
                    </div>
                  </>
                )}
                {errors.selected_dids && (
                  <p className="text-xs text-red-600">{errors.selected_dids}</p>
                )}
              </div>
            )}
          </div>

          <div className="border-t border-gray-100 pt-1">
            <button
              type="button"
              onClick={() => setCustomFieldsOpen((open) => !open)}
              className="flex w-full items-center justify-between py-1 text-left text-xs font-semibold text-gray-800"
              aria-expanded={customFieldsOpen}
            >
              <span>Custom Fields (JSON) — optional</span>
              <span className="text-gray-500">{customFieldsOpen ? '▾' : '▸'}</span>
            </button>
            {customFieldsOpen && (
              <div className="pb-1">
                <label htmlFor="custom_fields" className="sr-only">
                  Custom Fields (JSON)
                </label>
                <textarea
                  id="custom_fields"
                  name="custom_fields"
                  rows={3}
                  value={formData.custom_fields}
                  onChange={handleChange}
                  className={`${inputBase} ${errors.custom_fields ? inputError : ''}`}
                  placeholder='{"source":"web","priority":"high"}'
                />
                {errors.custom_fields && (
                  <p className="mt-0.5 text-xs text-red-600">{errors.custom_fields}</p>
                )}
                {parsedCustomFields && (
                  <p className="mt-1 text-xs text-emerald-600">JSON looks good.</p>
                )}
              </div>
            )}
          </div>
        </div>

        <div className="flex flex-shrink-0 flex-wrap items-center justify-between gap-2 border-t border-gray-200 px-3 py-2 sm:px-4">
          <button
            type="button"
            onClick={() => {
              resetForm();
              onCancel();
            }}
            className="px-3 py-1.5 text-sm rounded-md border border-gray-300 text-gray-700 hover:bg-gray-50"
          >
            Cancel
          </button>
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={resetForm}
              className="px-3 py-1.5 text-sm rounded-md border border-gray-200 text-gray-600 hover:bg-gray-50"
            >
              Reset
            </button>
            <button
              type="submit"
              disabled={loading}
              className="px-4 py-1.5 text-sm rounded-md bg-blue-600 text-white hover:bg-blue-500 disabled:opacity-50 disabled:cursor-not-allowed flex items-center"
            >
              {loading ? (
                <>
                  <LoadingSpinner size="sm" className="mr-2" />
                  Saving...
                </>
              ) : (
                isEdit ? 'Update Campaign' : 'Create Campaign'
              )}
            </button>
          </div>
        </div>
      </form>
    </div>
  );
};

export default CampaignCreateForm;
