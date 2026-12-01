import { useEffect, useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { DEFAULT_WS_URL } from '../../utils/constants';
import { appendBotIdToWsUrl } from '../../utils/wsUrl';
import { validatePhoneNumber, validateRequired, validateWebSocketURL, validateURL } from '../../utils/validators';
import {
  emptyVariableValues,
  getBotDynamicVariables,
  missingRequiredVariables,
  packDynamicVariableValues,
} from '../../utils/dynamicVariables';
import { collectOutboundCallerIds } from '../../utils/outboundCallerIds';
import { listTrunks } from '../../services/trunkService';
import LoadingSpinner from '../common/LoadingSpinner';

const SingleCallForm = ({
  onSubmit,
  loading = false,
  bots = [],
  botsLoading = false,
  initialBotId = '',
  lockBotSelection = false,
}) => {
  const inputBaseClass =
    'mt-2 block w-full rounded-xl border border-blue-100 bg-white px-3 py-2.5 text-sm text-gray-900 shadow-sm outline-none transition hover:border-blue-200 focus:border-blue-400 focus:ring-1 focus:ring-blue-100';
  const keyInputClass =
    'rounded-xl border border-blue-100 bg-white px-3 py-2 text-sm text-gray-900 shadow-sm outline-none transition hover:border-blue-200 focus:border-blue-400 focus:ring-1 focus:ring-blue-100';
  const valueInputClass =
    'flex-1 rounded-xl border border-blue-100 bg-white px-3 py-2 text-sm text-gray-900 shadow-sm outline-none transition hover:border-blue-200 focus:border-blue-400 focus:ring-1 focus:ring-blue-100';

  const fallbackFrom = import.meta.env.VITE_DEFAULT_FROM || '';
  const [formData, setFormData] = useState({
    From: '',
    To: '',
    WebsocketUrl: '',
    StatusCallback: '',
  });
  const [selectedBotId, setSelectedBotId] = useState(initialBotId);
  const [customFields, setCustomFields] = useState([
    { key: 'platform_agent_id', value: '' },
    { key: 'public_key', value: '' },
  ]);
  const [variableValues, setVariableValues] = useState({});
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

    if (!validateRequired(selectedBotId)) {
      newErrors.bot_id = 'Please select a bot';
    }

    if (formData.WebsocketUrl && !validateWebSocketURL(formData.WebsocketUrl)) {
      newErrors.WebsocketUrl = 'Invalid WebSocket URL format';
    }

    if (formData.StatusCallback && !validateURL(formData.StatusCallback)) {
      newErrors.StatusCallback = 'Invalid URL format';
    }

    const missing = missingRequiredVariables(dynamicVariables, variableValues);
    if (missing.length) {
      newErrors.dynamic_variables = `Missing required: ${missing.join(', ')}`;
      missing.forEach((name) => {
        newErrors[`var_${name}`] = 'Required';
      });
    }

    setErrors(newErrors);
    return Object.keys(newErrors).length === 0;
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    if (!validate()) {
      return;
    }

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

    const defaultWsUrl = DEFAULT_WS_URL;
    const defaultStatusCallback = import.meta.env.VITE_DEFAULT_STATUS_CALLBACK || '';
    const baseWsUrl = formData.WebsocketUrl || defaultWsUrl;
    const websocketUrl = appendBotIdToWsUrl(baseWsUrl, selectedBotId);
    const statusCallback = formData.StatusCallback || defaultStatusCallback || null;

    onSubmit({
      From: formData.From,
      To: formData.To,
      WebsocketUrl: websocketUrl,
      StatusCallback: statusCallback,
      custom_field: Object.keys(customPayload).length > 0 ? customPayload : null,
    });
  };

  return (
    <div className="rounded-2xl border border-gray-200 bg-white shadow-sm overflow-hidden min-h-[640px] flex flex-col">
      <div className="px-6 py-5 border-b border-gray-200 bg-white">
        <h3 className="text-lg font-semibold text-gray-900">Call Details</h3>
        <p className="mt-1 text-sm text-gray-500">
          Provide the destination, caller ID, and WebSocket details to start a call.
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
              onChange={handleChange}
              className={`${inputBaseClass} ${
                errors.To ? 'border-red-500' : ''
              }`}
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
              onChange={handleChange}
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
          <label htmlFor="bot_id" className="block text-sm font-medium text-gray-700">
            {lockBotSelection ? 'Agent' : 'Select Bot'} <span className="text-red-500">*</span>
          </label>
          {lockBotSelection ? (
            <>
              <input
                type="text"
                id="bot_id"
                value={
                  bots.find((b) => String(b.bot_id) === String(selectedBotId))?.bot_name ||
                  `Agent ${selectedBotId}`
                }
                disabled
                className={`${inputBaseClass} bg-gray-50 text-gray-700 cursor-not-allowed`}
              />
              <p className="mt-1 text-xs text-gray-500">
                WebSocket: {appendBotIdToWsUrl(DEFAULT_WS_URL, selectedBotId)}
              </p>
            </>
          ) : (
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
          )}
          {errors.bot_id && <p className="mt-1 text-sm text-red-600">{errors.bot_id}</p>}
        </div>

        {dynamicVariables.length > 0 && (
          <div className="rounded-xl border border-blue-100 bg-blue-50/40 p-4 space-y-4">
            <div>
              <h4 className="text-sm font-semibold text-gray-900">Dynamic Variables</h4>
              <p className="text-sm text-gray-500">
                Values for this call only. Used to personalize the bot prompt.
              </p>
            </div>
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              {dynamicVariables.map((variable) => (
                <div key={variable.name}>
                  <label className="block text-sm font-medium text-gray-700">
                    {variable.display_name || variable.name}
                    {variable.required ? <span className="text-red-500"> *</span> : null}
                  </label>
                  {variable.description ? (
                    <p className="mt-0.5 text-xs text-gray-500">{variable.description}</p>
                  ) : null}
                  <input
                    type="text"
                    value={variableValues[variable.name] ?? ''}
                    onChange={(e) => {
                      setVariableValues((prev) => ({ ...prev, [variable.name]: e.target.value }));
                      if (errors[`var_${variable.name}`] || errors.dynamic_variables) {
                        setErrors((prev) => {
                          const next = { ...prev };
                          delete next[`var_${variable.name}`];
                          delete next.dynamic_variables;
                          return next;
                        });
                      }
                    }}
                    className={`${inputBaseClass} ${errors[`var_${variable.name}`] ? 'border-red-500' : ''}`}
                    placeholder={variable.name}
                  />
                  {errors[`var_${variable.name}`] && (
                    <p className="mt-1 text-sm text-red-600">{errors[`var_${variable.name}`]}</p>
                  )}
                </div>
              ))}
            </div>
            {errors.dynamic_variables && (
              <p className="text-sm text-red-600">{errors.dynamic_variables}</p>
            )}
          </div>
        )}

        <div className="grid grid-cols-1 gap-6 md:grid-cols-2">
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
              Status Callback URL (Optional)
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
              placeholder={import.meta.env.VITE_DEFAULT_STATUS_CALLBACK || 'https://example.com/callback'}
            />
            {errors.StatusCallback && (
              <p className="mt-1 text-sm text-red-600">{errors.StatusCallback}</p>
            )}
          </div>
        </div>

        <div className="border-t border-dashed border-gray-200 pt-6 space-y-4">
          <div className="flex items-center justify-between">
            <div>
              <h4 className="text-sm font-semibold text-gray-900">Custom Fields</h4>
              <p className="text-sm text-gray-500">Add extra metadata for the call payload.</p>
            </div>
            <button
              type="button"
              onClick={addCustomField}
              className="text-sm font-medium text-blue-600 hover:text-blue-700"
            >
              + Add field
            </button>
          </div>
          <div className="space-y-3">
            {customFields.map((field, index) => (
              <div key={index} className="flex flex-col gap-2 sm:flex-row sm:items-center">
                <input
                  type="text"
                  value={field.key}
                  onChange={(e) => updateCustomField(index, 'key', e.target.value)}
                  placeholder="Key"
                  className={keyInputClass}
                />
                <input
                  type="text"
                  value={field.value}
                  onChange={(e) => updateCustomField(index, 'value', e.target.value)}
                  placeholder="Value"
                  className={valueInputClass}
                />
                <button
                  type="button"
                  onClick={() => removeCustomField(index)}
                  className="text-sm text-red-600 hover:text-red-700"
                >
                  Remove
                </button>
              </div>
            ))}
          </div>
        </div>

        <div className="flex justify-end pt-2">
          <button
            type="submit"
            disabled={loading}
            className="inline-flex items-center justify-center rounded-xl bg-blue-600 px-5 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {loading ? <LoadingSpinner size="sm" /> : 'Start Call'}
          </button>
        </div>
      </form>
    </div>
  );
};

export default SingleCallForm;
