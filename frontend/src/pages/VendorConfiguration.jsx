import { useEffect, useMemo, useState } from 'react';
import { createPortal } from 'react-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import toast from 'react-hot-toast';
import {
  listVendors,
  createVendor,
  updateVendor,
  deleteVendor,
  resolveVendorWebsocket,
} from '../services/vendorService';
import LoadingSpinner from '../components/common/LoadingSpinner';
import StatusBadge from '../components/common/StatusBadge';
import VendorWsTalkPanel from '../components/vendors/VendorWsTalkPanel';

const DEFAULT_LIMIT = 100;

const statusOptions = [
  { value: 'active', label: 'Active' },
  { value: 'inactive', label: 'Inactive' },
];

const urlTypeOptions = [
  { value: 'direct', label: 'Direct WebSocket URL' },
  { value: 'dynamic', label: 'Dynamic API URL' },
];

const apiMethodOptions = [
  { value: 'GET', label: 'GET' },
  { value: 'POST', label: 'POST' },
];

const callEndApiMethodOptions = [
  { value: 'GET', label: 'GET' },
  { value: 'POST', label: 'POST' },
  { value: 'PUT', label: 'PUT' },
];

const emptyParamRow = () => ({
  key: '',
  value: '',
  location: 'query',
  value_type: 'static',
  resolve_api_url: '',
  resolve_api_method: 'GET',
  resolve_value_key: '',
});

const CUSTOMER_NUMBER_PARAM = 'convox_called_id';
const COUNTRY_PARAM = 'convox_country_code';

const paramKey = (row) => String(row?.key || '').trim().toLowerCase();

const hasParamKey = (rows, key) => rows.some((row) => paramKey(row) === key);

const contextParamLocation = (form) =>
  form?.url_type === 'dynamic' && String(form?.resolve_api_method || 'GET').toUpperCase() === 'POST'
    ? 'body'
    : 'query';

const callContextParamRow = (key, value, location) => ({
  ...emptyParamRow(),
  key,
  value,
  location,
  value_type: 'static',
});

const syncCallContextParams = (rows, { customerNumber, country, location }) => {
  let next = (rows || []).filter((row) => {
    const key = paramKey(row);
    if (!customerNumber && key === CUSTOMER_NUMBER_PARAM) return false;
    if (!country && key === COUNTRY_PARAM) return false;
    return true;
  });
  if (customerNumber && !hasParamKey(next, CUSTOMER_NUMBER_PARAM)) {
    next = [...next, callContextParamRow(CUSTOMER_NUMBER_PARAM, '{{convox_called_id}}', location)];
  }
  if (country && !hasParamKey(next, COUNTRY_PARAM)) {
    next = [...next, callContextParamRow(COUNTRY_PARAM, '{{convox_country_code}}', location)];
  }
  const meaningful = next.filter((row) => row.key || row.value || row.resolve_api_url);
  return meaningful.length ? next : [emptyParamRow()];
};

const paramLocationOptions = [
  { value: 'query', label: 'Param' },
  { value: 'header', label: 'Header' },
  { value: 'body', label: 'Body' },
];

const CALL_END_TEMPLATE_HINT =
  'Templates: {{call_sid}}, {{from}}, {{to}}, {{status}}, {{duration}}, {{vendor_id}}, {{account_sid}}';

const TRANSFER_NOTIFY_TEMPLATE_HINT =
  'Templates: {{call_sid}}, {{from}}, {{to}}, {{transfer_to}}, {{mode}}, {{reason}}, {{mediantip}}, {{vendor_id}}, {{tenant_id}}';


const normalizeLocation = (location) => {
  const value = String(location || 'query').trim().toLowerCase();
  if (value === 'header') return 'header';
  if (value === 'body') return 'body';
  return 'query';
};

const formatHeaderValue = (key, value) => {
  if (String(key || '').trim().toLowerCase() !== 'authorization') return value;
  const trimmed = String(value || '').trim();
  if (!trimmed || trimmed.toLowerCase().startsWith('bearer ')) return trimmed;
  return `Bearer ${trimmed}`;
};

const getParamDisplayValue = (row) => {
  if (row.value_type === 'auto') {
    return '<auto: new id each call>';
  }
  if (row.value_type === 'dynamic') {
    const fallback = String(row.value || '').trim();
    const apiHint = `<from API: ${row.resolve_api_url || 'not set'}>`;
    return fallback ? `${apiHint} (fallback: ${fallback})` : apiHint;
  }
  return String(row.value || '').trim();
};

const appendQueryToUrl = (baseUrl, queryParams) => {
  const trimmed = String(baseUrl || '').trim();
  if (!trimmed || !queryParams || !Object.keys(queryParams).length) return trimmed;
  const separator = trimmed.includes('?') ? '&' : '?';
  const query = new URLSearchParams(queryParams).toString();
  return `${trimmed}${separator}${query}`;
};

const buildConnectionPreview = (form) => {
  const params = rowsToParams(form.mandatory_params);
  const baseUrl =
    form.url_type === 'direct'
      ? String(form.websocket_url || '').trim()
      : String(form.resolve_api_url || '').trim();

  const lines = [];
  const queryParams = {};
  const headerParams = {};
  const bodyParams = {};

  if (form.url_type === 'dynamic') {
    lines.push(`Resolve Method: ${form.resolve_api_method || 'GET'}`);
    lines.push(`Resolve API URL: ${baseUrl || '(not set)'}`);
  } else {
    lines.push(`Base WebSocket URL: ${baseUrl || '(not set)'}`);
  }

  if (params.length) {
    lines.push('');
    lines.push('Configured Parameters (in order):');
    params.forEach((row, index) => {
      const location = normalizeLocation(row.location);
      const label = location === 'query' ? 'Param' : location === 'header' ? 'Header' : 'Body';
      const displayValue = getParamDisplayValue(row);
      lines.push(`  ${index + 1}. [${label}] ${row.key} = ${displayValue}`);

      // For preview: static value, or dynamic fallback if provided
      const previewValue =
        row.value_type === 'auto'
          ? '<auto>'
          : row.value_type === 'dynamic'
            ? String(row.value || '').trim() || displayValue
            : String(row.value || '').trim();
      if (location === 'query') queryParams[row.key] = previewValue;
      else if (location === 'header') headerParams[row.key] = formatHeaderValue(row.key, previewValue);
      else bodyParams[row.key] = previewValue;
    });
  }

  const staticQuery = Object.fromEntries(
    Object.entries(queryParams).filter(([, value]) => !String(value).startsWith('<from API:') && value !== '<auto>')
  );
  const pathKeys = new Set(
    [...String(baseUrl).matchAll(/\{\{\s*([a-zA-Z0-9_]+)\s*\}\}/g)].map((match) => match[1].toLowerCase())
  );
  const replacements = {};
  params.forEach((row) => {
    const key = String(row.key || '').trim().toLowerCase();
    if (!key || !pathKeys.has(key)) return;
    replacements[key] =
      row.value_type === 'auto' ? '<auto>' : String(row.value || '').trim() || `{{${key}}}`;
  });
  const templatedUrl = String(baseUrl).replace(/\{\{\s*([a-zA-Z0-9_]+)\s*\}\}/g, (token, key) => {
    const resolved = replacements[String(key).toLowerCase()];
    return resolved || token;
  });
  const queryForUrl = Object.fromEntries(
    Object.entries(staticQuery).filter(([key]) => !pathKeys.has(String(key).toLowerCase()))
  );
  const finalUrl = appendQueryToUrl(templatedUrl, queryForUrl);

  lines.push('');
  lines.push('--- Final Connection Preview ---');

  if (form.url_type === 'dynamic') {
    lines.push(`Resolved WebSocket URL: ${finalUrl || '(set resolve API and params first)'}`);
  } else {
    lines.push(`URL: ${finalUrl || '(set WebSocket URL and params first)'}`);
  }

  const staticHeaders = Object.fromEntries(
    Object.entries(headerParams).filter(([, value]) => !String(value).startsWith('<from API:'))
  );
  if (Object.keys(staticHeaders).length) {
    lines.push('');
    lines.push('Headers:');
    Object.entries(staticHeaders).forEach(([key, value]) => {
      lines.push(`  ${key}: ${key.toLowerCase() === 'authorization' ? '***' : value}`);
    });
  }

  const staticBody = Object.fromEntries(
    Object.entries(bodyParams).filter(([, value]) => !String(value).startsWith('<from API:'))
  );
  if (Object.keys(staticBody).length) {
    lines.push('');
    lines.push('Body:');
    lines.push(JSON.stringify(staticBody, null, 2));
  }

  if (!params.length && !baseUrl) {
    return 'Configure the vendor URL and parameters to see the connection preview.';
  }

  return lines.join('\n');
};

const paramValueTypeOptions = [
  { value: 'static', label: 'Static Value' },
  { value: 'auto', label: 'Auto Generate' },
  { value: 'dynamic', label: 'Dynamic API' },
];

const normalizeParamKey = (key) => {
  const raw = String(key || '').trim();
  const match = raw.match(/^\{\{\s*([A-Za-z0-9_]+)\s*\}\}$/);
  return match ? match[1] : raw;
};

const normalizeValueType = (value) => {
  const raw = String(value || 'static').trim().toLowerCase();
  if (raw === 'dynamic' || raw === 'auto') return raw;
  return 'static';
};

const paramsToRows = (params) => {
  if (!params) return [emptyParamRow()];
  if (Array.isArray(params)) {
    const rows = params
      .map((item) => ({
        key: normalizeParamKey(item?.key),
        value: String(item?.value || '').trim(),
        location: normalizeLocation(item?.location),
        value_type: normalizeValueType(item?.value_type),
        resolve_api_url: String(item?.resolve_api_url || '').trim(),
        resolve_api_method: String(item?.resolve_api_method || 'GET').trim().toUpperCase() === 'POST' ? 'POST' : 'GET',
        resolve_value_key: String(item?.resolve_value_key || '').trim(),
      }))
      .filter((item) => item.key || item.value || item.resolve_api_url);
    return rows.length ? rows : [emptyParamRow()];
  }
  if (typeof params === 'object') {
    const rows = Object.entries(params).map(([key, value]) => ({
      key,
      value: String(value ?? ''),
      location: 'query',
      value_type: 'static',
      resolve_api_url: '',
      resolve_api_method: 'GET',
      resolve_value_key: '',
    }));
    return rows.length ? rows : [emptyParamRow()];
  }
  return [emptyParamRow()];
};

const rowsToParams = (rows) =>
  rows
    .map((row) => ({
      key: normalizeParamKey(row.key),
      value: String(row.value || '').trim(),
      location: normalizeLocation(row.location),
      value_type: normalizeValueType(row.value_type),
      resolve_api_url: String(row.resolve_api_url || '').trim(),
      resolve_api_method: String(row.resolve_api_method || 'GET').trim().toUpperCase() === 'POST' ? 'POST' : 'GET',
      resolve_value_key: String(row.resolve_value_key || '').trim(),
    }))
    .filter((row) => {
      if (!row.key) return false;
      if (row.value_type === 'auto') return true;
      if (row.value_type === 'dynamic') return Boolean(row.resolve_api_url);
      return Boolean(row.value);
    });

const defaultForm = () => ({
  vendor_name: '',
  url_type: 'direct',
  websocket_url: '',
  resolve_api_url: '',
  resolve_api_method: 'GET',
  callback_url: '',
  callback_enabled: false,
  call_end_api_enabled: false,
  call_end_api_url: '',
  call_end_api_method: 'POST',
  call_end_api_timeout_ms: 10000,
  call_end_api_params: [emptyParamRow()],
  transfer_notify_api_enabled: false,
  transfer_notify_api_url: '',
  transfer_notify_api_method: 'POST',
  transfer_notify_api_timeout_ms: 10000,
  transfer_notify_api_params: [emptyParamRow()],
  ws_failover_enabled: false,
  ws_failover_transfer_to: '',
  ws_failover_mode: 'cold',
  ws_failover_mediantip: '',
  ws_failover_on: 'both',
  status: 'active',
  mandatory_params: [emptyParamRow()],
  customer_number_enabled: false,
  country_enabled: false,
});

const VendorConfiguration = () => {
  const [filters, setFilters] = useState({ status: '' });
  const [showForm, setShowForm] = useState(false);
  const [page, setPage] = useState(1);
  const [pageInput, setPageInput] = useState('1');
  const [pageSize, setPageSize] = useState(10);
  const [searchTerm, setSearchTerm] = useState('');
  const [form, setForm] = useState(defaultForm());
  const [resolvedPreview, setResolvedPreview] = useState('');
  const [resolvingPreview, setResolvingPreview] = useState(false);

  const [editing, setEditing] = useState(null);
  const [deleteTarget, setDeleteTarget] = useState(null);
  const queryClient = useQueryClient();

  const { data, isLoading } = useQuery({
    queryKey: ['vendors', filters],
    queryFn: () =>
      listVendors({
        limit: DEFAULT_LIMIT,
        ...(filters.status ? { status: filters.status } : {}),
      }),
    keepPreviousData: true,
  });

  const createMutation = useMutation({
    mutationFn: (payload) => createVendor(payload),
    onSuccess: () => {
      toast.success('Vendor configuration created');
      queryClient.invalidateQueries({ queryKey: ['vendors'] });
      resetForm();
    },
    onError: (err) => toast.error(err?.message || 'Vendor creation failed'),
  });

  const updateMutation = useMutation({
    mutationFn: ({ vendor_id, payload }) => updateVendor(vendor_id, payload),
    onSuccess: () => {
      toast.success('Vendor configuration updated');
      queryClient.invalidateQueries({ queryKey: ['vendors'] });
      setEditing(null);
      resetForm();
    },
    onError: (err) => toast.error(err?.message || 'Vendor update failed'),
  });

  const deleteMutation = useMutation({
    mutationFn: (vendorId) => deleteVendor(vendorId),
    onSuccess: () => {
      toast.success('Vendor configuration deleted');
      setDeleteTarget(null);
      queryClient.invalidateQueries({ queryKey: ['vendors'] });
    },
    onError: (err) => toast.error(err?.message || 'Delete failed'),
  });

  const rows = data?.vendors || [];
  const filteredRows = useMemo(() => {
    const term = searchTerm.trim().toLowerCase();
    if (!term) return rows;
    return rows.filter((row) => {
      const haystack = [
        row?.vendor_id,
        row?.vendor_name,
        row?.url_type,
        row?.websocket_url,
        row?.resolve_api_url,
        row?.callback_url,
        row?.status,
      ]
        .map((value) => String(value ?? '').toLowerCase())
        .join(' ');
      return haystack.includes(term);
    });
  }, [rows, searchTerm]);

  const totalPages = Math.max(1, Math.ceil(filteredRows.length / pageSize));
  const safePage = Math.min(page, totalPages);
  const startIndex = (safePage - 1) * pageSize;
  const paginatedRows = useMemo(
    () => filteredRows.slice(startIndex, startIndex + pageSize),
    [filteredRows, startIndex, pageSize]
  );
  const showingFrom = filteredRows.length === 0 ? 0 : startIndex + 1;
  const showingTo = Math.min(startIndex + pageSize, filteredRows.length);

  useEffect(() => {
    if (page > totalPages) {
      setPage(totalPages);
      setPageInput(String(totalPages));
    }
  }, [page, totalPages]);

  const connectionPreview = useMemo(() => buildConnectionPreview(form), [form]);

  function resetForm() {
    setForm(defaultForm());
    setResolvedPreview('');
    setShowForm(false);
  }

  const buildPayload = () => {
    const call_end_api_params = rowsToParams(form.call_end_api_params);
    const transfer_notify_api_params = rowsToParams(form.transfer_notify_api_params);
    return {
      vendor_name: form.vendor_name.trim(),
      callback_url: form.callback_url.trim(),
      callback_enabled: Boolean(form.callback_enabled),
      call_end_api_enabled: Boolean(form.call_end_api_enabled),
      call_end_api_url: form.call_end_api_url.trim(),
      call_end_api_method: form.call_end_api_method || 'POST',
      call_end_api_timeout_ms: Number(form.call_end_api_timeout_ms) || 10000,
      call_end_api_params,
      transfer_notify_api_enabled: Boolean(form.transfer_notify_api_enabled),
      transfer_notify_api_url: form.transfer_notify_api_url.trim(),
      transfer_notify_api_method: form.transfer_notify_api_method || 'POST',
      transfer_notify_api_timeout_ms: Number(form.transfer_notify_api_timeout_ms) || 10000,
      transfer_notify_api_params,
      ws_failover_enabled: Boolean(form.ws_failover_enabled),
      ws_failover_transfer_to: form.ws_failover_transfer_to.trim(),
      ws_failover_mode: form.ws_failover_mode || 'cold',
      ws_failover_mediantip: form.ws_failover_mediantip.trim(),
      ws_failover_on: form.ws_failover_on || 'both',
      status: form.status,
      url_type: form.url_type,
      websocket_url: form.url_type === 'direct' ? form.websocket_url.trim() : '',
      resolve_api_url: form.url_type === 'dynamic' ? form.resolve_api_url.trim() : '',
      resolve_api_method: form.resolve_api_method,
      mandatory_params: rowsToParams(
        syncCallContextParams(form.mandatory_params, {
          customerNumber: Boolean(form.customer_number_enabled),
          country: Boolean(form.country_enabled),
          location: contextParamLocation(form),
        })
      ),
    };
  };

  const handleSubmit = (event) => {
    event.preventDefault();
    const payload = buildPayload();
    if (editing) {
      updateMutation.mutate({ vendor_id: editing.vendor_id, payload });
    } else {
      createMutation.mutate(payload);
    }
  };

  const handleTestResolve = async () => {
    if (!editing?.vendor_id) {
      toast.error('Save the vendor first, then test resolve');
      return;
    }
    setResolvingPreview(true);
    try {
      const result = await resolveVendorWebsocket(editing.vendor_id, {
        From: '+911234567890',
        To: '+919876543210',
      });
      setResolvedPreview(result?.connection_preview || result?.websocket_url || '');
      toast.success('WebSocket connection preview resolved');
    } catch (err) {
      toast.error(err?.message || 'Failed to resolve WebSocket URL');
    } finally {
      setResolvingPreview(false);
    }
  };

  const updateParam = (index, field, value) => {
    setForm((prev) => ({
      ...prev,
      mandatory_params: prev.mandatory_params.map((row, idx) =>
        idx === index ? { ...row, [field]: value } : row
      ),
    }));
  };

  const addParam = () => {
    setForm((prev) => ({
      ...prev,
      mandatory_params: [...prev.mandatory_params, emptyParamRow()],
    }));
  };

  const removeParam = (index) => {
    setForm((prev) => ({
      ...prev,
      mandatory_params:
        prev.mandatory_params.length > 1
          ? prev.mandatory_params.filter((_, idx) => idx !== index)
          : [emptyParamRow()],
    }));
  };

  const updateCallEndParam = (index, field, value) => {
    setForm((prev) => ({
      ...prev,
      call_end_api_params: prev.call_end_api_params.map((row, idx) =>
        idx === index ? { ...row, [field]: value } : row
      ),
    }));
  };

  const addCallEndParam = () => {
    setForm((prev) => ({
      ...prev,
      call_end_api_params: [...prev.call_end_api_params, emptyParamRow()],
    }));
  };

  const removeCallEndParam = (index) => {
    setForm((prev) => ({
      ...prev,
      call_end_api_params:
        prev.call_end_api_params.length > 1
          ? prev.call_end_api_params.filter((_, idx) => idx !== index)
          : [emptyParamRow()],
    }));
  };

  const updateTransferNotifyParam = (index, field, value) => {
    setForm((prev) => ({
      ...prev,
      transfer_notify_api_params: prev.transfer_notify_api_params.map((row, idx) =>
        idx === index ? { ...row, [field]: value } : row
      ),
    }));
  };

  const addTransferNotifyParam = () => {
    setForm((prev) => ({
      ...prev,
      transfer_notify_api_params: [...prev.transfer_notify_api_params, emptyParamRow()],
    }));
  };

  const removeTransferNotifyParam = (index) => {
    setForm((prev) => ({
      ...prev,
      transfer_notify_api_params:
        prev.transfer_notify_api_params.length > 1
          ? prev.transfer_notify_api_params.filter((_, idx) => idx !== index)
          : [emptyParamRow()],
    }));
  };

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between gap-3">
        <div>
          <h2 className="app-page-title">Vendor Configuration</h2>
          <p className="app-page-subtitle">
            Configure direct or dynamic WebSocket URLs and mandatory vendor parameters per tenant.
          </p>
        </div>
        <button
          type="button"
          onClick={() => {
            setEditing(null);
            resetForm();
            setShowForm(true);
          }}
          className="app-btn-primary"
        >
          + Add Vendor
        </button>
      </div>

      <div className="rounded-xl border border-blue-200 bg-white p-4 shadow">
        <div className="mb-3 flex flex-col gap-2 rounded-xl border border-gray-200 px-3 py-2 sm:flex-row sm:items-center sm:justify-between">
          <div className="text-xs text-gray-600">
            Showing {showingFrom}-{showingTo} of {filteredRows.length} vendors
          </div>
          <div className="flex flex-wrap items-center gap-2 text-xs text-gray-500">
            <select
              className="rounded border border-gray-300 px-2 py-1.5 text-xs"
              value={filters.status}
              onChange={(e) => {
                setFilters((prev) => ({ ...prev, status: e.target.value }));
                setPage(1);
                setPageInput('1');
              }}
            >
              <option value="">All statuses</option>
              {statusOptions.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
            <input
              type="text"
              value={searchTerm}
              onChange={(e) => {
                setSearchTerm(e.target.value);
                setPage(1);
                setPageInput('1');
              }}
              placeholder="Search by name or URL..."
              className="w-full rounded-md border border-gray-300 bg-white px-2.5 py-1.5 text-xs text-gray-700 focus:border-blue-500 focus:ring-1 focus:ring-blue-200 sm:w-64"
            />
          </div>
        </div>

        <div className="overflow-x-auto rounded-xl border border-gray-200 shadow-sm">
          <table className="app-table">
            <thead className="bg-white">
              <tr>
                <th>ID</th>
                <th>Vendor</th>
                <th>Type</th>
                <th>Endpoint</th>
                <th>Callback</th>
                <th>Call End API</th>
                <th>Transfer Notify</th>
                <th>WS Failover</th>
                <th>Status</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100 bg-white">
              {isLoading ? (
                <tr>
                  <td colSpan={10} className="px-3 py-6 text-center">
                    <LoadingSpinner />
                  </td>
                </tr>
              ) : filteredRows.length === 0 ? (
                <tr>
                  <td colSpan={10} className="px-3 py-6 text-center text-xs text-gray-500">
                    No vendor configurations found
                  </td>
                </tr>
              ) : (
                paginatedRows.map((row) => (
                  <tr key={row.vendor_id} className="text-[11px] leading-snug text-gray-700 hover:bg-slate-50">
                    <td className="px-3 py-1 font-semibold text-gray-900">{row.vendor_id}</td>
                    <td className="px-3 py-1 font-semibold text-gray-900">{row.vendor_name}</td>
                    <td className="px-3 py-1 capitalize">{row.url_type || 'direct'}</td>
                    <td
                      className="max-w-[220px] truncate px-3 py-1"
                      title={row.url_type === 'dynamic' ? row.resolve_api_url : row.websocket_url}
                    >
                      {row.url_type === 'dynamic' ? row.resolve_api_url : row.websocket_url}
                    </td>
                    <td className="max-w-[180px] truncate px-3 py-1" title={row.callback_url}>
                      <div className="flex flex-col gap-0.5">
                        <span className="truncate">{row.callback_url || '—'}</span>
                        <span
                          className={`text-[9px] font-semibold uppercase ${
                            row.callback_enabled ? 'text-emerald-600' : 'text-gray-400'
                          }`}
                        >
                          {row.callback_enabled ? 'Enabled' : 'Disabled'}
                        </span>
                      </div>
                    </td>
                    <td className="max-w-[180px] truncate px-3 py-1" title={row.call_end_api_url}>
                      <div className="flex flex-col gap-0.5">
                        <span className="truncate">{row.call_end_api_url || '—'}</span>
                        <span
                          className={`text-[9px] font-semibold uppercase ${
                            row.call_end_api_enabled ? 'text-emerald-600' : 'text-gray-400'
                          }`}
                        >
                          {row.call_end_api_enabled ? 'Enabled' : 'Disabled'}
                        </span>
                      </div>
                    </td>
                    <td className="max-w-[180px] truncate px-3 py-1" title={row.transfer_notify_api_url}>
                      <div className="flex flex-col gap-0.5">
                        <span className="truncate">{row.transfer_notify_api_url || '—'}</span>
                        <span
                          className={`text-[9px] font-semibold uppercase ${
                            row.transfer_notify_api_enabled ? 'text-emerald-600' : 'text-gray-400'
                          }`}
                        >
                          {row.transfer_notify_api_enabled ? 'Enabled' : 'Disabled'}
                        </span>
                      </div>
                    </td>
                    <td className="max-w-[160px] truncate px-3 py-1" title={row.ws_failover_transfer_to}>
                      <div className="flex flex-col gap-0.5">
                        <span className="truncate">{row.ws_failover_transfer_to || '—'}</span>
                        <span
                          className={`text-[9px] font-semibold uppercase ${
                            row.ws_failover_enabled ? 'text-emerald-600' : 'text-gray-400'
                          }`}
                        >
                          {row.ws_failover_enabled ? 'Enabled' : 'Disabled'}
                        </span>
                      </div>
                    </td>
                    <td className="px-3 py-1 capitalize">
                      <StatusBadge status={row.status || 'inactive'} />
                    </td>
                    <td className="px-3 py-1">
                      <div className="flex gap-1.5">
                        <button
                          type="button"
                          onClick={() => {
                            setEditing(row);
                            setForm({
                              vendor_name: row.vendor_name || '',
                              url_type: row.url_type || 'direct',
                              websocket_url: row.websocket_url || '',
                              resolve_api_url: row.resolve_api_url || '',
                              resolve_api_method: row.resolve_api_method || 'GET',
                              callback_url: row.callback_url || '',
                              callback_enabled: Boolean(row.callback_enabled),
                              call_end_api_enabled: Boolean(row.call_end_api_enabled),
                              call_end_api_url: row.call_end_api_url || '',
                              call_end_api_method: row.call_end_api_method || 'POST',
                              call_end_api_timeout_ms: row.call_end_api_timeout_ms || 10000,
                              call_end_api_params: paramsToRows(row.call_end_api_params),
                              transfer_notify_api_enabled: Boolean(row.transfer_notify_api_enabled),
                              transfer_notify_api_url: row.transfer_notify_api_url || '',
                              transfer_notify_api_method: row.transfer_notify_api_method || 'POST',
                              transfer_notify_api_timeout_ms:
                                row.transfer_notify_api_timeout_ms || 10000,
                              transfer_notify_api_params: paramsToRows(
                                row.transfer_notify_api_params
                              ),
                              ws_failover_enabled: Boolean(row.ws_failover_enabled),
                              ws_failover_transfer_to: row.ws_failover_transfer_to || '',
                              ws_failover_mode: row.ws_failover_mode || 'cold',
                              ws_failover_mediantip: row.ws_failover_mediantip || '',
                              ws_failover_on: row.ws_failover_on || 'both',
                              status: row.status || 'active',
                              mandatory_params: paramsToRows(row.mandatory_params),
                              customer_number_enabled: hasParamKey(
                                paramsToRows(row.mandatory_params),
                                CUSTOMER_NUMBER_PARAM
                              ),
                              country_enabled: hasParamKey(
                                paramsToRows(row.mandatory_params),
                                COUNTRY_PARAM
                              ),
                            });
                            setResolvedPreview('');
                            setShowForm(true);
                          }}
                          className="rounded-full border border-blue-200 px-2 py-0.5 text-[10px] font-semibold uppercase text-blue-600 hover:bg-blue-50"
                        >
                          Edit
                        </button>
                        <button
                          type="button"
                          onClick={() => setDeleteTarget(row)}
                          className="rounded-full border border-red-200 px-2 py-0.5 text-[10px] font-semibold uppercase text-red-600 hover:bg-red-50"
                        >
                          Delete
                        </button>
                      </div>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        <div className="mt-3 flex flex-wrap items-center justify-end gap-1.5 px-1 text-xs">
          <div className="text-gray-600">
            Page {safePage} of {totalPages}
          </div>
          <button
            type="button"
            onClick={() => {
              const next = Math.max(1, safePage - 1);
              setPage(next);
              setPageInput(String(next));
            }}
            disabled={safePage <= 1}
            className="rounded border border-gray-300 px-2.5 py-1 text-xs text-gray-700 hover:bg-gray-50 disabled:opacity-50"
          >
            Previous
          </button>
          {Array.from({ length: totalPages }, (_, index) => index + 1).map((pageNumber) => (
            <button
              key={pageNumber}
              type="button"
              onClick={() => {
                setPage(pageNumber);
                setPageInput(String(pageNumber));
              }}
              className={`min-w-[1.75rem] rounded border px-1.5 py-1 text-xs ${
                pageNumber === safePage
                  ? 'border-blue-300 bg-blue-100 text-blue-700'
                  : 'border-gray-300 text-gray-700 hover:bg-gray-50'
              }`}
            >
              {pageNumber}
            </button>
          ))}
          <button
            type="button"
            onClick={() => {
              const next = Math.min(totalPages, safePage + 1);
              setPage(next);
              setPageInput(String(next));
            }}
            disabled={safePage >= totalPages}
            className="rounded border border-gray-300 px-2.5 py-1 text-xs text-gray-700 hover:bg-gray-50 disabled:opacity-50"
          >
            Next
          </button>
        </div>
      </div>

      {deleteTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 px-4">
          <div className="w-full max-w-md bg-white rounded-2xl shadow-xl border border-gray-100 p-6">
            <h3 className="text-lg font-semibold text-gray-900">Delete vendor</h3>
            <p className="text-sm text-gray-500 mt-2">
              Delete {deleteTarget.vendor_name}? This cannot be undone.
            </p>
            <div className="mt-6 flex justify-end gap-3">
              <button type="button" onClick={() => setDeleteTarget(null)} className="px-4 py-2 border rounded-full">
                Cancel
              </button>
              <button
                type="button"
                onClick={() => deleteMutation.mutate(deleteTarget.vendor_id)}
                className="px-4 py-2 rounded-full border border-red-200 bg-red-100 text-red-700"
              >
                Delete
              </button>
            </div>
          </div>
        </div>
      )}

      {showForm &&
        createPortal(
          <>
            <div
              className="fixed inset-0 z-[100] bg-black/40"
              onClick={() => {
                setShowForm(false);
                setEditing(null);
                resetForm();
              }}
            />
            <div
              className="fixed z-[101] flex w-[calc(100vw-2.5rem)] max-w-[52rem] flex-col overflow-hidden rounded-2xl border border-gray-100 bg-white shadow-xl"
              style={{
                top: '56%',
                left: '50%',
                transform: 'translate(-50%, -50%)',
                maxHeight: 'min(85vh, calc(100dvh - 7.5rem))',
                height: 'min(85vh, calc(100dvh - 7.5rem))',
              }}
              onClick={(e) => e.stopPropagation()}
            >
              <div className="shrink-0 border-b border-gray-200 bg-white px-4 py-2.5 sm:px-6 sm:py-3">
                <h3 className="text-base font-semibold text-gray-900 sm:text-lg">
                  {editing ? 'Edit Vendor' : 'Add Vendor'}
                </h3>
                <p className="mt-0.5 text-xs text-gray-500 sm:text-sm">
                  Choose direct WebSocket or dynamic API resolution. Add mandatory key-value parameters for this tenant.
                </p>
              </div>
              <form
                onSubmit={handleSubmit}
                className="flex min-h-0 flex-1 flex-col overflow-hidden bg-[#F8FAFC]"
              >
                <div className="min-h-0 flex-1 space-y-5 overflow-y-auto overscroll-contain p-4 sm:p-6">
              <div className="grid grid-cols-1 gap-4 rounded-xl border border-gray-200 bg-white p-5 sm:grid-cols-2">
                <div className="sm:col-span-2">
                  <label className="block text-xs font-semibold text-gray-700">Vendor Name</label>
                  <input
                    className="mt-1 w-full rounded-lg border border-gray-300 px-3 py-2 text-sm"
                    value={form.vendor_name}
                    onChange={(e) => setForm((prev) => ({ ...prev, vendor_name: e.target.value }))}
                    required
                  />
                </div>

                <div>
                  <label className="block text-xs font-semibold text-gray-700">WebSocket URL Type</label>
                  <select
                    className="mt-1 w-full rounded-lg border border-gray-300 px-3 py-2 text-sm"
                    value={form.url_type}
                    onChange={(e) => setForm((prev) => ({ ...prev, url_type: e.target.value }))}
                  >
                    {urlTypeOptions.map((option) => (
                      <option key={option.value} value={option.value}>
                        {option.label}
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label className="block text-xs font-semibold text-gray-700">Status</label>
                  <select
                    className="mt-1 w-full rounded-lg border border-gray-300 px-3 py-2 text-sm"
                    value={form.status}
                    onChange={(e) => setForm((prev) => ({ ...prev, status: e.target.value }))}
                  >
                    {statusOptions.map((option) => (
                      <option key={option.value} value={option.value}>
                        {option.label}
                      </option>
                    ))}
                  </select>
                </div>

                {form.url_type === 'direct' ? (
                  <div className="sm:col-span-2">
                    <label className="block text-xs font-semibold text-gray-700">Direct WebSocket URL</label>
                    <input
                      type="url"
                      className="mt-1 w-full rounded-lg border border-gray-300 px-3 py-2 text-sm"
                      value={form.websocket_url}
                      onChange={(e) => setForm((prev) => ({ ...prev, websocket_url: e.target.value }))}
                      placeholder="wss://vendor.example.com/ws"
                      required
                    />
                  </div>
                ) : (
                  <>
                    <div className="sm:col-span-2">
                      <label className="block text-xs font-semibold text-gray-700">Resolve API URL</label>
                      <input
                        type="url"
                        className="mt-1 w-full rounded-lg border border-gray-300 px-3 py-2 text-sm"
                        value={form.resolve_api_url}
                        onChange={(e) => setForm((prev) => ({ ...prev, resolve_api_url: e.target.value }))}
                        placeholder="https://vendor.example.com/telephony/inbound/..."
                        required
                      />
                      <p className="mt-1 text-xs text-gray-500">
                        API must return JSON with a <code>url</code> field containing the WebSocket URL.
                      </p>
                    </div>
                    <div>
                      <label className="block text-xs font-semibold text-gray-700">API Method</label>
                      <select
                        className="mt-1 w-full rounded-lg border border-gray-300 px-3 py-2 text-sm"
                        value={form.resolve_api_method}
                        onChange={(e) =>
                          setForm((prev) => ({ ...prev, resolve_api_method: e.target.value }))
                        }
                      >
                        {apiMethodOptions.map((option) => (
                          <option key={option.value} value={option.value}>
                            {option.label}
                          </option>
                        ))}
                      </select>
                    </div>
                  </>
                )}

                <div className="sm:col-span-2">
                  <div className="flex items-center justify-between gap-3">
                    <label className="block text-xs font-semibold text-gray-700">
                      Callback URL
                    </label>
                    <label className="inline-flex items-center gap-2 text-xs font-semibold text-gray-700">
                      <input
                        type="checkbox"
                        className="rounded border-gray-300 text-blue-600 focus:ring-blue-500"
                        checked={Boolean(form.callback_enabled)}
                        onChange={(e) =>
                          setForm((prev) => ({
                            ...prev,
                            callback_enabled: e.target.checked,
                          }))
                        }
                      />
                      Enable status callback
                    </label>
                  </div>
                  <input
                    type="url"
                    className="mt-1 w-full rounded-lg border border-gray-300 px-3 py-2 text-sm"
                    value={form.callback_url}
                    onChange={(e) => setForm((prev) => ({ ...prev, callback_url: e.target.value }))}
                    required={Boolean(form.callback_enabled)}
                    placeholder="https://example.com/telephony-callback"
                  />
                  <p className="mt-1 text-xs text-gray-500">
                    When enabled, incoming and outgoing call status events are posted to this URL.
                    When disabled, callbacks are ignored even if a URL is set.
                  </p>
                </div>

                <div className="sm:col-span-2 rounded-xl border border-dashed border-gray-200 bg-slate-50 p-4 space-y-3">
                  <div className="flex items-center justify-between gap-3">
                    <div>
                      <label className="block text-xs font-semibold text-gray-700">
                        Call End API
                      </label>
                      <p className="mt-0.5 text-xs text-gray-500">
                        When the call ends, call this vendor API once with the same call SID used in the start event.
                      </p>
                    </div>
                    <label className="inline-flex items-center gap-2 text-xs font-semibold text-gray-700">
                      <input
                        type="checkbox"
                        className="rounded border-gray-300 text-blue-600 focus:ring-blue-500"
                        checked={Boolean(form.call_end_api_enabled)}
                        onChange={(e) =>
                          setForm((prev) => ({
                            ...prev,
                            call_end_api_enabled: e.target.checked,
                          }))
                        }
                      />
                      Enable call-end API
                    </label>
                  </div>
                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                    <div className="sm:col-span-2">
                      <label className="block text-xs font-semibold text-gray-700">API URL</label>
                      <input
                        type="url"
                        className="mt-1 w-full rounded-lg border border-gray-300 px-3 py-2 text-sm"
                        value={form.call_end_api_url}
                        onChange={(e) =>
                          setForm((prev) => ({ ...prev, call_end_api_url: e.target.value }))
                        }
                        required={Boolean(form.call_end_api_enabled)}
                        placeholder="https://vendor.example.com/api/call-details?call_id={{call_sid}}"
                      />
                    </div>
                    <div>
                      <label className="block text-xs font-semibold text-gray-700">Method</label>
                      <select
                        className="mt-1 w-full rounded-lg border border-gray-300 px-3 py-2 text-sm"
                        value={form.call_end_api_method || 'POST'}
                        onChange={(e) =>
                          setForm((prev) => ({ ...prev, call_end_api_method: e.target.value }))
                        }
                      >
                        {callEndApiMethodOptions.map((option) => (
                          <option key={option.value} value={option.value}>
                            {option.label}
                          </option>
                        ))}
                      </select>
                    </div>
                    <div>
                      <label className="block text-xs font-semibold text-gray-700">
                        Timeout (ms)
                      </label>
                      <input
                        type="number"
                        min={1000}
                        max={60000}
                        className="mt-1 w-full rounded-lg border border-gray-300 px-3 py-2 text-sm"
                        value={form.call_end_api_timeout_ms}
                        onChange={(e) =>
                          setForm((prev) => ({
                            ...prev,
                            call_end_api_timeout_ms: e.target.value,
                          }))
                        }
                      />
                    </div>
                  </div>
                  <p className="text-xs text-gray-500">{CALL_END_TEMPLATE_HINT}</p>

                  <div className="flex items-center justify-between">
                    <h5 className="text-xs font-semibold text-gray-800">
                      Call End Headers / Body / Query
                    </h5>
                    <button
                      type="button"
                      onClick={addCallEndParam}
                      className="px-3 py-1.5 text-xs rounded-lg border border-blue-200 text-blue-700 hover:bg-blue-50"
                    >
                      + Add Parameter
                    </button>
                  </div>
                  {(form.call_end_api_params || []).map((row, index) => (
                    <div
                      key={`call-end-param-${index}`}
                      className="rounded-lg border border-gray-100 bg-white p-3 space-y-2"
                    >
                      <div className="grid grid-cols-1 gap-2 lg:grid-cols-12">
                        <select
                          className="lg:col-span-2 rounded-lg border border-gray-300 px-3 py-2 text-sm"
                          value={row.location || 'query'}
                          onChange={(e) => updateCallEndParam(index, 'location', e.target.value)}
                        >
                          {paramLocationOptions.map((option) => (
                            <option key={option.value} value={option.value}>
                              {option.label}
                            </option>
                          ))}
                        </select>
                        <input
                          className="lg:col-span-3 rounded-lg border border-gray-300 px-3 py-2 text-sm"
                          placeholder={
                            row.location === 'header'
                              ? 'Header (e.g. Authorization)'
                              : row.location === 'body'
                                ? 'Body key (e.g. call_id)'
                                : 'Query key (e.g. call_id)'
                          }
                          value={row.key}
                          onChange={(e) => updateCallEndParam(index, 'key', e.target.value)}
                        />
                        <div className="flex gap-2 lg:col-span-7">
                          <input
                            className="flex-1 rounded-lg border border-gray-300 px-3 py-2 text-sm"
                            placeholder={
                              row.location === 'header'
                                ? 'Bearer token or header value'
                                : '{{call_sid}} or static value'
                            }
                            value={row.value}
                            onChange={(e) => updateCallEndParam(index, 'value', e.target.value)}
                          />
                          <button
                            type="button"
                            onClick={() => removeCallEndParam(index)}
                            className="px-3 rounded-lg border border-gray-200 text-gray-500 hover:text-red-600"
                          >
                            Remove
                          </button>
                        </div>
                      </div>
                    </div>
                  ))}
                </div>

                <div className="sm:col-span-2 rounded-xl border border-dashed border-gray-200 bg-slate-50 p-4 space-y-3">
                  <div className="flex items-center justify-between gap-3">
                    <div>
                      <label className="block text-xs font-semibold text-gray-700">
                        Transfer Notify API
                      </label>
                      <p className="mt-0.5 text-xs text-gray-500">
                        After a successful transfer, this API is called. The vendor WebSocket transfer
                        message is sent as the JSON body field data (including extra keys under
                        _other_keys). Keep Access-Token as a Header. Do not map each transfer field.
                      </p>
                    </div>
                    <label className="inline-flex items-center gap-2 text-xs font-semibold text-gray-700">
                      <input
                        type="checkbox"
                        className="rounded border-gray-300 text-blue-600 focus:ring-blue-500"
                        checked={Boolean(form.transfer_notify_api_enabled)}
                        onChange={(e) =>
                          setForm((prev) => ({
                            ...prev,
                            transfer_notify_api_enabled: e.target.checked,
                          }))
                        }
                      />
                      Enable transfer notify
                    </label>
                  </div>
                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                    <div className="sm:col-span-2">
                      <label className="block text-xs font-semibold text-gray-700">API URL</label>
                      <input
                        type="url"
                        className="mt-1 w-full rounded-lg border border-gray-300 px-3 py-2 text-sm"
                        value={form.transfer_notify_api_url}
                        onChange={(e) =>
                          setForm((prev) => ({
                            ...prev,
                            transfer_notify_api_url: e.target.value,
                          }))
                        }
                        required={Boolean(form.transfer_notify_api_enabled)}
                        placeholder="https://callcenter.example.com/api/transfer?call_id={{call_sid}}"
                      />
                    </div>
                    <div>
                      <label className="block text-xs font-semibold text-gray-700">Method</label>
                      <select
                        className="mt-1 w-full rounded-lg border border-gray-300 px-3 py-2 text-sm"
                        value={form.transfer_notify_api_method || 'POST'}
                        onChange={(e) =>
                          setForm((prev) => ({
                            ...prev,
                            transfer_notify_api_method: e.target.value,
                          }))
                        }
                      >
                        {callEndApiMethodOptions.map((option) => (
                          <option key={option.value} value={option.value}>
                            {option.label}
                          </option>
                        ))}
                      </select>
                    </div>
                    <div>
                      <label className="block text-xs font-semibold text-gray-700">
                        Timeout (ms)
                      </label>
                      <input
                        type="number"
                        min={1000}
                        max={60000}
                        className="mt-1 w-full rounded-lg border border-gray-300 px-3 py-2 text-sm"
                        value={form.transfer_notify_api_timeout_ms}
                        onChange={(e) =>
                          setForm((prev) => ({
                            ...prev,
                            transfer_notify_api_timeout_ms: e.target.value,
                          }))
                        }
                      />
                    </div>
                  </div>
                  <p className="text-xs text-gray-500">{TRANSFER_NOTIFY_TEMPLATE_HINT}</p>

                  <div className="flex items-center justify-between">
                    <h5 className="text-xs font-semibold text-gray-800">
                      Transfer Notify Headers / Body / Query
                    </h5>
                    <button
                      type="button"
                      onClick={addTransferNotifyParam}
                      className="px-3 py-1.5 text-xs rounded-lg border border-blue-200 text-blue-700 hover:bg-blue-50"
                    >
                      + Add Parameter
                    </button>
                  </div>
                  {(form.transfer_notify_api_params || []).map((row, index) => (
                    <div
                      key={`transfer-notify-param-${index}`}
                      className="rounded-lg border border-gray-100 bg-white p-3 space-y-2"
                    >
                      <div className="grid grid-cols-1 gap-2 lg:grid-cols-12">
                        <select
                          className="lg:col-span-2 rounded-lg border border-gray-300 px-3 py-2 text-sm"
                          value={row.location || 'query'}
                          onChange={(e) =>
                            updateTransferNotifyParam(index, 'location', e.target.value)
                          }
                        >
                          {paramLocationOptions.map((option) => (
                            <option key={option.value} value={option.value}>
                              {option.label}
                            </option>
                          ))}
                        </select>
                        <input
                          className="lg:col-span-3 rounded-lg border border-gray-300 px-3 py-2 text-sm"
                          placeholder={
                            row.location === 'header'
                              ? 'Header (e.g. Authorization)'
                              : row.location === 'body'
                                ? 'Body key (e.g. call_id)'
                                : 'Query key (e.g. call_id)'
                          }
                          value={row.key}
                          onChange={(e) =>
                            updateTransferNotifyParam(index, 'key', e.target.value)
                          }
                        />
                        <div className="flex gap-2 lg:col-span-7">
                          <input
                            className="flex-1 rounded-lg border border-gray-300 px-3 py-2 text-sm"
                            placeholder={
                              row.location === 'header'
                                ? 'Bearer token or header value'
                                : '{{call_sid}} / {{transfer_to}} or static value'
                            }
                            value={row.value}
                            onChange={(e) =>
                              updateTransferNotifyParam(index, 'value', e.target.value)
                            }
                          />
                          <button
                            type="button"
                            onClick={() => removeTransferNotifyParam(index)}
                            className="px-3 rounded-lg border border-gray-200 text-gray-500 hover:text-red-600"
                          >
                            Remove
                          </button>
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              </div>

              <div className="sm:col-span-2 rounded-xl border border-dashed border-amber-200 bg-amber-50/40 p-4 space-y-3">
                <div className="flex items-center justify-between gap-3">
                  <div>
                    <label className="block text-xs font-semibold text-gray-700">
                      WebSocket Failover → Live Agent
                    </label>
                    <p className="mt-0.5 text-xs text-gray-500">
                      Transfer to the live-agent number when the bot URL resolve fails, the WebSocket
                      fails to connect, or the WebSocket drops mid-call (per vendor / tenant).
                    </p>
                  </div>
                  <label className="inline-flex items-center gap-2 text-xs font-semibold text-gray-700">
                    <input
                      type="checkbox"
                      className="rounded border-gray-300 text-blue-600 focus:ring-blue-500"
                      checked={Boolean(form.ws_failover_enabled)}
                      onChange={(e) =>
                        setForm((prev) => ({
                          ...prev,
                          ws_failover_enabled: e.target.checked,
                        }))
                      }
                    />
                    Enable WS failover
                  </label>
                </div>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <div className="sm:col-span-2">
                    <label className="block text-xs font-semibold text-gray-700">
                      Live agent / queue number
                    </label>
                    <input
                      type="text"
                      className="mt-1 w-full rounded-lg border border-gray-300 px-3 py-2 text-sm"
                      value={form.ws_failover_transfer_to}
                      onChange={(e) =>
                        setForm((prev) => ({
                          ...prev,
                          ws_failover_transfer_to: e.target.value,
                        }))
                      }
                      required={Boolean(form.ws_failover_enabled)}
                      placeholder="e.g. 9948272799 or sip:agent@host"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-semibold text-gray-700">Transfer mode</label>
                    <select
                      className="mt-1 w-full rounded-lg border border-gray-300 px-3 py-2 text-sm"
                      value={form.ws_failover_mode || 'cold'}
                      onChange={(e) =>
                        setForm((prev) => ({
                          ...prev,
                          ws_failover_mode: e.target.value,
                        }))
                      }
                    >
                      <option value="cold">Cold (SIP REFER)</option>
                      <option value="warm">Warm</option>
                      <option value="soft">Soft (AI→AI)</option>
                      <option value="auto">Auto</option>
                    </select>
                  </div>
                  <div>
                    <label className="block text-xs font-semibold text-gray-700">Trigger when</label>
                    <select
                      className="mt-1 w-full rounded-lg border border-gray-300 px-3 py-2 text-sm"
                      value={form.ws_failover_on || 'both'}
                      onChange={(e) =>
                        setForm((prev) => ({
                          ...prev,
                          ws_failover_on: e.target.value,
                        }))
                      }
                    >
                      <option value="both">Resolve fail + connect fail + mid-call drop</option>
                      <option value="connect_fail">Resolve / connect fail only</option>
                      <option value="mid_call_drop">Mid-call drop only</option>
                    </select>
                  </div>
                  <div className="sm:col-span-2">
                    <label className="block text-xs font-semibold text-gray-700">
                      Mediant IP (optional)
                    </label>
                    <input
                      type="text"
                      className="mt-1 w-full rounded-lg border border-gray-300 px-3 py-2 text-sm"
                      value={form.ws_failover_mediantip}
                      onChange={(e) =>
                        setForm((prev) => ({
                          ...prev,
                          ws_failover_mediantip: e.target.value,
                        }))
                      }
                      placeholder="Leave blank to use default SIP host"
                    />
                  </div>
                </div>
              </div>

              <div className="rounded-xl border border-gray-200 bg-white p-5 space-y-3">
                <div className="flex items-center justify-between">
                  <div>
                    <h4 className="text-sm font-semibold text-gray-900">Mandatory Parameters</h4>
                    <p className="text-xs text-gray-500">
                      Put <code>{'{{key}}'}</code> in the WebSocket URL and it is replaced on every call.
                      <strong> Static Value</strong> keeps the client id or config id you type here.
                      <strong> Auto Generate</strong> creates a new id each call, like 5tJLAi7U-nEKuOJoPIqnhA.
                      Dynamic API still fetches a value from an endpoint.
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={addParam}
                    className="px-3 py-1.5 text-xs rounded-lg border border-blue-200 text-blue-700 hover:bg-blue-50"
                  >
                    + Add Parameter
                  </button>
                </div>
                <div className="flex flex-wrap gap-5 rounded-lg border border-gray-100 bg-slate-50 px-3 py-2">
                  <label className="inline-flex items-center gap-2 text-xs font-semibold text-gray-700">
                    <input
                      type="checkbox"
                      className="rounded border-gray-300 text-blue-600 focus:ring-blue-500"
                      checked={Boolean(form.customer_number_enabled)}
                      onChange={(e) => {
                        const enabled = e.target.checked;
                        setForm((prev) => ({
                          ...prev,
                          customer_number_enabled: enabled,
                          mandatory_params: syncCallContextParams(prev.mandatory_params, {
                            customerNumber: enabled,
                            country: Boolean(prev.country_enabled),
                            location: contextParamLocation(prev),
                          }),
                        }));
                      }}
                    />
                    Include customer number
                  </label>
                  <label className="inline-flex items-center gap-2 text-xs font-semibold text-gray-700">
                    <input
                      type="checkbox"
                      className="rounded border-gray-300 text-blue-600 focus:ring-blue-500"
                      checked={Boolean(form.country_enabled)}
                      onChange={(e) => {
                        const enabled = e.target.checked;
                        setForm((prev) => ({
                          ...prev,
                          country_enabled: enabled,
                          mandatory_params: syncCallContextParams(prev.mandatory_params, {
                            customerNumber: Boolean(prev.customer_number_enabled),
                            country: enabled,
                            location: contextParamLocation(prev),
                          }),
                        }));
                      }}
                    />
                    Include country
                  </label>
                  <p className="w-full text-[11px] text-gray-500">
                    When enabled, <code>convox_called_id</code> / <code>convox_country_code</code> are sent
                    on the vendor resolve API. They are omitted when disabled.
                  </p>
                </div>
                {form.mandatory_params.map((row, index) => (
                  <div key={`param-${index}`} className="rounded-lg border border-gray-100 p-3 space-y-2">
                    <div className="grid grid-cols-1 gap-2 lg:grid-cols-12">
                      <select
                        className="lg:col-span-2 rounded-lg border border-gray-300 px-3 py-2 text-sm"
                        value={row.location || 'query'}
                        onChange={(e) => updateParam(index, 'location', e.target.value)}
                      >
                        {paramLocationOptions.map((option) => (
                          <option key={option.value} value={option.value}>
                            {option.label}
                          </option>
                        ))}
                      </select>
                      <select
                        className="lg:col-span-2 rounded-lg border border-gray-300 px-3 py-2 text-sm"
                        value={row.value_type || 'static'}
                        onChange={(e) => updateParam(index, 'value_type', e.target.value)}
                      >
                        {paramValueTypeOptions.map((option) => (
                          <option key={option.value} value={option.value}>
                            {option.label}
                          </option>
                        ))}
                      </select>
                      <input
                        className="lg:col-span-3 rounded-lg border border-gray-300 px-3 py-2 text-sm"
                        placeholder={
                          row.location === 'header'
                            ? 'Header (e.g. Authorization)'
                            : row.location === 'body'
                              ? 'Body key (e.g. workflow_id)'
                              : 'Param (e.g. public_api_key)'
                        }
                        value={row.key}
                        onChange={(e) => updateParam(index, 'key', e.target.value)}
                      />
                      <div className="flex gap-2 lg:col-span-5">
                        {row.value_type === 'dynamic' ? (
                          <input
                            className="flex-1 rounded-lg border border-gray-300 px-3 py-2 text-sm"
                            placeholder="https://vendor.example.com/api/token"
                            value={row.resolve_api_url}
                            onChange={(e) => updateParam(index, 'resolve_api_url', e.target.value)}
                          />
                        ) : row.value_type === 'auto' ? (
                          <input
                            className="flex-1 rounded-lg border border-gray-200 bg-gray-50 px-3 py-2 text-sm text-gray-500"
                            readOnly
                            value="New id on every call (example 5tJLAi7U-nEKuOJoPIqnhA)"
                          />
                        ) : (
                          <input
                            className="flex-1 rounded-lg border border-gray-300 px-3 py-2 text-sm"
                            placeholder={row.location === 'header' ? 'Bearer token or header value' : 'Value'}
                            value={row.value}
                            onChange={(e) => updateParam(index, 'value', e.target.value)}
                          />
                        )}
                        <button
                          type="button"
                          onClick={() => removeParam(index)}
                          className="px-3 rounded-lg border border-gray-200 text-gray-500 hover:text-red-600"
                        >
                          Remove
                        </button>
                      </div>
                    </div>
                    {row.value_type === 'dynamic' && (
                      <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                        <select
                          className="rounded-lg border border-gray-300 px-3 py-2 text-sm"
                          value={row.resolve_api_method || 'GET'}
                          onChange={(e) => updateParam(index, 'resolve_api_method', e.target.value)}
                        >
                          {apiMethodOptions.map((option) => (
                            <option key={option.value} value={option.value}>
                              API Method: {option.label}
                            </option>
                          ))}
                        </select>
                        <input
                          className="rounded-lg border border-gray-300 px-3 py-2 text-sm"
                          placeholder="Response field (e.g. access_token)"
                          value={row.resolve_value_key}
                          onChange={(e) => updateParam(index, 'resolve_value_key', e.target.value)}
                        />
                        <input
                          className="rounded-lg border border-gray-300 px-3 py-2 text-sm"
                          placeholder="Fallback / sample value (if API has no id)"
                          value={row.value}
                          onChange={(e) => updateParam(index, 'value', e.target.value)}
                          title="Used when the Dynamic API fails or returns an empty id"
                        />
                      </div>
                    )}
                  </div>
                ))}
              </div>

              <div className="rounded-xl border border-gray-200 bg-white p-5 space-y-3">
                <div>
                  <h4 className="text-sm font-semibold text-gray-900">Connection Preview</h4>
                  <p className="text-xs text-gray-500">
                    Live preview of URL, params, headers, and body in the order you configured them.
                  </p>
                </div>
                <textarea
                  readOnly
                  rows={12}
                  value={connectionPreview}
                  className="w-full rounded-lg border border-gray-300 bg-slate-50 px-3 py-2 text-xs font-mono text-gray-800"
                />
              </div>

              {editing && (
                <div className="rounded-xl border border-dashed border-blue-200 bg-blue-50 p-4 space-y-2">
                  <div className="flex items-center justify-between gap-3">
                    <p className="text-sm font-medium text-blue-900">Test server-side resolve</p>
                    <button
                      type="button"
                      onClick={handleTestResolve}
                      disabled={resolvingPreview}
                      className="px-3 py-1.5 text-xs rounded-lg border border-blue-300 bg-white text-blue-700 disabled:opacity-50"
                    >
                      {resolvingPreview ? 'Resolving...' : 'Test Resolve'}
                    </button>
                  </div>
                  {resolvedPreview && (
                    <textarea
                      readOnly
                      rows={10}
                      value={resolvedPreview}
                      className="w-full rounded-lg border border-blue-200 bg-white px-3 py-2 text-xs font-mono text-blue-900"
                    />
                  )}
                </div>
              )}

              {editing ? (
                <VendorWsTalkPanel vendorId={editing.vendor_id} />
              ) : (
                <VendorWsTalkPanel
                  defaultWebsocketUrl={
                    form.url_type === 'direct' ? form.websocket_url : ''
                  }
                />
              )}

                </div>
                <div className="flex shrink-0 flex-wrap items-center justify-end gap-3 border-t border-gray-200 bg-white px-4 py-3 sm:px-6">
                  <button
                    type="button"
                    onClick={() => {
                      setShowForm(false);
                      setEditing(null);
                      resetForm();
                    }}
                    className="rounded-lg border border-gray-300 px-4 py-2 text-sm text-gray-700 hover:bg-gray-50"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={createMutation.isPending || updateMutation.isPending}
                    className="rounded-lg border border-blue-200 bg-blue-100 px-6 py-2 text-sm text-blue-700 hover:bg-blue-200 disabled:opacity-60"
                  >
                    {editing ? 'Save Changes' : 'Create Vendor'}
                  </button>
                </div>
              </form>
            </div>
          </>,
          document.body,
        )}
    </div>
  );
};

export default VendorConfiguration;
