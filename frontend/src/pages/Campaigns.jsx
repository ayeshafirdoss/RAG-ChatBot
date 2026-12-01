import { useState, useEffect } from 'react';
import { createPortal } from 'react-dom';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import {
  startCampaign,
  stopCampaign,
  getAllCampaigns,
  createCampaign,
  updateCampaign,
  deleteCampaign,
} from '../services/campaignService';
import { listVendors } from '../services/vendorService';
import toast from 'react-hot-toast';
import CampaignList from '../components/campaigns/CampaignList';
import CampaignCreateForm from '../components/campaigns/CampaignCreateForm';

const Campaigns = () => {
  const queryClient = useQueryClient();
  const [showCreateForm, setShowCreateForm] = useState(false);
  const [editingCampaign, setEditingCampaign] = useState(null);
  const [deleteTarget, setDeleteTarget] = useState(null);

  const { data: campaigns, isLoading } = useQuery({
    queryKey: ['campaigns'],
    queryFn: getAllCampaigns,
    refetchInterval: 2000,
    staleTime: 0,
    refetchOnWindowFocus: true,
  });

  const { data: vendorsData } = useQuery({
    queryKey: ['vendors', 'active'],
    queryFn: () => listVendors({ limit: 100, status: 'active' }),
    enabled: showCreateForm,
    staleTime: 60_000,
  });

  useEffect(() => {
    if (!showCreateForm) {
      return undefined;
    }
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => {
      document.body.style.overflow = previousOverflow;
    };
  }, [showCreateForm]);

  const campaignsList = campaigns?.campaigns || campaigns?.active_campaigns || [];

  const normalizeCampaignName = (name) =>
    String(name ?? '')
      .trim()
      .replace(/\s+/g, ' ')
      .toLowerCase();

  const startMutation = useMutation({
    mutationFn: startCampaign,
    onSuccess: () => {
      toast.success('Campaign started successfully');
      queryClient.invalidateQueries(['campaigns']);
    },
    onError: (error) => {
      toast.error(error.message || 'Failed to start campaign');
    },
  });

  const stopMutation = useMutation({
    mutationFn: stopCampaign,
    onSuccess: () => {
      toast.success('Campaign stopped successfully');
      queryClient.invalidateQueries(['campaigns']);
    },
    onError: (error) => {
      toast.error(error.message || 'Failed to stop campaign');
    },
  });

  const handleStart = (campaignId) => {
    startMutation.mutate(campaignId);
  };

  const handleStop = (campaignId) => {
    stopMutation.mutate(campaignId);
  };

  const createMutation = useMutation({
    mutationFn: createCampaign,
    onSuccess: (data) => {
      toast.success(`Campaign created (ID: ${data?.campaign_id || 'new'})`);
      queryClient.invalidateQueries(['campaigns']);
      setShowCreateForm(false);
      setEditingCampaign(null);
    },
    onError: (error) => {
      toast.error(error.message || 'Failed to create campaign');
    },
  });

  const handleCreate = (payload) => {
    const desiredName = normalizeCampaignName(payload?.campaign_name);
    if (desiredName) {
      const exists = campaignsList.some(
        (campaign) => normalizeCampaignName(campaign?.campaign_name) === desiredName
      );
      if (exists) {
        toast.error('Campaign name already exists');
        return;
      }
    }
    createMutation.mutate(payload);
  };

  const updateMutation = useMutation({
    mutationFn: ({ id, payload }) => updateCampaign(id, payload),
    onSuccess: () => {
      toast.success('Campaign updated successfully');
      queryClient.invalidateQueries(['campaigns']);
      setShowCreateForm(false);
      setEditingCampaign(null);
    },
    onError: (error) => {
      toast.error(error.message || 'Failed to update campaign');
    },
  });

  const deleteMutation = useMutation({
    mutationFn: deleteCampaign,
    onSuccess: () => {
      toast.success('Campaign deleted successfully');
      queryClient.invalidateQueries(['campaigns']);
    },
    onError: (error) => {
      toast.error(error.message || 'Failed to delete campaign');
    },
  });

  const handleEdit = (campaign) => {
    setEditingCampaign(campaign);
    setShowCreateForm(true);
  };

  const handleUpdate = async (payload) => {
    if (!editingCampaign?.campaign_id) {
      return;
    }

    const desiredName = normalizeCampaignName(payload?.campaign_name);
    if (desiredName) {
      const exists = campaignsList.some((campaign) => {
        if (String(campaign?.campaign_id) === String(editingCampaign.campaign_id)) {
          return false;
        }
        return normalizeCampaignName(campaign?.campaign_name) === desiredName;
      });
      if (exists) {
        toast.error('Campaign name already exists');
        return;
      }
    }

    const desiredRunning = Boolean(payload.is_running);
    const currentRunning = Boolean(editingCampaign.is_running);
    const updatePayload = { ...payload };
    delete updatePayload.is_running;

    if (desiredRunning !== currentRunning) {
      if (desiredRunning) {
        startMutation.mutate(editingCampaign.campaign_id);
      } else {
        stopMutation.mutate(editingCampaign.campaign_id);
      }
    }

    const hasUpdates = Object.keys(updatePayload).length > 0;
    if (hasUpdates) {
      updateMutation.mutate({ id: editingCampaign.campaign_id, payload: updatePayload });
    } else {
      setShowCreateForm(false);
      setEditingCampaign(null);
    }
  };

  const handleDelete = (campaign) => {
    if (!campaign?.campaign_id) {
      return;
    }
    setDeleteTarget(campaign);
  };

  return (
    <div className="space-y-6">
      <div className="flex justify-between items-center">
        <div>
          <h2 className="app-page-title">Campaigns</h2>
          <p className="app-page-subtitle">
            Manage your outbound calling campaigns
          </p>
        </div>
        <button
          onClick={() => {
            setEditingCampaign(null);
            setShowCreateForm(true);
          }}
          className="app-btn-primary"
        >
          + Create Campaign
        </button>
      </div>

      {showCreateForm && createPortal(
        <div
          className="fixed inset-0 z-[100] overflow-y-auto bg-black/50 p-2 sm:p-4"
          onClick={() => {
            setShowCreateForm(false);
            setEditingCampaign(null);
          }}
        >
          <div className="flex min-h-full items-center justify-center">
            <div
              className="flex w-full max-w-4xl flex-col"
              onClick={(e) => e.stopPropagation()}
            >
            <CampaignCreateForm
              onSubmit={editingCampaign ? handleUpdate : handleCreate}
              onCancel={() => {
                setShowCreateForm(false);
                setEditingCampaign(null);
              }}
              loading={createMutation.isLoading || updateMutation.isLoading}
              initialData={editingCampaign}
              vendors={vendorsData?.vendors || []}
            />
            </div>
          </div>
        </div>,
        document.body,
      )}

      {deleteTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 px-4">
          <div className="w-full max-w-md bg-white rounded-2xl shadow-xl border border-gray-100">
            <div className="px-6 py-5 border-b border-gray-100">
              <h3 className="text-lg font-semibold text-gray-900">Delete Campaign</h3>
              <p className="mt-1 text-sm text-gray-500">
                Are you sure you want to delete{' '}
                <span className="font-medium text-gray-800">
                  {deleteTarget.campaign_name || `Campaign #${deleteTarget.campaign_id}`}
                </span>
                ? This cannot be undone.
              </p>
            </div>
            <div className="px-6 py-4 flex items-center justify-end gap-3">
              <button
                onClick={() => setDeleteTarget(null)}
                className="px-4 py-2 rounded-lg border border-gray-300 text-gray-700 hover:bg-gray-50"
              >
                Cancel
              </button>
              <button
                onClick={() => {
                  deleteMutation.mutate(deleteTarget.campaign_id);
                  setDeleteTarget(null);
                }}
                className="px-4 py-2 rounded-lg border border-red-200 bg-red-100 text-red-700 hover:bg-red-300"
              >
                Delete
              </button>
            </div>
          </div>
        </div>
      )}

      <CampaignList
        campaigns={campaigns?.campaigns || campaigns?.active_campaigns || []}
        loading={isLoading}
        onStart={handleStart}
        onStop={handleStop}
        onEdit={handleEdit}
        onDelete={handleDelete}
      />
    </div>
  );
};

export default Campaigns;
