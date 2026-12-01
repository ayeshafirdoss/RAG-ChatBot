import { useEffect, useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { DEFAULT_WS_URL } from '../../utils/constants';
import { appendBotIdToWsUrl } from '../../utils/wsUrl';
import { validatePhoneNumber, validateWebSocketURL, validateURL, validateRequired } from '../../utils/validators';
import {
  emptyVariableValues,
  getBotDynamicVariables,
  missingRequiredVariables,
  packDynamicVariableValues,
} from '../../utils/dynamicVariables';
import { collectOutboundCallerIds } from '../../utils/outboundCallerIds';
import { listTrunks } from '../../services/trunkService';
import LoadingSpinner from '../common/LoadingSpinner';

const BulkCallForm = ({ onSubmit, loading = false, bots = [], botsLoading = false }) => {
  const MAX_BULK_TO_NUMBERS = 5000;
  const inputBaseClass =
    'mt-2 block w-full rounded-xl border border-blue-100 bg-white px-3 py-2.5 text-sm text-gray-900 shadow-sm outline-none transition hover:border-blue-200 focus:border-blue-400 focus:ring-1 focus:ring-blue-100';
  const keyInputClass =
    'rounded-xl border border-blue-100 bg-white px-3 py-2 text-sm text-gray-900 shadow-sm outline-none transition hover:border-blue-200 focus:border-blue-400 focus:ring-1 focus:ring-blue-100';
  const valueInputClass =
    'flex-1 rounded-xl border border-blue-100 bg-white px-3 py-2 text-sm text-gray-900 shadow-sm outline-none transition hover:border-blue-200 focus:border-blue-400 focus:ring-1 focus:ring-blue-100';

  const [formData, setFormData] = useState({
    From: '',
    To: [],
    WebsocketUrl: '',
    StatusCallback: '',
  });
  const [selectedBotId, setSelectedBotId] = useState('');
  const [customFields, setCustomFields] = useState([
    { key: 'platform_agent_id', value: '' },
    { key: 'public_key', value: '' },
  ]);
  const [variableValues, setVariableValues] = useState({});
  const [phoneNumbers, setPhoneNumbers] = useState('');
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
    if (formData.From || !fromOptions.length) return;
    setFormData((prev) => ({ ...prev, From: fromOptions[0].value }));
  }, [fromOptions, formData.From]);

  const selectedBot = useMemo(
    () => bots.find((b) => String(b.bot_id) === String(selectedBotId)),
    [bots, selectedBotId]
  );
  const dynamicVariables = useMemo(
    () => getBotDynamicVariables(selectedBot),
    [selectedBot]
  );

  useEffect(() => {
    setVariableValues(emptyVariableValues(dynamicVariables));
  }, [selectedBotId, dynamicVariables.length]);

  const handleChange = (e) => {
    const { name, value } = e.target;
    setFormData((prev) => ({ ...prev, [name]: value }));
    if (errors[name]) {
      setErrors((prev) => ({ ...prev, [name]: '' }));
    }
  };

  const updateCustomField = (index, field, value) => {
    setCustomFields((prev) =>
      prev.map((item, idx) => (idx === index ? { ...item, [field]: value } : item))
    );
  };

  const addCustomField = () => {
    setCustomFields((prev) => [...prev, { key: '', value: '' }]);
  };

  const removeCustomField = (index) => {
    setCustomFields((prev) => prev.filter((_, idx) => idx !== index));
  };

  const handlePhoneNumbersChange = (e) => {
    const value = e.target.value;
    setPhoneNumbers(value);
    
    // Parse phone numbers (one per line or comma-separated)
    const numbers = value
      .split(/[,\n]/)
      .map((num) => num.trim())
      .filter((num) => num.length > 0);
    setFormData((prev) => ({ ...prev, To: numbers }));
  };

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

    if (!formData.To || formData.To.length === 0) {
      newErrors.To = 'At least one phone number is required';
    } else if (formData.To.length > MAX_BULK_TO_NUMBERS) {
      newErrors.To = `Too many numbers (${formData.To.length}). Max allowed is ${MAX_BULK_TO_NUMBERS}. Use List Upload (Campaign) for large leads.`;
    } else {
      const invalidNumbers = formData.To.filter((num) => !validatePhoneNumber(num));
      if (invalidNumbers.length > 0) {
        newErrors.To = `Invalid phone number format: ${invalidNumbers.join(', ')}`;
      }
    }

    if (!validateRequired(selectedBotId)) {
      newErrors.bot_id = 'Please select a bot';
    }

    const missing = missingRequiredVariables(dynamicVariables, variableValues);
    if (missing.length) {
      newErrors.dynamic_variables = `Missing required: ${missing.join(', ')}`;
    }

    if (formData.WebsocketUrl && !validateWebSocketURL(formData.WebsocketUrl)) {
      newErrors.WebsocketUrl = 'Invalid WebSocket URL format';
    }

    if (formData.StatusCallback && !validateURL(formData.StatusCallback)) {
      newErrors.StatusCallback = 'Invalid URL format';
    }

    setErrors(newErrors);
    return Object.keys(newErrors).length === 0;
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    if (validate()) {
      const customPayload = customFields.reduce((acc, field) => {
        const key = field.key.trim();
        if (key) {
          acc[key] = field.value;
        }
        return acc;
      }, {});
      if (selectedBotId) {
        customPayload.bot_id = selectedBotId;
      }
      const packed = packDynamicVariableValues(variableValues);
      if (Object.keys(packed).length) {
        customPayload.dynamic_variables = packed;
      }

      const websocketUrl = appendBotIdToWsUrl(
        formData.WebsocketUrl || DEFAULT_WS_URL,
        selectedBotId
      );

      onSubmit({
        ...formData,
        WebsocketUrl: websocketUrl,
        custom_field: Object.keys(customPayload).length > 0 ? customPayload : null,
      });
    }
  };

  return (
    <div className="rounded-2xl border border-gray-200 bg-white shadow-sm overflow-hidden min-h-[640px] flex flex-col">
      <div className="px-6 py-5 border-b border-gray-200 bg-white">
        <h3 className="text-lg font-semibold text-gray-900">Call Details</h3>
        <p className="mt-1 text-sm text-gray-500">
          Enter source, destination numbers, and callbacks to initiate multi calls.
        </p>
      </div>
      <form onSubmit={handleSubmit} className="space-y-6 p-6">
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
          <div className="space-y-6">
            <div>
              <label htmlFor="From" className="block text-sm font-medium text-gray-700">
                From Number (Caller ID) <span className="text-red-500">*</span>
              </label>
              <select
                id="From"
                name="From"
                value={formData.From}
                onChange={handleChange}
                disabled={trunksLoading}
                className={`${inputBaseClass} ${
                  errors.From ? 'border-red-500' : ''
                }`}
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
              </select>
              {errors.From && <p className="mt-1 text-sm text-red-600">{errors.From}</p>}
              {selectedFromOption?.prefix ? (
                <p className="mt-1 text-xs text-gray-500">
                  Outbound prefix from Routes: {selectedFromOption.prefix}
                </p>
              ) : null}
            </div>

            <div>
              <label htmlFor="To" className="block text-sm font-medium text-gray-700">
                To Numbers (Comma-separated or one per line) <span className="text-red-500">*</span>
              </label>
              <textarea
                id="To"
                name="To"
                value={phoneNumbers}
                onChange={handlePhoneNumbersChange}
                rows={8}
                className={`${inputBaseClass} min-h-[180px] ${
                  errors.To ? 'border-red-500' : ''
                }`}
                placeholder="+1234567890, +1234567891, +1234567892"
              />
              {errors.To && <p className="mt-1 text-sm text-red-600">{errors.To}</p>}
              <p className="mt-1 text-sm text-gray-500">
                {formData.To.length} number(s) entered
              </p>
              {formData.To.length > MAX_BULK_TO_NUMBERS && (
                <p className="mt-1 text-xs text-amber-700">
                  Large uploads (like 5 lac/10 lac leads) are not supported on this screen. Use List Upload (Campaign).
                </p>
              )}
            </div>
          </div>

          <div className="space-y-6">
            <div>
              <label htmlFor="bot_id" className="block text-sm font-medium text-gray-700">
                Select Bot <span className="text-red-500">*</span>
              </label>
              <select
                id="bot_id"
                name="bot_id"
                value={selectedBotId}
                onChange={(e) => {
                  setSelectedBotId(e.target.value);
                  if (errors.bot_id) {
                    setErrors((prev) => ({ ...prev, bot_id: '' }));
                  }
                }}
                className={`${inputBaseClass} ${errors.bot_id ? 'border-red-500' : ''}`}
                disabled={botsLoading}
              >
                <option value="">
                  {botsLoading ? 'Loading bots...' : 'Select a bot'}
                </option>
                {bots.map((bot) => (
                  <option key={bot.bot_id} value={bot.bot_id}>
                    {bot.bot_name || `Bot ${bot.bot_id}`}
                  </option>
                ))}
              </select>
              {errors.bot_id && <p className="mt-1 text-sm text-red-600">{errors.bot_id}</p>}
            </div>

            {dynamicVariables.length > 0 && (
              <div className="rounded-xl border border-blue-100 bg-blue-50/40 p-4 space-y-3">
                <div>
                  <h4 className="text-sm font-semibold text-gray-900">Dynamic Variables</h4>
                  <p className="text-xs text-gray-500">
                    Applied to every number in this bulk call (same values).
                  </p>
                </div>
                {dynamicVariables.map((variable) => (
                  <div key={variable.name}>
                    <label className="block text-sm font-medium text-gray-700">
                      {variable.display_name || variable.name}
                      {variable.required ? <span className="text-red-500"> *</span> : null}
                    </label>
                    <input
                      type="text"
                      value={variableValues[variable.name] ?? ''}
                      onChange={(e) =>
                        setVariableValues((prev) => ({ ...prev, [variable.name]: e.target.value }))
                      }
                      className={inputBaseClass}
                      placeholder={variable.name}
                    />
                  </div>
                ))}
                {errors.dynamic_variables && (
                  <p className="text-sm text-red-600">{errors.dynamic_variables}</p>
                )}
              </div>
            )}

            <div>
              <label htmlFor="WebsocketUrl" className="block text-sm font-medium text-gray-700">
                WebSocket URL (Optional)
              </label>
              <input
                type="text"
                id="WebsocketUrl"
                name="WebsocketUrl"
                value={formData.WebsocketUrl}
                onChange={handleChange}
                className={`${inputBaseClass} ${
                  errors.WebsocketUrl ? 'border-red-500' : ''
                }`}
                placeholder={DEFAULT_WS_URL}
              />
              {errors.WebsocketUrl && (
                <p className="mt-1 text-sm text-red-600">{errors.WebsocketUrl}</p>
              )}
            </div>

            <div>
              <label htmlFor="StatusCallback" className="block text-sm font-medium text-gray-700">
                Status Callback (Optional)
              </label>
              <input
                type="text"
                id="StatusCallback"
                name="StatusCallback"
                value={formData.StatusCallback}
                onChange={handleChange}
                className={`${inputBaseClass} ${
                  errors.StatusCallback ? 'border-red-500' : ''
                }`}
                placeholder="https://example.com/callback"
              />
            </div>

            <div className="border-t border-dashed border-gray-200 pt-4 space-y-4">
              <div className="flex items-center justify-between">
                <h3 className="text-sm font-semibold text-gray-900">Custom Fields</h3>
                <button
                  type="button"
                  onClick={addCustomField}
                  className="inline-flex items-center px-3 py-1.5 text-sm font-medium rounded-lg border border-gray-200 text-gray-700 hover:bg-gray-50"
                >
                  + Add Field
                </button>
              </div>
              <div className="space-y-3">
                {customFields.map((field, index) => (
                  <div key={`${field.key}-${index}`} className="grid grid-cols-1 gap-3 md:grid-cols-2">
                    <input
                      type="text"
                      value={field.key}
                      onChange={(e) => updateCustomField(index, 'key', e.target.value)}
                      className={keyInputClass}
                      placeholder="Field key"
                    />
                    <div className="flex gap-2">
                      <input
                        type="text"
                        value={field.value}
                        onChange={(e) => updateCustomField(index, 'value', e.target.value)}
                        className={valueInputClass}
                        placeholder="Field value"
                      />
                      {customFields.length > 1 && (
                        <button
                          type="button"
                          onClick={() => removeCustomField(index)}
                          className="px-3 rounded-md border border-gray-200 text-gray-500 hover:text-red-600 hover:border-red-200"
                        >
                          Remove
                        </button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>

        <div className="flex flex-wrap justify-end gap-3 pt-4 border-t border-gray-200">
          <button
            type="button"
            onClick={() => {
              setFormData({
                From: '',
                To: [],
                WebsocketUrl: '',
                StatusCallback: '',
              });
              setPhoneNumbers('');
              setSelectedBotId('');
              setCustomFields([
                { key: 'platform_agent_id', value: '' },
                { key: 'public_key', value: '' },
              ]);
            }}
            className="px-4 py-2 border border-gray-300 rounded-lg text-gray-700 hover:bg-gray-50"
          >
            Clear
          </button>
          <button
            type="submit"
            disabled={loading}
            className="px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:opacity-50 disabled:cursor-not-allowed flex items-center"
          >
            {loading ? (
              <>
                <LoadingSpinner size="sm" className="mr-2" />
                Initiating...
              </>
            ) : (
              `Initiate ${formData.To.length || 0} Calls`
            )}
          </button>
        </div>
      </form>
    </div>
  );
};

export default BulkCallForm;
