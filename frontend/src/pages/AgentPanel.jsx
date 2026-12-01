import { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import {
  CpuChipIcon,
  MagnifyingGlassIcon,
  PhoneIcon,
  PlayIcon,
} from '@heroicons/react/24/outline';
import { getBots } from '../services/botService';
import { getAllCampaigns } from '../services/campaignService';
import LoadingSpinner from '../components/common/LoadingSpinner';

const getLlmInfo = (bot) => ({
  provider: bot?.models?.llm_provider || bot?.llm?.provider || bot?.provider || '-',
  model: bot?.models?.llm || bot?.llm?.model || '-',
});

const getSttInfo = (bot) => ({
  provider: bot?.models?.stt_provider || bot?.stt?.provider || '-',
  model: bot?.models?.stt || bot?.stt?.model || '-',
});

const getTtsInfo = (bot) => ({
  provider: bot?.models?.tts_provider || bot?.tts?.provider || '-',
  model: bot?.models?.voice || bot?.tts?.voice || '-',
});

const StatusBadge = ({ status }) => {
  const styles = {
    active: 'bg-blue-50 text-blue-700 border-blue-200',
    draft: 'bg-slate-100 text-slate-600 border-slate-200',
    disabled: 'bg-slate-100 text-slate-500 border-slate-200',
  };

  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-semibold ${
        styles[status] || styles.draft
      }`}
    >
      <span
        className={`h-1.5 w-1.5 rounded-full ${
          status === 'active' ? 'bg-blue-500' : 'bg-slate-400'
        }`}
      />
      {(status || 'draft').charAt(0).toUpperCase() + (status || 'draft').slice(1)}
    </span>
  );
};

const AgentCard = ({ bot, campaignName, onTestCall }) => {
  const llm = getLlmInfo(bot);
  const stt = getSttInfo(bot);
  const tts = getTtsInfo(bot);

  return (
    <button
      type="button"
      onClick={() => onTestCall(bot)}
      className="group w-full rounded-2xl border border-gray-200 bg-white p-5 text-left shadow-sm transition hover:border-blue-300 hover:shadow-md focus:outline-none focus:ring-2 focus:ring-blue-200"
    >
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-center gap-3 min-w-0">
          <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-blue-50 text-blue-600 group-hover:bg-blue-100">
            <CpuChipIcon className="h-6 w-6" />
          </div>
          <div className="min-w-0">
            <h3 className="truncate text-base font-semibold text-gray-900">
              {bot.bot_name || `Agent ${bot.bot_id}`}
            </h3>
            <p className="truncate text-xs text-gray-500">{campaignName || 'No campaign'}</p>
          </div>
        </div>
        <StatusBadge status={bot.status} />
      </div>

      <div className="mt-4 grid grid-cols-3 gap-2 text-xs">
        <div className="rounded-lg bg-gray-50 px-2.5 py-2">
          <p className="font-medium text-gray-500">LLM</p>
          <p className="mt-0.5 truncate font-semibold text-gray-800">{llm.provider}</p>
          <p className="truncate text-gray-500">{llm.model}</p>
        </div>
        <div className="rounded-lg bg-gray-50 px-2.5 py-2">
          <p className="font-medium text-gray-500">STT</p>
          <p className="mt-0.5 truncate font-semibold text-gray-800">{stt.provider}</p>
          <p className="truncate text-gray-500">{stt.model}</p>
        </div>
        <div className="rounded-lg bg-gray-50 px-2.5 py-2">
          <p className="font-medium text-gray-500">TTS</p>
          <p className="mt-0.5 truncate font-semibold text-gray-800">{tts.provider}</p>
          <p className="truncate text-gray-500">{tts.model}</p>
        </div>
      </div>

      <div className="mt-4 flex items-center justify-between border-t border-gray-100 pt-4">
        <span className="text-xs text-gray-400 font-mono">ID: {bot.bot_id}</span>
        <span className="inline-flex items-center gap-1.5 rounded-lg bg-blue-50 px-3 py-1.5 text-sm font-semibold text-blue-700 group-hover:bg-blue-100">
          <PlayIcon className="h-4 w-4" />
          Test Call
        </span>
      </div>
    </button>
  );
};

const AgentPanel = () => {
  const navigate = useNavigate();
  const [search, setSearch] = useState('');
  const [filterStatus, setFilterStatus] = useState('active');

  const { data: bots = [], isLoading: botsLoading } = useQuery({
    queryKey: ['bots', 'agent-panel'],
    queryFn: () => getBots(),
  });

  const { data: campaignsData } = useQuery({
    queryKey: ['campaigns', 'agent-panel'],
    queryFn: getAllCampaigns,
  });

  const campaigns = campaignsData?.campaigns || campaignsData?.active_campaigns || [];

  const campaignsById = useMemo(() => {
    return campaigns.reduce((acc, item) => {
      acc[item.campaign_id] = item.campaign_name || item.name || item.campaign_id;
      return acc;
    }, {});
  }, [campaigns]);

  const filteredBots = useMemo(() => {
    return bots.filter((bot) => {
      const nameMatch = (bot.bot_name || '').toLowerCase().includes(search.toLowerCase());
      const statusMatch = !filterStatus || bot.status === filterStatus;
      return nameMatch && statusMatch;
    });
  }, [bots, search, filterStatus]);

  const stats = useMemo(() => {
    const active = bots.filter((b) => b.status === 'active').length;
    return [
      { label: 'Total Agents', value: bots.length },
      { label: 'Active', value: active },
      { label: 'Ready to Test', value: active },
    ];
  }, [bots]);

  const handleTestCall = (bot) => {
    navigate(`/agent-panel/${encodeURIComponent(bot.bot_id)}/test-call`);
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 className="text-xl font-bold text-gray-900">Agent Panel</h2>
          <p className="mt-1 text-xs text-gray-500">
            Select an agent to place an outgoing test call via WebSocket
          </p>
        </div>
        <div className="inline-flex items-center gap-2 rounded-xl border border-blue-200 bg-blue-50 px-4 py-2 text-sm text-blue-700">
          <PhoneIcon className="h-4 w-4" />
          Outbound test calls
        </div>
      </div>

      <div className="grid gap-4 md:grid-cols-3">
        {stats.map((item) => (
          <div
            key={item.label}
            className="rounded-2xl border border-gray-200 bg-white px-5 py-4 shadow-sm"
          >
            <p className="text-xs font-semibold uppercase tracking-wider text-gray-500">
              {item.label}
            </p>
            <p className="mt-1 text-3xl font-bold text-blue-700">{item.value}</p>
          </div>
        ))}
      </div>

      <div className="flex flex-wrap items-center gap-3 rounded-2xl border border-gray-200 bg-white p-4 shadow-sm">
        <div className="relative min-w-56 flex-1">
          <MagnifyingGlassIcon className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400" />
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search agents..."
            className="w-full rounded-xl border border-blue-100 py-1.5 pl-9 pr-4 text-xs text-gray-900 outline-none transition focus:border-blue-400 focus:ring-1 focus:ring-blue-100"
          />
        </div>
        <select
          value={filterStatus}
          onChange={(e) => setFilterStatus(e.target.value)}
          className="rounded-xl border border-blue-100 px-3 py-1.5 text-xs text-gray-700 outline-none transition focus:border-blue-400 focus:ring-1 focus:ring-blue-100"
        >
          <option value="">All Status</option>
          <option value="active">Active</option>
          <option value="draft">Draft</option>
          <option value="disabled">Disabled</option>
        </select>
      </div>

      {botsLoading ? (
        <div className="flex justify-center py-16">
          <LoadingSpinner size="lg" />
        </div>
      ) : filteredBots.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-gray-300 bg-white py-16 text-center">
          <CpuChipIcon className="mx-auto h-10 w-10 text-gray-300" />
          <p className="mt-3 text-sm font-medium text-gray-600">No agents found</p>
          <p className="mt-1 text-sm text-gray-400">
            Create bots in Bot Management to see them here.
          </p>
        </div>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {filteredBots.map((bot) => (
            <AgentCard
              key={bot.bot_id}
              bot={bot}
              campaignName={campaignsById[bot.campaign_id]}
              onTestCall={handleTestCall}
            />
          ))}
        </div>
      )}
    </div>
  );
};

export default AgentPanel;
