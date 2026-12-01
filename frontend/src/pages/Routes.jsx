import { useMemo, useState } from 'react';
import { createPortal } from 'react-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import toast from 'react-hot-toast';
import {
  listTrunks,
  createTrunk,
  updateTrunk,
  deleteTrunk,
  uploadWaitingIvr,
  uploadTimeoutIvr,
} from '../services/trunkService';
import { listVendors } from '../services/vendorService';
import LoadingSpinner from '../components/common/LoadingSpinner';
import StatusBadge from '../components/common/StatusBadge';
import { formatDate } from '../utils/formatters';

const DEFAULT_LIMIT = 25;

const statusOptions = [
  { value: 'active', label: 'Active' },
  { value: 'inactive', label: 'Inactive' },
  { value: 'maintenance', label: 'Maintenance' },
];

const transportOptions = [
  { value: 'udp', label: 'UDP' },
  { value: 'tcp', label: 'TCP' },
  { value: 'tls', label: 'TLS' },
];

const route_typeOptions = [
  { value: 'inbound', label: 'Inbound' },
  { value: 'outbound', label: 'Outbound' },
];
const queueTimeoutOptions = [
  { value: 30, label: '30 seconds' },
  { value: 60, label: '1 minute' },
  { value: 120, label: '2 minutes' },
  { value: 180, label: '3 minutes (default)' },
  { value: 300, label: '5 minutes' },
];

const Routes = () => {
  const [filters, setFilters] = useState({
    status: '',
    transport: '',
    route_type: '',
  });
  const [showForm, setShowForm] = useState(false);
  const [page, setPage] = useState(1);
  const [pageInput, setPageInput] = useState('1');
  const [pageSize, setPageSize] = useState(10);
  const [searchTerm, setSearchTerm] = useState('');

  const [form, setForm] = useState({
    trunk_name: '',
    mediant_server_ip: '',
    channels: 1,
    did_numbers: '',
    service_provider: '',
    status: 'active',
    transport: 'udp',
    route_type: 'inbound',
    vendor_id: '',
    add_digits: '',
    queue_timeout_seconds: 180,
    waiting_ivr_file: null,
    timeout_ivr_file: null,
  });

  const [editing, setEditing] = useState(null);
  const [deleteTarget, setDeleteTarget] = useState(null);
  const queryClient = useQueryClient();

  const { data, isLoading, refetch } = useQuery({
    queryKey: ['trunks', filters],
    queryFn: () =>
      listTrunks({
        limit: DEFAULT_LIMIT,
        ...(filters.status ? { status: filters.status } : {}),
        ...(filters.transport ? { transport: filters.transport } : {}),
        ...(filters.route_type ? { route_type: filters.route_type } : {}),
        ...(filters.service_provider ? { service_provider: filters.service_provider } : {}),
      }),
    keepPreviousData: true,
  });

  const { data: vendorsData } = useQuery({
    queryKey: ['vendors', 'active'],
    queryFn: () => listVendors({ limit: 100, status: 'active' }),
  });

  const vendors = vendorsData?.vendors || [];
  const selectedVendor = vendors.find(
    (vendor) => String(vendor.vendor_id) === String(form.vendor_id)
  );

  const createMutation = useMutation({
    mutationFn: (payload) => createTrunk(payload),
    onSuccess: () => {
      toast.success('Route created');
      queryClient.invalidateQueries({ queryKey: ['trunks'] });
      resetForm();
    },
    onError: (err) => toast.error(err?.message || 'Route creation failed'),
  });

  const updateMutation = useMutation({
    mutationFn: ({ trunk_id, payload }) => updateTrunk(trunk_id, payload),
    onSuccess: () => {
      toast.success('Route updated');
      queryClient.invalidateQueries({ queryKey: ['trunks'] });
      setEditing(null);
      resetForm();
    },
    onError: (err) => toast.error(err?.message || 'Route update failed'),
  });

  const deleteMutation = useMutation({
    mutationFn: (trunkId) => deleteTrunk(trunkId),
    onSuccess: () => {
      toast.success('Route deleted');
      setDeleteTarget(null);
      queryClient.invalidateQueries({ queryKey: ['trunks'] });
    },
    onError: (err) => toast.error(err?.message || 'Delete failed'),
  });

  const rows = data?.trunks || [];
  const filteredRows = useMemo(() => {
    const term = searchTerm.trim().toLowerCase();
    if (!term) return rows;
    return rows.filter((row) => {
      const haystack = [
        row?.trunk_id,
        row?.trunk_name,
        row?.mediant_server_ip,
        row?.service_provider,
        row?.status,
        row?.transport,
        row?.route_type,
        row?.vendor_id,
        row?.websocket_url,
        Array.isArray(row?.did_numbers) ? row.did_numbers.join(',') : row?.did_numbers,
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

  function resetForm() {
    setForm({
      trunk_name: '',
      mediant_server_ip: '',
      channels: 1,
      did_numbers: '',
      service_provider: '',
      status: 'active',
      transport: 'udp',
      route_type: 'inbound',
      vendor_id: '',
      add_digits: '',
      queue_timeout_seconds: 180,
      waiting_ivr_file: null,
      timeout_ivr_file: null,
    });
  }

  const buildPayload = () => {
    const payload = {
      trunk_name: form.trunk_name,
      mediant_server_ip: form.mediant_server_ip,
      channels: form.channels,
      did_numbers: form.did_numbers,
      service_provider: form.service_provider,
      status: form.status,
      transport: form.transport,
      route_type: form.route_type,
      add_digits: form.add_digits.trim(),
      queue_timeout_seconds: form.queue_timeout_seconds,
    };
    if (form.vendor_id) {
      payload.vendor_id = Number(form.vendor_id);
    }
    return payload;
  };

  const handleSubmit = async (event) => {
    event.preventDefault();
    if (!form.vendor_id) {
      toast.error('Please select a vendor configuration');
      return;
    }
    const payload = buildPayload();
    const waitingFile = form.waiting_ivr_file;
    const timeoutFile = form.timeout_ivr_file;
    try {
      let trunkId = editing?.trunk_id;

      if (editing) {
        await updateMutation.mutateAsync({ trunk_id: editing.trunk_id, payload });
      } else {
        const result = await createMutation.mutateAsync(payload);
        trunkId = result?.trunk_id;
      }

      if (trunkId && waitingFile) {
        await uploadWaitingIvr(trunkId, waitingFile);
        toast.success('Waiting IVR uploaded');
      }
      if (trunkId && timeoutFile) {
        await uploadTimeoutIvr(trunkId, timeoutFile);
        toast.success('Timeout IVR uploaded');
      }

      setShowForm(false);
    } catch (err) {
      toast.error(err?.message || 'Save failed');
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="app-page-title">Routes</h2>
          <p className="app-page-subtitle">Manage inbound/outbound trunk routes.</p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => {
              setEditing(null);
              resetForm();
              setShowForm(true);
            }}
            className="app-btn-primary"
          >
            + Create Route
          </button>
        </div>
      </div>

      <div className="bg-white shadow rounded-xl p-5 border border-blue-200">
        <div className="flex flex-wrap items-center justify-between mb-4 gap-3">
          <div>
            <h3 className="text-lg font-semibold text-gray-900">Configured Routes</h3>
          </div>
        </div>

        <div className="px-4 py-3 flex flex-col gap-3 border border-gray-200 rounded-xl mb-4 sm:flex-row sm:items-center sm:justify-between">
          <div className="text-xs text-gray-600">
            Showing {showingFrom}-{showingTo} of {filteredRows.length} routes
          </div>
          <div className="flex flex-wrap items-center gap-2 text-xs text-gray-500">
            <select
              className="rounded border border-gray-300 px-2 py-2 text-xs"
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
            <select
              className="rounded border border-gray-300 px-2 py-2 text-xs"
              value={filters.transport}
              onChange={(e) => {
                setFilters((prev) => ({ ...prev, transport: e.target.value }));
                setPage(1);
                setPageInput('1');
              }}
            >
              <option value="">All transports</option>
              {transportOptions.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
            <select
              className="rounded border border-gray-300 px-2 py-2 text-xs"
              value={filters.route_type}
              onChange={(e) => {
                setFilters((prev) => ({ ...prev, route_type: e.target.value }));
                setPage(1);
                setPageInput('1');
              }}
            >
              <option value="">All route types</option>
              {route_typeOptions.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
            <div className="relative w-full sm:w-auto">
              <input
                type="text"
                value={searchTerm}
                onChange={(e) => {
                  setSearchTerm(e.target.value);
                  setPage(1);
                  setPageInput('1');
                }}
                placeholder="Search by name, IP, provider..."
                className="w-full sm:w-64 rounded-md border border-gray-300 bg-white py-1.5 pl-9 pr-3 text-xs text-gray-700 focus:border-blue-500 focus:ring-1 focus:ring-blue-200"
              />
              <span className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-gray-400">
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none">
                  <path d="M21 21l-4.3-4.3" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
                  <circle cx="11" cy="11" r="7" stroke="currentColor" strokeWidth="2" />
                </svg>
              </span>
            </div>
          </div>
        </div>

        <div className="overflow-x-auto rounded-xl border border-gray-200 shadow-sm">
          <table className="app-table">
            <thead className="bg-white">
              <tr>
                <th>ID</th>
                <th>Name</th>
                <th>Mediant IP</th>
                <th>Channels</th>
                <th>Queue Timeout</th>
                <th>DIDs</th>
                <th>Waiting IVR</th>
                <th>Timeout IVR</th>
                <th>Add Digits</th>
                <th>Provider</th>
                <th>Status</th>
                <th>Transport</th>
                <th>Route Type</th>
                <th>Vendor</th>
                <th>WebSocket URL</th>
                <th>Modified</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100 bg-white">
              {isLoading ? (
                <tr>
                  <td colSpan={17} className="px-3 py-6 text-center">
                    <LoadingSpinner />
                  </td>
                </tr>
              ) : filteredRows.length === 0 ? (
                <tr>
                  <td colSpan={17} className="px-3 py-6 text-center text-xs text-gray-500">
                    No routes found
                  </td>
                </tr>
              ) : (
                paginatedRows.map((row) => (
                  <tr key={row.trunk_id} className="text-[11px] leading-snug text-gray-700 transition hover:bg-slate-50">
                    <td className="px-3 py-1 font-semibold text-gray-900">{row.trunk_id}</td>
                    <td className="px-3 py-1 font-semibold text-gray-900">{row.trunk_name}</td>
                    <td className="px-3 py-1 text-gray-700">{row.mediant_server_ip}</td>
                    <td className="px-3 py-1 text-gray-700">{row.channels}</td>
                    <td className="px-3 py-1 text-gray-700">
                      {row.queue_timeout_seconds ?? 180}s
                    </td>
                    <td className="max-w-[220px] truncate px-3 py-1 text-gray-700" title={(row.did_numbers || []).join(', ')}>
                      {(row.did_numbers || []).slice(0, 3).join(', ')}
                      {(row.did_numbers || []).length > 3 ? '…' : ''}
                    </td>
                    <td className="max-w-[180px] truncate px-3 py-1 text-gray-700" title={row.waiting_ivr_path || ''}>
                      {row.waiting_ivr_path ? row.waiting_ivr_path.split('/').pop() : '-'}
                    </td>
                    <td className="max-w-[180px] truncate px-3 py-1 text-gray-700" title={row.timeout_ivr_path || ''}>
                      {row.timeout_ivr_path ? row.timeout_ivr_path.split('/').pop() : '-'}
                    </td>
                    <td className="px-3 py-1 text-gray-700">{row.add_digits || '-'}</td>
                    <td className="px-3 py-1 text-gray-700">{row.service_provider || '-'}</td>
                    <td className="px-3 py-1 capitalize">
                      <StatusBadge status={row.status || 'inactive'} />
                    </td>
                    <td className="px-3 py-1 uppercase">{row.transport || '-'}</td>
                    <td className="px-3 py-1 uppercase">{row.route_type || '-'}</td>
                    <td className="px-3 py-1 text-gray-700">
                      {vendors.find((v) => v.vendor_id === row.vendor_id)?.vendor_name || (row.vendor_id ? `#${row.vendor_id}` : '-')}
                    </td>
                    <td className="max-w-[220px] truncate px-3 py-1 text-gray-700" title={(() => {
                      const vendor = vendors.find((v) => v.vendor_id === row.vendor_id);
                      if ((vendor?.url_type || '').toLowerCase() === 'dynamic') {
                        return `Dynamic API: ${vendor?.resolve_api_url || ''}`;
                      }
                      return row.websocket_url || vendor?.websocket_url || '';
                    })()}>
                      {(() => {
                        const vendor = vendors.find((v) => v.vendor_id === row.vendor_id);
                        if ((vendor?.url_type || '').toLowerCase() === 'dynamic') {
                          return `Dynamic · ${vendor?.resolve_api_url || 'API resolve'}`;
                        }
                        return row.websocket_url || vendor?.websocket_url || '-';
                      })()}
                    </td>
                    <td className="px-3 py-1">{formatDate(row.modified_datetime || row.created_datetime)}</td>
                    <td className="px-3 py-1">
                      <div className="flex gap-1.5">
                        <button
                          type="button"
                          onClick={() => {
                            setEditing(row);
                            setForm({
                              trunk_name: row.trunk_name || '',
                              mediant_server_ip: row.mediant_server_ip || '',
                              channels: row.channels || 1,
                              did_numbers: (row.did_numbers || []).join(', '),
                              service_provider: row.service_provider || '',
                              status: row.status || 'active',
                              transport: row.transport || 'udp',
                              route_type: row.route_type || 'inbound',
                              vendor_id: row.vendor_id ? String(row.vendor_id) : '',
                              add_digits: row.add_digits || '',
                              queue_timeout_seconds: row.queue_timeout_seconds || 180,
                              waiting_ivr_file: null,
                              timeout_ivr_file: null,
                            });
                            setShowForm(true);
                          }}
                          className="rounded-full border border-blue-200 bg-white px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-blue-600 hover:border-blue-300 hover:bg-blue-50"
                        >
                          Edit
                        </button>
                        <button
                          type="button"
                          onClick={() => setDeleteTarget(row)}
                          className="rounded-full border border-red-200 bg-white px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-red-600 hover:border-red-300 hover:bg-red-50"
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
        <div className="mt-4 px-2 flex flex-col gap-3 text-sm sm:flex-row sm:items-center sm:justify-between">
          <div className="text-gray-600">
            Showing {showingFrom}-{showingTo} of {filteredRows.length} records
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <div className="text-gray-600">Page {safePage} of {totalPages}</div>
            <div className="flex items-center gap-2">
              <span className="text-gray-500">Go to page:</span>
              <input
                type="number"
                min="1"
                max={totalPages}
                value={pageInput}
                onChange={(e) => setPageInput(e.target.value)}
                onBlur={() => {
                  const next = Math.min(totalPages, Math.max(1, Number(pageInput) || 1));
                  setPage(next);
                  setPageInput(String(next));
                }}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') {
                    const next = Math.min(totalPages, Math.max(1, Number(pageInput) || 1));
                    setPage(next);
                    setPageInput(String(next));
                  }
                }}
                className="w-16 rounded-md border border-gray-300 px-2 py-1 text-sm"
              />
            </div>
            <select
              value={pageSize}
              onChange={(e) => {
                setPageSize(Number(e.target.value));
                setPage(1);
                setPageInput('1');
              }}
              className="rounded-md border border-gray-300 px-2 py-1 text-sm"
            >
              {[10, 20, 30].map((size) => (
                <option key={size} value={size}>
                  {size}
                </option>
              ))}
            </select>
            <div className="flex items-center gap-1">
              <button
                type="button"
                onClick={() => {
                  setPage(1);
                  setPageInput('1');
                }}
                disabled={safePage <= 1}
                className="px-2 py-1 rounded border border-gray-300 disabled:opacity-50"
              >
                «
              </button>
              <button
                type="button"
                onClick={() => {
                  setPage((prev) => Math.max(1, prev - 1));
                  setPageInput((prev) => String(Math.max(1, Number(prev) - 1)));
                }}
                disabled={safePage <= 1}
                className="px-2 py-1 rounded border border-gray-300 disabled:opacity-50"
              >
                ‹
              </button>
              <button
                type="button"
                onClick={() => {
                  setPage((prev) => Math.min(totalPages, prev + 1));
                  setPageInput((prev) => String(Math.min(totalPages, Number(prev) + 1)));
                }}
                disabled={safePage >= totalPages}
                className="px-2 py-1 rounded border border-gray-300 disabled:opacity-50"
              >
                ›
              </button>
              <button
                type="button"
                onClick={() => {
                  setPage(totalPages);
                  setPageInput(String(totalPages));
                }}
                disabled={safePage >= totalPages}
                className="px-2 py-1 rounded border border-gray-300 disabled:opacity-50"
              >
                »
              </button>
            </div>
          </div>
        </div>
      </div>

      {deleteTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 px-4" aria-modal>
          <div className="w-full max-w-md bg-white rounded-2xl shadow-xl border border-gray-100">
            <div className="px-6 py-5 border-b border-gray-100">
              <h3 className="text-lg font-semibold text-gray-900">Delete route</h3>
              <p className="text-sm text-gray-500 mt-1">
                Are you sure you want to delete <span className="font-medium text-gray-800">{deleteTarget.trunk_name || `Route #${deleteTarget.trunk_id}`}</span>?
                This action cannot be undone.
              </p>
            </div>
            <div className="px-6 py-4 flex justify-end gap-3">
              <button
                type="button"
                onClick={() => setDeleteTarget(null)}
                className="px-4 py-2 rounded-full border border-gray-300 text-gray-700 hover:bg-gray-50"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={() => deleteMutation.mutate(deleteTarget.trunk_id)}
                className="px-4 py-2 rounded-full border border-red-200 bg-red-100 text-red-700 hover:bg-red-300"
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
                  {editing ? 'Edit Route' : 'Create Route'}
                </h3>
                <p className="mt-0.5 text-xs text-gray-500 sm:text-sm">
                  {editing ? 'Update route details and save changes.' : 'Add a new route to the system.'}
                </p>
              </div>
              <form
                onSubmit={handleSubmit}
                className="flex min-h-0 flex-1 flex-col overflow-hidden bg-[#F8FAFC]"
              >
                <div className="min-h-0 flex-1 space-y-4 overflow-y-auto overscroll-contain p-4 sm:space-y-6 sm:p-6">
              <div className="grid grid-cols-1 gap-4 sm:gap-6 rounded-xl border border-gray-200 bg-white p-4 sm:p-5 md:grid-cols-2">
                <div>
                  <label className="block text-xs font-semibold text-gray-700">Route name</label>
                  <input
                    className="mt-1 w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm text-gray-800 shadow-sm focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
                    value={form.trunk_name}
                    onChange={(e) => setForm((prev) => ({ ...prev, trunk_name: e.target.value }))}
                    required
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-gray-700">Mediant IP</label>
                  <input
                    className="mt-1 w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm text-gray-800 shadow-sm focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
                    value={form.mediant_server_ip}
                    onChange={(e) => setForm((prev) => ({ ...prev, mediant_server_ip: e.target.value }))}
                    required
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-gray-700">Channels</label>
                  <input
                    type="number"
                    min={1}
                    className="mt-1 w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm text-gray-800 shadow-sm focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
                    value={form.channels}
                    onChange={(e) => setForm((prev) => ({ ...prev, channels: Number(e.target.value) }))}
                    required
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-gray-700">DID numbers</label>
                  <textarea
                    className="mt-1 w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm text-gray-800 shadow-sm focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
                    rows={3}
                    value={form.did_numbers}
                    onChange={(e) => setForm((prev) => ({ ...prev, did_numbers: e.target.value }))}
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-gray-700">Add digits</label>
                  <input
                    className="mt-1 w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm text-gray-800 shadow-sm focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
                    value={form.add_digits}
                    onChange={(e) => setForm((prev) => ({ ...prev, add_digits: e.target.value.replace(/\D/g, '') }))}
                    placeholder="e.g. 999"
                    inputMode="numeric"
                  />
                  <p className="mt-1 text-xs text-gray-500">
                    Optional prefix added to customer numbers when dialing (e.g. 999 + 8980158135).
                  </p>
                </div>
                <div>
                  <label className="block text-xs font-semibold text-gray-700">Service provider</label>
                  <input
                    className="mt-1 w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm text-gray-800 shadow-sm focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
                    value={form.service_provider}
                    onChange={(e) => setForm((prev) => ({ ...prev, service_provider: e.target.value }))}
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-gray-700">Vendor</label>
                  <select
                    className="mt-1 w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm text-gray-800 shadow-sm focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
                    value={form.vendor_id}
                    onChange={(e) => setForm((prev) => ({ ...prev, vendor_id: e.target.value }))}
                    required
                  >
                    <option value="">Select vendor</option>
                    {vendors.map((vendor) => (
                      <option key={vendor.vendor_id} value={vendor.vendor_id}>
                        {vendor.vendor_name}
                        {(vendor.url_type || '').toLowerCase() === 'dynamic' ? ' (Dynamic API)' : ' (Direct WS)'}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-semibold text-gray-700">
                    {(selectedVendor?.url_type || '').toLowerCase() === 'dynamic'
                      ? 'Resolve API URL'
                      : 'WebSocket URL'}
                  </label>
                  <input
                    className="mt-1 w-full rounded-lg border border-gray-200 bg-gray-50 px-3 py-2 text-sm text-gray-600 shadow-sm"
                    value={
                      (selectedVendor?.url_type || '').toLowerCase() === 'dynamic'
                        ? selectedVendor?.resolve_api_url || ''
                        : selectedVendor?.websocket_url || ''
                    }
                    readOnly
                    placeholder="Select a vendor to load URL"
                  />
                  {(selectedVendor?.url_type || '').toLowerCase() === 'dynamic' && (
                    <p className="mt-1 text-xs text-blue-600">
                      On inbound calls this API is hit at connect time to obtain the WebSocket URL.
                    </p>
                  )}
                </div>
                <div>
                  <label className="block text-xs font-semibold text-gray-700">Callback URL</label>
                  <input
                    className="mt-1 w-full rounded-lg border border-gray-200 bg-gray-50 px-3 py-2 text-sm text-gray-600 shadow-sm"
                    value={selectedVendor?.callback_url || ''}
                    readOnly
                    placeholder="Select a vendor to load URL"
                  />
                  {selectedVendor && (
                    <p
                      className={`mt-1 text-xs font-medium ${
                        selectedVendor.callback_enabled ? 'text-emerald-600' : 'text-gray-500'
                      }`}
                    >
                      Status callback: {selectedVendor.callback_enabled ? 'Enabled' : 'Disabled'}
                    </p>
                  )}
                </div>
                <div className="flex flex-wrap gap-4">
                  <div className="flex-1 min-w-[150px]">
                    <label className="block text-xs font-semibold text-gray-700">Route Type</label>
                    <select
                      className="mt-1 w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm text-gray-800 shadow-sm focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
                      value={form.route_type}
                      onChange={(e) => setForm((prev) => ({ ...prev, route_type: e.target.value }))}
                    >
                      {route_typeOptions.map((option) => (
                        <option key={option.value} value={option.value}>
                          {option.label}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="flex-1 min-w-[150px]">
                    <label className="block text-xs font-semibold text-gray-700">Status</label>
                    <select
                      className="mt-1 w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm text-gray-800 shadow-sm focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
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
                  <div className="flex-1 min-w-[150px]">
                    <label className="block text-xs font-semibold text-gray-700">Transport</label>
                    <select
                      className="mt-1 w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm text-gray-800 shadow-sm focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
                      value={form.transport}
                      onChange={(e) => setForm((prev) => ({ ...prev, transport: e.target.value }))}
                    >
                      {transportOptions.map((option) => (
                        <option key={option.value} value={option.value}>
                          {option.label}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>
                {form.route_type === 'inbound' && (
                  <div className="md:col-span-2 space-y-3 rounded-xl border border-blue-100 bg-white p-3 sm:p-4">
                    <div>
                      <h4 className="text-sm font-semibold text-gray-900">Inbound Queue Settings</h4>
                      <p className="mt-0.5 text-xs text-gray-500">
                        Configure waiting queue, timeout, and IVR messages for this route&apos;s DIDs.
                      </p>
                    </div>
                    <div className="grid grid-cols-1 gap-3 sm:grid-cols-3 sm:gap-4">
                      <div className="min-w-0">
                        <label className="block text-xs font-semibold text-gray-700">Queue timeout</label>
                        <select
                          className="mt-1 w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm text-gray-800 shadow-sm focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
                          value={form.queue_timeout_seconds}
                          onChange={(e) =>
                            setForm((prev) => ({
                              ...prev,
                              queue_timeout_seconds: Number(e.target.value),
                            }))
                          }
                        >
                          {queueTimeoutOptions.map((option) => (
                            <option key={option.value} value={option.value}>
                              {option.label}
                            </option>
                          ))}
                        </select>
                      </div>
                      <div className="min-w-0">
                        <label className="block text-xs font-semibold text-gray-700">Waiting IVR (WAV)</label>
                        <input
                          type="file"
                          accept=".wav,audio/wav"
                          className="mt-1 w-full max-w-full rounded-lg border border-gray-300 bg-white px-2 py-1.5 text-sm text-gray-800"
                          onChange={(e) =>
                            setForm((prev) => ({
                              ...prev,
                              waiting_ivr_file: e.target.files?.[0] || null,
                            }))
                          }
                        />
                        {editing?.waiting_ivr_path ? (
                          <p className="mt-1 truncate text-[11px] text-green-700" title={editing.waiting_ivr_path}>
                            Current: {editing.waiting_ivr_path.split('/').pop()}
                          </p>
                        ) : null}
                      </div>
                      <div className="min-w-0">
                        <label className="block text-xs font-semibold text-gray-700">Timeout IVR (WAV)</label>
                        <input
                          type="file"
                          accept=".wav,audio/wav"
                          className="mt-1 w-full max-w-full rounded-lg border border-gray-300 bg-white px-2 py-1.5 text-sm text-gray-800"
                          onChange={(e) =>
                            setForm((prev) => ({
                              ...prev,
                              timeout_ivr_file: e.target.files?.[0] || null,
                            }))
                          }
                        />
                        {editing?.timeout_ivr_path ? (
                          <p className="mt-1 truncate text-[11px] text-green-700" title={editing.timeout_ivr_path}>
                            Current: {editing.timeout_ivr_path.split('/').pop()}
                          </p>
                        ) : null}
                      </div>
                    </div>
                  </div>
                )}
              </div>
                </div>
                <div className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-t border-gray-200 bg-white px-4 py-3 sm:px-6">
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
                    {editing
                      ? updateMutation.isPending
                        ? 'Updating…'
                        : 'Update route'
                      : createMutation.isPending
                      ? 'Creating…'
                      : 'Create route'}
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

export default Routes;
