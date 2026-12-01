import { useEffect, useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { getCRMDetails, createCRMDetail, updateCRMDetail, deleteCRMDetail } from '../services/crmService';
import { getAllCampaigns } from '../services/campaignService';
import toast from 'react-hot-toast';
import { PencilSquareIcon, TrashIcon } from '@heroicons/react/24/outline';

const CRMFields = () => {
  const queryClient = useQueryClient();
  const [showForm, setShowForm] = useState(false);
  const [editingCrm, setEditingCrm] = useState(null);
  const [deleteTarget, setDeleteTarget] = useState(null);
  const [page, setPage] = useState(1);
  const [pageInput, setPageInput] = useState('1');
  const [pageSize, setPageSize] = useState(10);
  const [searchTerm, setSearchTerm] = useState('');
  const buildRow = (overrides = {}) => ({
    label: '',
    type: 'Text',
    options: '',
    edit: false,
    view: false,
    report: false,
    mandatory: false,
    ...overrides,
  });
  const [formData, setFormData] = useState({
    crm_name: '',
    campaign_id: '',
  });
  const [generalFields, setGeneralFields] = useState([buildRow()]);
  const [crmFields, setCrmFields] = useState([buildRow()]);
  const [errors, setErrors] = useState({});

  const { data: crmData, isLoading } = useQuery({
    queryKey: ['crm-details'],
    queryFn: getCRMDetails,
  });

  const { data: campaignsData } = useQuery({
    queryKey: ['campaigns'],
    queryFn: getAllCampaigns,
  });

  const campaigns = campaignsData?.campaigns || campaignsData?.active_campaigns || [];
  const campaignMap = campaigns.reduce((acc, item) => {
    acc[item.campaign_id] = item.campaign_name || `Campaign #${item.campaign_id}`;
    return acc;
  }, {});

  const createMutation = useMutation({
    mutationFn: createCRMDetail,
    onSuccess: () => {
      toast.success('CRM detail created');
      queryClient.invalidateQueries(['crm-details']);
      setShowForm(false);
      setFormData({
        crm_name: '',
        campaign_id: '',
      });
      setGeneralFields([buildRow()]);
      setCrmFields([buildRow()]);
    },
    onError: (error) => {
      toast.error(error.message || 'Failed to create CRM detail');
    },
  });

  const updateMutation = useMutation({
    mutationFn: ({ crmId, payload }) => updateCRMDetail(crmId, payload),
    onSuccess: () => {
      toast.success('CRM detail updated');
      queryClient.invalidateQueries(['crm-details']);
      setShowForm(false);
      setEditingCrm(null);
    },
    onError: (error) => {
      toast.error(error.message || 'Failed to update CRM detail');
    },
  });

  const deleteMutation = useMutation({
    mutationFn: deleteCRMDetail,
    onSuccess: () => {
      toast.success('CRM detail deleted');
      queryClient.invalidateQueries(['crm-details']);
      setDeleteTarget(null);
    },
    onError: (error) => {
      toast.error(error.message || 'Failed to delete CRM detail');
    },
  });

  const validate = () => {
    const nextErrors = {};
    if (!formData.crm_name.trim()) {
      nextErrors.crm_name = 'CRM name is required';
    }
    setErrors(nextErrors);
    return { valid: Object.keys(nextErrors).length === 0 };
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    const { valid } = validate();
    if (!valid) return;
    const normalizedGeneral = generalFields.map((row) => ({
      ...row,
      label: row.label.trim(),
      options: row.options.trim(),
    }));
    const normalizedCrm = crmFields.map((row) => ({
      ...row,
      label: row.label.trim(),
      options: row.options.trim(),
    }));
    const noOfFields = normalizedGeneral.length + normalizedCrm.length;
    const payload = {
      crm_name: formData.crm_name.trim(),
      campaign_id: formData.campaign_id ? Number(formData.campaign_id) : null,
      no_of_fields: noOfFields,
      general_json_fields: { fields: normalizedGeneral },
      crm_json_fields: { fields: normalizedCrm },
    };
    if (editingCrm) {
      updateMutation.mutate({ crmId: editingCrm.crm_id, payload });
    } else {
      createMutation.mutate(payload);
    }
  };

  const crmRows = crmData?.crm_details || [];
  const filteredCrmRows = useMemo(() => {
    const term = searchTerm.trim().toLowerCase();
    if (!term) return crmRows;
    return crmRows.filter((row) => {
      const haystack = [
        row?.crm_id,
        row?.crm_name,
        row?.campaign_id,
        campaignMap[row?.campaign_id],
        row?.no_of_fields,
      ]
        .map((value) => String(value ?? '').toLowerCase())
        .join(' ');
      return haystack.includes(term);
    });
  }, [crmRows, searchTerm, campaignMap]);

  const totalPages = Math.max(1, Math.ceil(filteredCrmRows.length / pageSize));
  const safePage = Math.min(page, totalPages);
  const startIndex = (safePage - 1) * pageSize;
  const paginatedCrmRows = useMemo(
    () => filteredCrmRows.slice(startIndex, startIndex + pageSize),
    [filteredCrmRows, startIndex, pageSize]
  );
  const showingFrom = filteredCrmRows.length === 0 ? 0 : startIndex + 1;
  const showingTo = Math.min(startIndex + pageSize, filteredCrmRows.length);

  useEffect(() => {
    if (page > totalPages) {
      setPage(totalPages);
    }
  }, [page, totalPages]);

  const openCreateForm = () => {
    setEditingCrm(null);
    setFormData({ crm_name: '', campaign_id: '' });
    setGeneralFields([buildRow()]);
    setCrmFields([buildRow()]);
    setShowForm(true);
  };

  const openEditForm = (row) => {
    const general = row?.general_json_fields?.fields;
    const crm = row?.crm_json_fields?.fields;
    setEditingCrm(row);
    setFormData({
      crm_name: row.crm_name || '',
      campaign_id: row.campaign_id ? String(row.campaign_id) : '',
    });
    setGeneralFields(Array.isArray(general) && general.length > 0 ? general.map((r) => buildRow(r)) : [buildRow()]);
    setCrmFields(Array.isArray(crm) && crm.length > 0 ? crm.map((r) => buildRow(r)) : [buildRow()]);
    setShowForm(true);
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="app-page-title">CRM Details</h2>
          <p className="app-page-subtitle">
            Manage CRM field definitions and mappings
          </p>
        </div>
        <button
          type="button"
          onClick={openCreateForm}
          className="app-btn-primary"
        >
          + Create
        </button>
      </div>

      <div className="bg-white shadow rounded-lg overflow-hidden border border-gray-200">
        <div className="px-4 py-3 flex flex-col gap-3 border-b border-gray-200 sm:flex-row sm:items-center sm:justify-between">
          <div className="text-xs text-gray-600">
            Showing {showingFrom}-{showingTo} of {filteredCrmRows.length} CRM records
          </div>
          <div className="w-full sm:w-auto">
            <div className="relative">
              <input
                type="text"
                value={searchTerm}
                onChange={(e) => {
                  setSearchTerm(e.target.value);
                  setPage(1);
                  setPageInput('1');
                }}
                placeholder="Search by CRM or campaign..."
                className="app-filter-search w-full sm:w-64 pl-9 pr-3"
              />
              <span className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-gray-400">
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none">
                  <path d="M21 21l-4.3-4.3" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
                  <circle cx="11" cy="11" r="7" stroke="currentColor" strokeWidth="2" />
                </svg>
              </span>
            </div>
          </div>
        </div>
        <div className="overflow-x-auto">
          <table className="app-table border-collapse">
            <thead>
              <tr className="bg-white border-b border-gray-200">
                <th>CRM ID</th>
                <th>CRM Name</th>
                <th>Campaign Name</th>
                <th className="text-right">No. Of Fields</th>
                <th className="text-center">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-200">
              {isLoading && (
                <tr>
                  <td className="text-gray-600" colSpan={5}>
                    Loading...
                  </td>
                </tr>
              )}
              {!isLoading && filteredCrmRows.length === 0 && (
                <tr>
                  <td className="text-gray-600" colSpan={5}>
                    No CRM details found
                  </td>
                </tr>
              )}
              {!isLoading &&
                paginatedCrmRows.map((row) => (
                  <tr key={row.crm_id} className="hover:bg-gray-50">
                    <td>{row.crm_id}</td>
                    <td className="font-medium text-gray-900">{row.crm_name}</td>
                    <td>{row.campaign_id ? campaignMap[row.campaign_id] || row.campaign_id : '-'}</td>
                    <td className="text-right">{row.no_of_fields}</td>
                    <td className="text-center">
                      <div className="flex items-center justify-center gap-1">
                        <button
                          type="button"
                          onClick={() => openEditForm(row)}
                          className="p-1 bg-green-600 text-white rounded-md hover:bg-green-700"
                          title="Edit"
                          aria-label="Edit CRM"
                        >
                          <PencilSquareIcon className="h-3.5 w-3.5 text-white/80" />
                        </button>
                        <button
                          type="button"
                          onClick={() => setDeleteTarget(row)}
                          className="p-1 bg-red-600 text-white rounded-md hover:bg-red-700"
                          title="Delete"
                          aria-label="Delete CRM"
                        >
                          <TrashIcon className="h-3.5 w-3.5 text-white/80" />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
            </tbody>
          </table>
        </div>
        <div className="px-4 py-3 border-t border-gray-200 flex flex-col gap-3 text-sm sm:flex-row sm:items-center sm:justify-between">
          <div className="text-gray-600">
            Showing {showingFrom}-{showingTo} of {filteredCrmRows.length} records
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

      {showForm && (
        <div
          className="fixed inset-0 z-[9999] flex items-center justify-center bg-black/40 px-4 py-4"
          onClick={() => setShowForm(false)}
        >
          <div
            className="w-full max-w-5xl max-h-[calc(100vh-32px)] overflow-y-auto bg-gray-100 rounded-xl shadow-xl border border-gray-300"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between px-4 py-4 border-b border-gray-200 bg-white">
              <h3 className="text-lg font-semibold text-gray-900">
                {editingCrm ? 'Edit CRM Detail' : 'Create CRM Detail'}
              </h3>
              <button
                type="button"
                onClick={() => setShowForm(false)}
                className="w-7 h-7 rounded-full bg-gray-100 hover:bg-gray-200 flex items-center justify-center text-gray-700"
                aria-label="Close"
              >
                ✕
              </button>
            </div>
            <form onSubmit={handleSubmit} className="p-4 space-y-4 text-sm">
              <div className="flex flex-wrap items-center gap-3">
                <label className="text-sm font-semibold text-gray-800">CRM Name :</label>
                <input
                  type="text"
                  value={formData.crm_name}
                  onChange={(e) => setFormData((prev) => ({ ...prev, crm_name: e.target.value }))}
                  className={`h-8 w-72 rounded-md border border-gray-400 bg-white px-2 text-sm shadow-sm focus:border-blue-500 focus:ring-blue-500 ${
                    errors.crm_name ? 'border-red-500' : ''
                  }`}
                />
                <label className="ml-4 text-sm font-semibold text-gray-800">Campaign :</label>
                <select
                  value={formData.campaign_id}
                  onChange={(e) => setFormData((prev) => ({ ...prev, campaign_id: e.target.value }))}
                  className="h-8 w-60 rounded-md border border-gray-400 bg-white px-2 text-sm shadow-sm focus:border-blue-500 focus:ring-blue-500"
                >
                  <option value="">Select campaign</option>
                  {campaigns.map((c) => (
                    <option key={c.campaign_id} value={c.campaign_id}>
                      {c.campaign_name || `Campaign #${c.campaign_id}`}
                    </option>
                  ))}
                </select>
                {errors.crm_name && <div className="text-xs text-red-600">{errors.crm_name}</div>}
              </div>

              <div className="border border-gray-400 bg-gray-200 rounded-md">
                <div className="px-3 py-2 text-xs font-semibold uppercase tracking-wide text-gray-800">
                  General CRM Fields
                </div>
                <div className="overflow-x-auto bg-white">
                  <table className="min-w-full text-xs border-collapse">
                    <thead className="bg-gray-100 text-gray-700">
                      <tr>
                        <th className="border border-gray-300 px-2 py-1 text-left">SNo</th>
                        <th className="border border-gray-300 px-2 py-1 text-center">Edit</th>
                        <th className="border border-gray-300 px-2 py-1 text-center">View</th>
                        <th className="border border-gray-300 px-2 py-1 text-center">Report</th>
                        <th className="border border-gray-300 px-2 py-1 text-center">Mandatory</th>
                        <th className="border border-gray-300 px-2 py-1 text-left">Label</th>
                        <th className="border border-gray-300 px-2 py-1 text-left">Type</th>
                        <th className="border border-gray-300 px-2 py-1 text-left">Options</th>
                      </tr>
                    </thead>
                    <tbody>
                      {generalFields.map((row, index) => (
                        <tr key={`general-${index}`} className="odd:bg-white even:bg-gray-50">
                          <td className="border border-gray-300 px-2 py-1">{index + 1}</td>
                          <td className="border border-gray-300 px-2 py-1 text-center">
                            <input
                              type="checkbox"
                              checked={row.edit}
                              onChange={(e) =>
                                setGeneralFields((prev) =>
                                  prev.map((item, idx) =>
                                    idx === index ? { ...item, edit: e.target.checked } : item
                                  )
                                )
                              }
                            />
                          </td>
                          <td className="border border-gray-300 px-2 py-1 text-center">
                            <input
                              type="checkbox"
                              checked={row.view}
                              onChange={(e) =>
                                setGeneralFields((prev) =>
                                  prev.map((item, idx) =>
                                    idx === index ? { ...item, view: e.target.checked } : item
                                  )
                                )
                              }
                            />
                          </td>
                          <td className="border border-gray-300 px-2 py-1 text-center">
                            <input
                              type="checkbox"
                              checked={row.report}
                              onChange={(e) =>
                                setGeneralFields((prev) =>
                                  prev.map((item, idx) =>
                                    idx === index ? { ...item, report: e.target.checked } : item
                                  )
                                )
                              }
                            />
                          </td>
                          <td className="border border-gray-300 px-2 py-1 text-center">
                            <input
                              type="checkbox"
                              checked={row.mandatory}
                              onChange={(e) =>
                                setGeneralFields((prev) =>
                                  prev.map((item, idx) =>
                                    idx === index ? { ...item, mandatory: e.target.checked } : item
                                  )
                                )
                              }
                            />
                          </td>
                          <td className="border border-gray-300 px-2 py-1">
                            <input
                              type="text"
                              value={row.label}
                              onChange={(e) =>
                                setGeneralFields((prev) =>
                                  prev.map((item, idx) =>
                                    idx === index ? { ...item, label: e.target.value } : item
                                  )
                                )
                              }
                              className="h-7 w-full rounded border border-gray-300 bg-white px-2"
                            />
                          </td>
                          <td className="border border-gray-300 px-2 py-1">
                            <select
                              value={row.type}
                              onChange={(e) =>
                                setGeneralFields((prev) =>
                                  prev.map((item, idx) =>
                                    idx === index ? { ...item, type: e.target.value } : item
                                  )
                                )
                              }
                              className="h-7 w-full rounded border border-gray-300 bg-white px-2"
                            >
                              <option value="Text">Text</option>
                              <option value="Select">Select</option>
                              <option value="Number">Number</option>
                              <option value="Date">Date</option>
                            </select>
                          </td>
                          <td className="border border-gray-300 px-2 py-1">
                            <input
                              type="text"
                              value={row.options}
                              onChange={(e) =>
                                setGeneralFields((prev) =>
                                  prev.map((item, idx) =>
                                    idx === index ? { ...item, options: e.target.value } : item
                                  )
                                )
                              }
                              className="h-7 w-full rounded border border-gray-300 bg-white px-2"
                              placeholder={row.type === 'Select' ? 'Option1,Option2' : ''}
                            />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <div className="flex items-center justify-end gap-2 px-3 py-2 bg-gray-100">
                  <button
                    type="button"
                    onClick={() => setGeneralFields((prev) => [...prev, buildRow()])}
                    className="px-4 py-1 bg-blue-600 text-white rounded-full text-xs hover:bg-blue-700"
                  >
                    Add
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      setGeneralFields((prev) => (prev.length > 1 ? prev.slice(0, -1) : prev))
                    }
                    className="px-4 py-1 bg-gray-700 text-white rounded-full text-xs hover:bg-gray-800"
                  >
                    Delete
                  </button>
                </div>
              </div>

              <div className="border border-gray-400 bg-gray-200 rounded-md">
                <div className="px-3 py-2 text-xs font-semibold uppercase tracking-wide text-gray-800">
                  CRM Fields
                </div>
                <div className="overflow-x-auto bg-white">
                  <table className="min-w-full text-xs border-collapse">
                    <thead className="bg-gray-100 text-gray-700">
                      <tr>
                        <th className="border border-gray-300 px-2 py-1 text-left">SNo</th>
                        <th className="border border-gray-300 px-2 py-1 text-center">Edit</th>
                        <th className="border border-gray-300 px-2 py-1 text-center">View</th>
                        <th className="border border-gray-300 px-2 py-1 text-center">Report</th>
                        <th className="border border-gray-300 px-2 py-1 text-center">Mandatory</th>
                        <th className="border border-gray-300 px-2 py-1 text-left">Label</th>
                        <th className="border border-gray-300 px-2 py-1 text-left">Type</th>
                        <th className="border border-gray-300 px-2 py-1 text-left">Options</th>
                      </tr>
                    </thead>
                    <tbody>
                      {crmFields.map((row, index) => (
                        <tr key={`crm-${index}`} className="odd:bg-white even:bg-gray-50">
                          <td className="border border-gray-300 px-2 py-1">{index + 1}</td>
                          <td className="border border-gray-300 px-2 py-1 text-center">
                            <input
                              type="checkbox"
                              checked={row.edit}
                              onChange={(e) =>
                                setCrmFields((prev) =>
                                  prev.map((item, idx) =>
                                    idx === index ? { ...item, edit: e.target.checked } : item
                                  )
                                )
                              }
                            />
                          </td>
                          <td className="border border-gray-300 px-2 py-1 text-center">
                            <input
                              type="checkbox"
                              checked={row.view}
                              onChange={(e) =>
                                setCrmFields((prev) =>
                                  prev.map((item, idx) =>
                                    idx === index ? { ...item, view: e.target.checked } : item
                                  )
                                )
                              }
                            />
                          </td>
                          <td className="border border-gray-300 px-2 py-1 text-center">
                            <input
                              type="checkbox"
                              checked={row.report}
                              onChange={(e) =>
                                setCrmFields((prev) =>
                                  prev.map((item, idx) =>
                                    idx === index ? { ...item, report: e.target.checked } : item
                                  )
                                )
                              }
                            />
                          </td>
                          <td className="border border-gray-300 px-2 py-1 text-center">
                            <input
                              type="checkbox"
                              checked={row.mandatory}
                              onChange={(e) =>
                                setCrmFields((prev) =>
                                  prev.map((item, idx) =>
                                    idx === index ? { ...item, mandatory: e.target.checked } : item
                                  )
                                )
                              }
                            />
                          </td>
                          <td className="border border-gray-300 px-2 py-1">
                            <input
                              type="text"
                              value={row.label}
                              onChange={(e) =>
                                setCrmFields((prev) =>
                                  prev.map((item, idx) =>
                                    idx === index ? { ...item, label: e.target.value } : item
                                  )
                                )
                              }
                              className="h-7 w-full rounded border border-gray-300 bg-white px-2"
                            />
                          </td>
                          <td className="border border-gray-300 px-2 py-1">
                            <select
                              value={row.type}
                              onChange={(e) =>
                                setCrmFields((prev) =>
                                  prev.map((item, idx) =>
                                    idx === index ? { ...item, type: e.target.value } : item
                                  )
                                )
                              }
                              className="h-7 w-full rounded border border-gray-300 bg-white px-2"
                            >
                              <option value="Text">Text</option>
                              <option value="Select">Select</option>
                              <option value="Number">Number</option>
                              <option value="Date">Date</option>
                            </select>
                          </td>
                          <td className="border border-gray-300 px-2 py-1">
                            <input
                              type="text"
                              value={row.options}
                              onChange={(e) =>
                                setCrmFields((prev) =>
                                  prev.map((item, idx) =>
                                    idx === index ? { ...item, options: e.target.value } : item
                                  )
                                )
                              }
                              className="h-7 w-full rounded border border-gray-300 bg-white px-2"
                              placeholder={row.type === 'Select' ? 'Option1,Option2' : ''}
                            />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <div className="flex items-center justify-end gap-2 px-3 py-2 bg-gray-100">
                  <button
                    type="button"
                    onClick={() => setCrmFields((prev) => [...prev, buildRow()])}
                    className="px-4 py-1 bg-blue-600 text-white rounded-full text-xs hover:bg-blue-700"
                  >
                    Add
                  </button>
                  <button
                    type="button"
                    onClick={() => setCrmFields((prev) => (prev.length > 1 ? prev.slice(0, -1) : prev))}
                    className="px-4 py-1 bg-gray-700 text-white rounded-full text-xs hover:bg-gray-800"
                  >
                    Delete
                  </button>
                </div>
              </div>

              {/* <div className="flex items-center gap-3">
                <label className="text-sm font-semibold text-gray-800">CRM Logo :</label>
                <input type="file" className="text-xs" />
              </div> */}

              <div className="flex items-center justify-center gap-4 pt-2">
              <button
                type="submit"
                className="px-6 py-2 rounded-md border border-emerald-200 bg-emerald-100 text-emerald-700 hover:bg-emerald-300"
                disabled={createMutation.isLoading || updateMutation.isLoading}
              >
                Save
              </button>
              <button
                type="button"
                onClick={() => setShowForm(false)}
                className="px-6 py-2 rounded-md border border-red-200 bg-red-100 text-red-700 hover:bg-red-300"
              >
                Cancel
              </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {deleteTarget && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 px-4"
          onClick={() => setDeleteTarget(null)}
        >
          <div
            className="w-full max-w-md bg-white rounded-xl shadow-xl border border-gray-200"
            onClick={(e) => e.stopPropagation()}
          >
            {/* <div className="flex items-center justify-between px-4 py-3 bg-gray-800 rounded-t-xl text-white">
              <h3 className="text-sm font-semibold tracking-wide">Delete CRM</h3>
              <button
                type="button"
                onClick={() => setDeleteTarget(null)}
                className="w-7 h-7 rounded-full bg-white/20 hover:bg-white/30 flex items-center justify-center"
                aria-label="Close"
              >
                ✕
              </button>
            </div> */}
            <div className="p-4 space-y-4 text-sm">
              <p className="text-gray-700">
                Delete CRM <span className="font-semibold">{deleteTarget.crm_name}</span>?
              </p>
              <div className="flex items-center justify-center gap-4">
                <button
                  type="button"
                  onClick={() => deleteMutation.mutate(deleteTarget.crm_id)}
                  className="px-6 py-2 rounded-md border border-red-200 bg-red-100 text-red-700 hover:bg-red-300"
                  disabled={deleteMutation.isLoading}
                >
                  Delete
                </button>
                <button
                  type="button"
                  onClick={() => setDeleteTarget(null)}
                  className="px-6 py-2 rounded-md border border-gray-200 bg-gray-100 text-gray-700 hover:bg-gray-300"
                >
                  Cancel
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

export default CRMFields;
