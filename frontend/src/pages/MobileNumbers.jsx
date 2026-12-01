import { useEffect, useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  uploadMobileNumbers,
  getMobileLists,
  getMobileListJobs,
  downloadMobileJobFile,
  deleteMobileJob,
  resetMobileList,
  resetMobileNumbersByJobs,
  updateMobileList,
  deleteMobileList,
  uploadMobileNumbersToList,
  uploadMobileNumbersPreview,
  commitMobileNumbersUpload,
} from '../services/mobileService';
import { getAllCampaigns } from '../services/campaignService';
import { getCRMDetails } from '../services/crmService';
import toast from 'react-hot-toast';
import MobileUploadForm from '../components/mobile/MobileUploadForm';
import ListUploadForm from '../components/mobile/ListUploadForm';
import ListMappingForm from '../components/mobile/ListMappingForm';
import StatusBadge from '../components/common/StatusBadge';
import { formatNumber } from '../utils/formatters';
import { getJobStatus } from '../services/mobileService';
import {
  PencilSquareIcon,
  TrashIcon,
  ArrowDownTrayIcon,
  ArrowPathIcon,
  ArrowUpTrayIcon,
} from '@heroicons/react/24/outline';

const MobileNumbers = () => {
  const queryClient = useQueryClient();
  const [uploadResult, setUploadResult] = useState(null);
  const [showForm, setShowForm] = useState(false);
  const [summaryJobId, setSummaryJobId] = useState(null);
  const [jobsTarget, setJobsTarget] = useState(null);
  const [selectedJobIds, setSelectedJobIds] = useState([]);
  const [uploadTarget, setUploadTarget] = useState(null);
  const [uploadStep, setUploadStep] = useState(1);
  const [uploadPreview, setUploadPreview] = useState(null);
  const [mappingDuplicateCheck, setMappingDuplicateCheck] = useState(false);
  const [mappingDupKeys, setMappingDupKeys] = useState({});
  const [editingList, setEditingList] = useState(null);
  const [deleteListTarget, setDeleteListTarget] = useState(null);
  const [listPage, setListPage] = useState(1);
  const [listPageInput, setListPageInput] = useState('1');
  const [listPageSize, setListPageSize] = useState(10);
  const [listSearchTerm, setListSearchTerm] = useState('');
  const [jobsPage, setJobsPage] = useState(1);
  const [jobsPageInput, setJobsPageInput] = useState('1');
  const [jobsPageSize, setJobsPageSize] = useState(10);
  const [jobsSearchTerm, setJobsSearchTerm] = useState('');
  const [listForm, setListForm] = useState({
    list_name: '',
    campaign_id: '',
    is_active: true,
    start_time: '00:00',
    end_time: '23:59',
    multiple_dialing: false,
  });

  const mutation = useMutation({
    mutationFn: uploadMobileNumbers,
    onSuccess: (data) => {
      toast.success('File uploaded successfully. Processing started.');
      setUploadResult(data);
      if (data?.job_id) {
        setSummaryJobId(data.job_id);
      }
    },
    onError: (error) => {
      toast.error(error.message || 'Failed to upload file');
    },
  });

  const handleSubmit = (formData) => {
    try {
      const listName = formData?.get?.('list_name');
      const campaignId = formData?.get?.('campaign_id');
      if (listNameExists(listName, campaignId)) {
        toast.error('List name already exists for this process');
        return;
      }
    } catch (e) {
      // ignore (non-FormData payload)
    }
    mutation.mutate(formData);
  };

  const { data: campaignsData } = useQuery({
    queryKey: ['campaigns'],
    queryFn: getAllCampaigns,
  });

  const campaigns = campaignsData?.campaigns || campaignsData?.active_campaigns || [];

  const { data: crmDetailsData } = useQuery({
    queryKey: ['crm-details'],
    queryFn: getCRMDetails,
  });

  const crmDetails = crmDetailsData?.crm_details || [];

  const { data: listData, isLoading: listLoading } = useQuery({
    queryKey: ['mobile-lists'],
    queryFn: getMobileLists,
    refetchInterval: 5000,
  });

  const lists = listData?.lists || [];
  const normalizeListName = (name) =>
    String(name ?? '')
      .trim()
      .replace(/\s+/g, ' ')
      .toLowerCase();

  const listNameExists = (candidateName, campaignId, excludeListId = null) => {
    const desired = normalizeListName(candidateName);
    if (!desired) return false;
    const cid = String(campaignId ?? '');
    return lists.some((item) => {
      if (excludeListId != null && String(item?.list_id) === String(excludeListId)) {
        return false;
      }
      if (String(item?.campaign_id ?? '') !== cid) {
        return false;
      }
      return normalizeListName(item?.list_name) === desired;
    });
  };
  const filteredLists = useMemo(() => {
    const term = listSearchTerm.trim().toLowerCase();
    if (!term) return lists;
    return lists.filter((item) => {
      const haystack = [
        item?.list_id,
        item?.list_name,
        item?.campaign_name,
        item?.campaign_id,
        item?.job_status,
        item?.is_active ? 'active' : 'inactive',
      ]
        .map((value) => String(value ?? '').toLowerCase())
        .join(' ');
      return haystack.includes(term);
    });
  }, [lists, listSearchTerm]);
  const listTotalPages = Math.max(1, Math.ceil(filteredLists.length / listPageSize));
  const safeListPage = Math.min(listPage, listTotalPages);
  const listStartIndex = (safeListPage - 1) * listPageSize;
  const paginatedLists = useMemo(
    () => filteredLists.slice(listStartIndex, listStartIndex + listPageSize),
    [filteredLists, listStartIndex, listPageSize]
  );
  const listShowingFrom = filteredLists.length === 0 ? 0 : listStartIndex + 1;
  const listShowingTo = Math.min(listStartIndex + listPageSize, filteredLists.length);

  const deleteListMutation = useMutation({
    mutationFn: deleteMobileList,
    onSuccess: () => {
      toast.success('List deleted successfully');
      queryClient.invalidateQueries(['mobile-lists']);
    },
    onError: (error) => {
      toast.error(error.message || 'Failed to delete list');
    },
  });

  const updateListMutation = useMutation({
    mutationFn: ({ listId, payload }) => updateMobileList(listId, payload),
    onSuccess: () => {
      toast.success('List updated successfully');
      queryClient.invalidateQueries(['mobile-lists']);
      setEditingList(null);
    },
    onError: (error) => {
      toast.error(error.message || 'Failed to update list');
    },
  });

  const handleDeleteList = (list) => {
    setDeleteListTarget(list);
  };

  const handleDownloadJob = async (jobId) => {
    try {
      const response = await downloadMobileJobFile(jobId);
      const blob = response.data;
      const contentDisposition = response.headers?.['content-disposition'] || '';
      const match = contentDisposition.match(/filename="?([^"]+)"?/);
      const filename = match ? match[1] : `job_${jobId}.csv`;
      const url = window.URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.URL.revokeObjectURL(url);
    } catch (error) {
      toast.error(error.message || 'Failed to download file');
    }
  };

  const handleDownloadList = (jobId) => {
    handleDownloadJob(jobId);
  };

  const handleEditList = (list) => {
    setEditingList(list);
    setListForm({
      list_name: list.list_name || '',
      campaign_id: list.campaign_id || '',
      is_active: Boolean(list.is_active),
      start_time: list.start_time || '00:00',
      end_time: list.end_time || '23:59',
      multiple_dialing: Boolean(list.multiple_dialing),
    });
  };

  const { data: jobsData, isLoading: jobsLoading } = useQuery({
    queryKey: ['mobile-list-jobs', jobsTarget?.list_id],
    queryFn: () => getMobileListJobs(jobsTarget.list_id),
    enabled: Boolean(jobsTarget?.list_id),
  });
  const jobs = jobsData?.jobs || [];
  const filteredJobs = useMemo(() => {
    const term = jobsSearchTerm.trim().toLowerCase();
    if (!term) return jobs;
    return jobs.filter((job) => {
      const haystack = [
        job?.job_id,
        job?.status,
        job?.queue,
      ]
        .map((value) => String(value ?? '').toLowerCase())
        .join(' ');
      return haystack.includes(term);
    });
  }, [jobs, jobsSearchTerm]);
  const jobsTotalPages = Math.max(1, Math.ceil(filteredJobs.length / jobsPageSize));
  const safeJobsPage = Math.min(jobsPage, jobsTotalPages);
  const jobsStartIndex = (safeJobsPage - 1) * jobsPageSize;
  const paginatedJobs = useMemo(
    () => filteredJobs.slice(jobsStartIndex, jobsStartIndex + jobsPageSize),
    [filteredJobs, jobsStartIndex, jobsPageSize]
  );
  const jobsShowingFrom = filteredJobs.length === 0 ? 0 : jobsStartIndex + 1;
  const jobsShowingTo = Math.min(jobsStartIndex + jobsPageSize, filteredJobs.length);

  useEffect(() => {
    if (listPage > listTotalPages) {
      setListPage(listTotalPages);
      setListPageInput(String(listTotalPages));
    }
  }, [listPage, listTotalPages]);

  useEffect(() => {
    if (jobsPage > jobsTotalPages) {
      setJobsPage(jobsTotalPages);
      setJobsPageInput(String(jobsTotalPages));
    }
  }, [jobsPage, jobsTotalPages]);

  useEffect(() => {
    setJobsPage(1);
    setJobsPageInput('1');
  }, [jobsTarget?.list_id]);

  const resetMutation = useMutation({
    mutationFn: resetMobileNumbersByJobs,
    onSuccess: () => {
      toast.success('Mobile numbers reset successfully');
      queryClient.invalidateQueries(['mobile-lists']);
      queryClient.invalidateQueries(['mobile-list-jobs', jobsTarget?.list_id]);
    },
    onError: (error) => {
      toast.error(error.message || 'Failed to reset mobile numbers');
    },
  });

  const deleteJobMutation = useMutation({
    mutationFn: ({ jobId, listId }) => deleteMobileJob(jobId, listId),
    onSuccess: () => {
      toast.success('Job deleted successfully');
      queryClient.invalidateQueries(['mobile-lists']);
      queryClient.invalidateQueries(['mobile-list-jobs', jobsTarget?.list_id]);
    },
    onError: (error) => {
      toast.error(error.message || 'Failed to delete job');
    },
  });

  const uploadToListMutation = useMutation({
    mutationFn: ({ listId, formData }) => uploadMobileNumbersToList(listId, formData),
    onSuccess: (data) => {
      toast.success('File uploaded successfully. Processing started.');
      queryClient.invalidateQueries(['mobile-lists']);
      queryClient.invalidateQueries(['mobile-list-jobs', uploadTarget?.list_id]);
      setUploadTarget(null);
      setUploadStep(1);
      setUploadPreview(null);
      if (data?.job_id) {
        setSummaryJobId(data.job_id);
      }
    },
    onError: (error) => {
      toast.error(error.message || 'Failed to upload file');
    },
  });

  const previewUploadMutation = useMutation({
    mutationFn: ({ listId, formData }) => uploadMobileNumbersPreview(listId, formData),
    onSuccess: (data) => {
      setUploadPreview(data);
      setUploadStep(2);
    },
    onError: (error) => {
      toast.error(error.message || 'Failed to preview file');
    },
  });

  const commitUploadMutation = useMutation({
    mutationFn: ({ listId, formData }) => commitMobileNumbersUpload(listId, formData),
    onSuccess: (data) => {
      toast.success('File uploaded successfully. Processing started.');
      queryClient.invalidateQueries(['mobile-lists']);
      queryClient.invalidateQueries(['mobile-list-jobs', uploadTarget?.list_id]);
      setUploadTarget(null);
      setUploadStep(1);
      setUploadPreview(null);
      if (data?.job_id) {
        setSummaryJobId(data.job_id);
      }
    },
    onError: (error) => {
      toast.error(error.message || 'Failed to upload file');
    },
  });

  const { data: summaryJob } = useQuery({
    queryKey: ['mobile-upload-summary', summaryJobId],
    queryFn: () => getJobStatus(summaryJobId),
    enabled: Boolean(summaryJobId),
    refetchInterval: (query) => {
      const data = query?.state?.data;
      const status = String(data?.status || '').toLowerCase();
      if (status === 'completed' || status === 'failed') return false;
      return 2000;
    },
  });

  return (
    <div className="space-y-6">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h2 className="app-page-title">List Upload</h2>
          <p className="app-page-subtitle">
            Upload list data and monitor processing progress
          </p>
        </div>
        <button
          type="button"
          onClick={() => setShowForm(true)}
          className="app-btn-primary"
        >
          + Create New List
        </button>
      </div>

      {showForm && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 px-4"
          onClick={() => setShowForm(false)}
        >
          <div
            className="w-full max-w-2xl bg-white rounded-2xl shadow-xl border border-gray-200 overflow-hidden"
            onClick={(e) => e.stopPropagation()}
          >
              <div className="flex items-center justify-between px-4 py-4 border-b border-gray-200 bg-white">
                <h3 className="text-lg font-semibold text-gray-900">Add List</h3>
                <button
                  type="button"
                  onClick={() => setShowForm(false)}
                  className="w-7 h-7 rounded-full bg-gray-100 hover:bg-gray-200 flex items-center justify-center text-gray-700"
                  aria-label="Close"
                >
                  ✕
                </button>
              </div>
              <div className="p-4 sm:p-6 bg-[#F8FAFC]">
                <MobileUploadForm
                  onSubmit={handleSubmit}
                  loading={mutation.isPending}
                  campaigns={campaigns}
                  onCancel={() => setShowForm(false)}
                />
              </div>
            </div>
          </div>
        )}

      <div className="bg-white shadow rounded-lg overflow-hidden border border-gray-200">
        <div className="px-4 py-3 flex flex-col gap-3 border-b border-gray-200 sm:flex-row sm:items-center sm:justify-between">
          <div className="text-xs text-gray-600">
            Showing {listShowingFrom}-{listShowingTo} of {filteredLists.length} lists
          </div>
          <div className="w-full sm:w-auto">
            <div className="relative">
              <input
                type="text"
                value={listSearchTerm}
                onChange={(e) => {
                  setListSearchTerm(e.target.value);
                  setListPage(1);
                  setListPageInput('1');
                }}
                placeholder="Search by list or campaign..."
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
                <th>Sno</th>
                <th>List ID</th>
                <th>List Name</th>
                <th>Campaign</th>
                <th className="text-center">Active</th>
                <th className="text-center">Progress</th>
                <th className="text-center">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-200">
              {listLoading && (
                <tr>
                  <td className="text-gray-600" colSpan={7}>
                    Loading lists...
                  </td>
                </tr>
              )}
              {!listLoading && filteredLists.length === 0 && (
                <tr>
                  <td className="text-gray-600" colSpan={7}>
                    No lists found
                  </td>
                </tr>
              )}
              {!listLoading &&
                paginatedLists.map((item, index) => {
                  const total = Number(item.total_records || 0);
                  const done =
                    Number(item.inserted_count || 0) +
                    Number(item.failed_count || 0) +
                    Number(item.skipped_count || 0);
                  const percent = total > 0 ? Math.min(100, Math.round((done / total) * 100)) : 0;
                  const showProgress = item.job_status === 'processing';
                  return (
                    <tr key={item.list_id} className="hover:bg-gray-50">
                      <td>{listStartIndex + index + 1}</td>
                      <td>{item.list_id}</td>
                      <td className="font-medium text-gray-900">{item.list_name}</td>
                      <td>{item.campaign_name || item.campaign_id || '-'}</td>
                      <td className="text-center">{item.is_active ? 'Y' : 'N'}</td>
                      <td className="text-center">
                        {showProgress ? (
                          <div className="flex items-center gap-2">
                            <div className="w-full bg-gray-200 rounded-full h-1.5">
                              <div
                                className="bg-emerald-500 h-1.5 rounded-full"
                                style={{ width: `${percent}%` }}
                              ></div>
                            </div>
                            <span className="text-[10px] text-gray-600 w-10 text-right">
                              {percent}%
                            </span>
                          </div>
                        ) : (
                          <span className="text-[10px] text-gray-400">-</span>
                        )}
                      </td>
                      <td className="text-center">
                        <div className="flex items-center justify-center gap-1">
                          <button
                            onClick={() => handleEditList(item)}
                            className="p-1 bg-green-600 text-white rounded-md hover:bg-green-700"
                            title="Edit"
                            aria-label="Edit list"
                          >
                            <PencilSquareIcon className="h-3.5 w-3.5 text-white/80" />
                          </button>
                          <button
                            onClick={() => setJobsTarget(item)}
                            className="p-1 bg-gray-600 text-white rounded-md hover:bg-gray-700"
                            title="Reset / Jobs"
                            aria-label="Reset list"
                          >
                            <ArrowPathIcon className="h-3.5 w-3.5 text-white/80" />
                          </button>
                          <button
                            onClick={() => handleDeleteList(item)}
                            className="p-1 bg-red-600 text-white rounded-md hover:bg-red-700"
                            title="Delete"
                            aria-label="Delete list"
                          >
                            <TrashIcon className="h-3.5 w-3.5 text-white/80" />
                          </button>
                          <button
                            onClick={() => {
                              setUploadTarget(item);
                              setUploadStep(1);
                              setUploadPreview(null);
                            }}
                            className="p-1 bg-green-600 text-white rounded-md hover:bg-green-700"
                            title="Upload"
                            aria-label="Upload to list"
                          >
                            <ArrowUpTrayIcon className="h-3.5 w-3.5 text-white/80" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
            </tbody>
          </table>
        </div>
        <div className="px-4 py-3 border-t border-gray-200 flex flex-col gap-3 text-sm sm:flex-row sm:items-center sm:justify-between">
          <div className="text-gray-600">
            Showing {listShowingFrom}-{listShowingTo} of {filteredLists.length} records
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <div className="text-gray-600">Page {safeListPage} of {listTotalPages}</div>
            <div className="flex items-center gap-2">
              <span className="text-gray-500">Go to page:</span>
              <input
                type="number"
                min="1"
                max={listTotalPages}
                value={listPageInput}
                onChange={(e) => setListPageInput(e.target.value)}
                onBlur={() => {
                  const next = Math.min(listTotalPages, Math.max(1, Number(listPageInput) || 1));
                  setListPage(next);
                  setListPageInput(String(next));
                }}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') {
                    const next = Math.min(listTotalPages, Math.max(1, Number(listPageInput) || 1));
                    setListPage(next);
                    setListPageInput(String(next));
                  }
                }}
                className="w-16 rounded-md border border-gray-300 px-2 py-1 text-sm"
              />
            </div>
            <select
              value={listPageSize}
              onChange={(e) => {
                setListPageSize(Number(e.target.value));
                setListPage(1);
                setListPageInput('1');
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
                  setListPage(1);
                  setListPageInput('1');
                }}
                disabled={safeListPage <= 1}
                className="px-2 py-1 rounded border border-gray-300 disabled:opacity-50"
              >
                «
              </button>
              <button
                type="button"
                onClick={() => {
                  setListPage((prev) => Math.max(1, prev - 1));
                  setListPageInput((prev) => String(Math.max(1, Number(prev) - 1)));
                }}
                disabled={safeListPage <= 1}
                className="px-2 py-1 rounded border border-gray-300 disabled:opacity-50"
              >
                ‹
              </button>
              <button
                type="button"
                onClick={() => {
                  setListPage((prev) => Math.min(listTotalPages, prev + 1));
                  setListPageInput((prev) => String(Math.min(listTotalPages, Number(prev) + 1)));
                }}
                disabled={safeListPage >= listTotalPages}
                className="px-2 py-1 rounded border border-gray-300 disabled:opacity-50"
              >
                ›
              </button>
              <button
                type="button"
                onClick={() => {
                  setListPage(listTotalPages);
                  setListPageInput(String(listTotalPages));
                }}
                disabled={safeListPage >= listTotalPages}
                className="px-2 py-1 rounded border border-gray-300 disabled:opacity-50"
              >
                »
              </button>
            </div>
          </div>
        </div>
      </div>

      {uploadTarget && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 px-4"
          onClick={() => {
            setUploadTarget(null);
            setUploadStep(1);
            setUploadPreview(null);
          }}
        >
          <div
            className="w-full max-w-2xl bg-white rounded-2xl shadow-xl border border-gray-200 overflow-hidden"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between px-4 py-4 border-b border-gray-200 bg-white">
              <h3 className="text-lg font-semibold text-gray-900">List Upload</h3>
              {uploadStep === 2 && (
                <label className="ml-auto mr-3 flex items-center gap-2 text-xs text-gray-600">
                  <input
                    type="checkbox"
                    className="h-4 w-4 rounded border-gray-300 text-blue-600 focus:ring-blue-200"
                    checked={mappingDuplicateCheck}
                    onChange={(e) => {
                      const checked = e.target.checked;
                      setMappingDuplicateCheck(checked);
                      if (!checked) {
                        setMappingDupKeys({});
                      }
                    }}
                  />
                  Check Duplicate
                </label>
              )}
              <button
                type="button"
                onClick={() => {
                  setUploadTarget(null);
                  setUploadStep(1);
                  setUploadPreview(null);
                  setMappingDuplicateCheck(false);
                  setMappingDupKeys({});
                }}
                className="w-7 h-7 rounded-full bg-gray-100 hover:bg-gray-200 flex items-center justify-center text-gray-700"
                aria-label="Close"
              >
                ✕
              </button>
            </div>
            <div className="p-4 sm:p-6 bg-[#F8FAFC]">
              {uploadStep === 1 ? (
                <ListUploadForm
                  list={uploadTarget}
                  onNext={(formData) =>
                    previewUploadMutation.mutate({ listId: uploadTarget.list_id, formData })
                  }
                  loading={previewUploadMutation.isLoading}
                  onCancel={() => {
                    setUploadTarget(null);
                    setUploadStep(1);
                    setUploadPreview(null);
                    setMappingDuplicateCheck(false);
                    setMappingDupKeys({});
                  }}
                />
              ) : (
                <ListMappingForm
                  preview={uploadPreview}
                  onBack={() => setUploadStep(1)}
                  duplicateCheck={mappingDuplicateCheck}
                  dupKeys={mappingDupKeys}
                  onDuplicateCheckChange={(checked) => setMappingDuplicateCheck(checked)}
                  onDupKeyChange={(col, checked) =>
                    setMappingDupKeys((prev) => ({ ...prev, [col]: checked }))
                  }
                  fieldOptions={[
                    'Mobile Number',
                    ...(() => {
                      const crm = crmDetails.find(
                        (item) => String(item.campaign_id) === String(uploadTarget?.campaign_id)
                      );
                      const general = crm?.general_json_fields?.fields || [];
                      const crmFields = crm?.crm_json_fields?.fields || [];
                      const labels = [...general, ...crmFields]
                        .map((f) => f?.label)
                        .filter(Boolean);
                      return Array.from(new Set(labels));
                    })(),
                  ]}
                  onContinue={({ mobileColumn, duplicateCheck, mapping }) => {
                    if (!uploadPreview?.temp_file) {
                      toast.error('Missing upload reference');
                      return;
                    }
                    const formData = new FormData();
                    formData.append('temp_file', uploadPreview.temp_file);
                    formData.append('file_name', uploadPreview.file_name || 'upload.csv');
                    formData.append('mobile_column', mobileColumn || '');
                    formData.append('duplicate_check', String(mappingDuplicateCheck));
                    formData.append('mapping', JSON.stringify(mapping || {}));
                    commitUploadMutation.mutate({ listId: uploadTarget.list_id, formData });
                  }}
                  loading={commitUploadMutation.isLoading}
                />
              )}
            </div>
          </div>
        </div>
      )}

      {jobsTarget && (
        <div
          className="fixed inset-0 z-50 flex items-start sm:items-center justify-center bg-black/40 px-4 py-4 sm:px-6 sm:py-8 overflow-y-auto"
          onClick={() => {
            setJobsTarget(null);
            setSelectedJobIds([]);
          }}
        >
          <div
            className="w-full max-w-3xl bg-white rounded-2xl shadow-xl border border-gray-200 overflow-hidden"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between px-4 py-4 border-b border-gray-200 bg-white">
              <div className="text-lg font-semibold text-gray-900">
                List Reset
                <span className="ml-4 text-xs font-normal">
                  List ID : {jobsTarget.list_id}
                </span>
                <span className="ml-4 text-xs font-normal">
                  List Name : {jobsTarget.list_name}
                </span>
                <span className="ml-4 text-xs font-normal">
                  Process : {jobsTarget.campaign_name || jobsTarget.campaign_id}
                </span>
              </div>
              <button
                type="button"
                onClick={() => {
                  setJobsTarget(null);
                  setSelectedJobIds([]);
                }}
                className="w-7 h-7 rounded-full bg-gray-100 hover:bg-gray-200 flex items-center justify-center text-gray-700"
                aria-label="Close"
              >
                ✕
              </button>
            </div>
            <div className="p-4 sm:p-6 bg-[#F8FAFC]">
              <div className="mb-3 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                <div className="text-xs text-gray-600">
                  Showing {jobsShowingFrom}-{jobsShowingTo} of {filteredJobs.length} jobs
                </div>
                <div className="w-full sm:w-auto">
                  <div className="relative">
                    <input
                      type="text"
                      value={jobsSearchTerm}
                      onChange={(e) => {
                        setJobsSearchTerm(e.target.value);
                        setJobsPage(1);
                        setJobsPageInput('1');
                      }}
                      placeholder="Search jobs..."
                      className="app-filter-search w-full sm:w-56 pl-9 pr-3"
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
              <div className="overflow-x-auto border border-gray-200 rounded-lg">
                <table className="app-table border-collapse">
                  <thead>
                    <tr className="bg-white border-b border-gray-200">
                      <th className="text-center">Select</th>
                      <th>Sno</th>
                      <th>Job ID</th>
                      <th>Status</th>
                      <th className="text-right">Queue</th>
                      <th className="text-center">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-gray-200">
                    {jobsLoading && (
                      <tr>
                        <td className="text-gray-500" colSpan={6}>
                          Loading jobs...
                        </td>
                      </tr>
                    )}
                    {!jobsLoading && filteredJobs.length === 0 && (
                      <tr>
                        <td className="text-gray-500" colSpan={6}>
                          No jobs found
                        </td>
                      </tr>
                    )}
                    {!jobsLoading &&
                      paginatedJobs.map((job, index) => (
                        <tr key={job.job_id} className="hover:bg-gray-50">
                          <td className="text-center">
                            <input
                              type="checkbox"
                              className="h-3.5 w-3.5"
                              checked={selectedJobIds.includes(job.job_id)}
                              onChange={(e) => {
                                setSelectedJobIds((prev) =>
                                  e.target.checked
                                    ? [...prev, job.job_id]
                                    : prev.filter((id) => id !== job.job_id)
                                );
                              }}
                            />
                          </td>
                          <td>{jobsStartIndex + index + 1}</td>
                          <td>{job.job_id}</td>
                          <td>
                            <StatusBadge status={job.status || 'processing'} />
                          </td>
                          <td className="text-right">{formatNumber(job.queue || 0)}</td>
                          <td className="text-center">
                            <div className="flex items-center justify-center gap-1">
                              <button
                                onClick={() => handleDownloadList(job.job_id)}
                                className="p-1 bg-emerald-600 text-white rounded-md hover:bg-emerald-700"
                                title="Download"
                                aria-label="Download job file"
                              >
                                <ArrowDownTrayIcon className="h-3.5 w-3.5 text-white/80" />
                              </button>
                              <button
                                onClick={() =>
                                  deleteJobMutation.mutate({
                                    jobId: job.job_id,
                                    listId: jobsTarget?.list_id,
                                  })
                                }
                                className="p-1 bg-red-600 text-white rounded-md hover:bg-red-700"
                                title="Delete"
                                aria-label="Delete job"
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
              <div className="mt-3 px-1 flex flex-col gap-3 text-sm sm:flex-row sm:items-center sm:justify-between">
                <div className="text-gray-600">
                  Showing {jobsShowingFrom}-{jobsShowingTo} of {filteredJobs.length} records
                </div>
                <div className="flex flex-wrap items-center gap-3">
                  <div className="text-gray-600">Page {safeJobsPage} of {jobsTotalPages}</div>
                  <div className="flex items-center gap-2">
                    <span className="text-gray-500">Go to page:</span>
                    <input
                      type="number"
                      min="1"
                      max={jobsTotalPages}
                      value={jobsPageInput}
                      onChange={(e) => setJobsPageInput(e.target.value)}
                      onBlur={() => {
                        const next = Math.min(jobsTotalPages, Math.max(1, Number(jobsPageInput) || 1));
                        setJobsPage(next);
                        setJobsPageInput(String(next));
                      }}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') {
                          const next = Math.min(jobsTotalPages, Math.max(1, Number(jobsPageInput) || 1));
                          setJobsPage(next);
                          setJobsPageInput(String(next));
                        }
                      }}
                      className="w-16 rounded-md border border-gray-300 px-2 py-1 text-sm"
                    />
                  </div>
                  <select
                    value={jobsPageSize}
                    onChange={(e) => {
                      setJobsPageSize(Number(e.target.value));
                      setJobsPage(1);
                      setJobsPageInput('1');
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
                        setJobsPage(1);
                        setJobsPageInput('1');
                      }}
                      disabled={safeJobsPage <= 1}
                      className="px-2 py-1 rounded border border-gray-300 disabled:opacity-50"
                    >
                      «
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setJobsPage((prev) => Math.max(1, prev - 1));
                        setJobsPageInput((prev) => String(Math.max(1, Number(prev) - 1)));
                      }}
                      disabled={safeJobsPage <= 1}
                      className="px-2 py-1 rounded border border-gray-300 disabled:opacity-50"
                    >
                      ‹
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setJobsPage((prev) => Math.min(jobsTotalPages, prev + 1));
                        setJobsPageInput((prev) => String(Math.min(jobsTotalPages, Number(prev) + 1)));
                      }}
                      disabled={safeJobsPage >= jobsTotalPages}
                      className="px-2 py-1 rounded border border-gray-300 disabled:opacity-50"
                    >
                      ›
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setJobsPage(jobsTotalPages);
                        setJobsPageInput(String(jobsTotalPages));
                      }}
                      disabled={safeJobsPage >= jobsTotalPages}
                      className="px-2 py-1 rounded border border-gray-300 disabled:opacity-50"
                    >
                      »
                    </button>
                  </div>
                </div>
              </div>
              <div className="mt-4 flex items-center justify-center gap-4">
                <button
                  type="button"
                  onClick={() => {
                    if (selectedJobIds.length === 0) {
                      toast.error('Select at least one job');
                      return;
                    }
                    resetMutation.mutate(selectedJobIds);
                  }}
                  className="px-6 py-2 rounded-md border border-emerald-200 bg-emerald-100 text-emerald-700 hover:bg-emerald-300"
                  disabled={resetMutation.isLoading}
                >
                  RESET
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setJobsTarget(null);
                    setSelectedJobIds([]);
                  }}
                  className="px-6 py-2 rounded-md border border-red-200 bg-red-100 text-red-700 hover:bg-red-300"
                >
                  CANCEL
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {editingList && (
        <div
          className="fixed inset-0 z-50 flex items-start sm:items-center justify-center bg-black/40 px-4 py-4 sm:px-6 sm:py-8 overflow-y-auto"
          onClick={() => setEditingList(null)}
        >
          <div
            className="w-full max-w-xl bg-white rounded-2xl shadow-xl border border-gray-200 overflow-hidden"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between px-4 py-4 border-b border-gray-200 bg-white">
              <h3 className="text-lg font-semibold text-gray-900">Edit List</h3>
              <button
                type="button"
                onClick={() => setEditingList(null)}
                className="w-7 h-7 rounded-full bg-gray-100 hover:bg-gray-200 flex items-center justify-center text-gray-700"
                aria-label="Close"
              >
                ✕
              </button>
            </div>
            <div className="p-4 sm:p-6 space-y-4 bg-[#F8FAFC]">
              <div className="flex items-center gap-3">
                <label className="w-32 text-sm font-medium text-gray-700">List Name</label>
                <span className="text-gray-400">:</span>
                <input
                  type="text"
                  className="flex-1 rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm text-gray-800 shadow-sm focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
                  value={listForm.list_name}
                  onChange={(e) => setListForm((prev) => ({ ...prev, list_name: e.target.value }))}
                />
              </div>
              <div className="flex items-center gap-3">
                <label className="w-32 text-sm font-medium text-gray-700">Process</label>
                <span className="text-gray-400">:</span>
                <select
                  className="flex-1 rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm text-gray-800 shadow-sm focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
                  value={listForm.campaign_id}
                  onChange={(e) => setListForm((prev) => ({ ...prev, campaign_id: e.target.value }))}
                >
                  <option value="">Select campaign</option>
                  {campaigns.map((c) => (
                    <option key={c.campaign_id} value={c.campaign_id}>
                      {c.campaign_name || `Campaign #${c.campaign_id}`}
                    </option>
                  ))}
                </select>
              </div>
              <div className="flex items-center gap-3">
                <label className="w-32 text-sm font-medium text-gray-700">Active</label>
                <span className="text-gray-400">:</span>
                <select
                  className="flex-1 rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm text-gray-800 shadow-sm focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
                  value={String(listForm.is_active)}
                  onChange={(e) => setListForm((prev) => ({ ...prev, is_active: e.target.value === 'true' }))}
                >
                  <option value="true">Y</option>
                  <option value="false">N</option>
                </select>
              </div>
              <div className="flex items-center gap-3">
                <label className="w-32 text-sm font-medium text-gray-700">Start Time</label>
                <span className="text-gray-400">:</span>
                <input
                  type="time"
                  className="flex-1 rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm text-gray-800 shadow-sm focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
                  value={listForm.start_time}
                  onChange={(e) => setListForm((prev) => ({ ...prev, start_time: e.target.value }))}
                />
              </div>
              <div className="flex items-center gap-3">
                <label className="w-32 text-sm font-medium text-gray-700">End Time</label>
                <span className="text-gray-400">:</span>
                <input
                  type="time"
                  className="flex-1 rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm text-gray-800 shadow-sm focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
                  value={listForm.end_time}
                  onChange={(e) => setListForm((prev) => ({ ...prev, end_time: e.target.value }))}
                />
              </div>
              <div className="flex items-center gap-3">
                <label className="w-32 text-sm font-medium text-gray-700">Multiple Dialing</label>
                <span className="text-gray-400">:</span>
                <select
                  className="flex-1 rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm text-gray-800 shadow-sm focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
                  value={String(listForm.multiple_dialing)}
                  onChange={(e) => setListForm((prev) => ({ ...prev, multiple_dialing: e.target.value === 'true' }))}
                >
                  <option value="false">No</option>
                  <option value="true">Yes</option>
                </select>
              </div>
              <div className="flex items-center justify-center gap-4 pt-2">
                <button
                  type="button"
                  onClick={() => {
                    if (
                      listNameExists(
                        listForm?.list_name,
                        listForm?.campaign_id,
                        editingList?.list_id
                      )
                    ) {
                      toast.error('List name already exists for this process');
                      return;
                    }
                    updateListMutation.mutate({
                      listId: editingList.list_id,
                      payload: listForm,
                    });
                  }}
                  className="px-6 py-2 rounded-md border border-emerald-200 bg-emerald-100 text-emerald-700 hover:bg-emerald-300"
                  disabled={updateListMutation.isLoading}
                >
                  SAVE
                </button>
                <button
                  type="button"
                  onClick={() => setEditingList(null)}
                  className="px-6 py-2 rounded-md border border-red-200 bg-red-100 text-red-700 hover:bg-red-300"
                >
                  CANCEL
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {deleteListTarget && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 px-4"
          onClick={() => setDeleteListTarget(null)}
        >
          <div
            className="w-full max-w-md bg-white rounded-xl shadow-xl border border-gray-200"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="px-4 py-4 border-b border-gray-200 bg-white">
              <h3 className="text-lg font-semibold text-gray-900">Delete List</h3>
            </div>
            <div className="p-4 text-sm text-gray-700">
              Are you sure you want to delete{' '}
              <span className="font-medium text-gray-900">
                {deleteListTarget.list_name}
              </span>
              ? This will remove all jobs and numbers.
            </div>
            <div className="px-4 pb-4 flex items-center justify-end gap-3">
              <button
                type="button"
                onClick={() => setDeleteListTarget(null)}
                className="px-4 py-2 border border-gray-300 rounded-md text-gray-700 hover:bg-gray-50"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={() => {
                  deleteListMutation.mutate(deleteListTarget.list_id);
                  setDeleteListTarget(null);
                }}
                className="px-4 py-2 rounded-md border border-red-200 bg-red-100 text-red-700 hover:bg-red-300"
              >
                Delete
              </button>
            </div>
          </div>
        </div>
      )}

      {summaryJobId && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 px-4"
          onClick={() => setSummaryJobId(null)}
        >
          <div
            className="w-full max-w-md bg-white rounded-2xl shadow-xl border border-gray-200 overflow-hidden"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between px-4 py-4 border-b border-gray-200 bg-white">
              <h3 className="text-lg font-semibold text-gray-900">Upload Summary</h3>
              <button
                type="button"
                onClick={() => setSummaryJobId(null)}
                className="w-7 h-7 rounded-full bg-gray-100 hover:bg-gray-200 flex items-center justify-center text-gray-700"
                aria-label="Close"
              >
                ✕
              </button>
            </div>
            <div className="p-4 text-sm text-gray-700 space-y-2">
              <div className="flex justify-between">
                <span className="text-gray-600">Job ID</span>
                <span className="font-medium">{summaryJobId}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-gray-600">Status</span>
                <span className="font-medium">{summaryJob?.status || 'processing'}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-gray-600">Total Rows</span>
                <span className="font-medium">{formatNumber(summaryJob?.total_records || 0)}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-gray-600">Valid</span>
                <span className="font-medium">{formatNumber(summaryJob?.valid_mobile_numbers || 0)}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-gray-600">Invalid</span>
                <span className="font-medium">{formatNumber(summaryJob?.invalid_mobile_numbers || 0)}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-gray-600">Duplicates (Skipped)</span>
                <span className="font-medium">{formatNumber(summaryJob?.skipped_count || 0)}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-gray-600">Added</span>
                <span className="font-medium">{formatNumber(summaryJob?.inserted_count || 0)}</span>
              </div>
            </div>
            <div className="px-4 pb-4 flex items-center justify-end">
              <button
                type="button"
                onClick={() => setSummaryJobId(null)}
                className="px-4 py-2 rounded-md border border-gray-300 text-gray-700 hover:bg-gray-50"
              >
                Close
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

export default MobileNumbers;
