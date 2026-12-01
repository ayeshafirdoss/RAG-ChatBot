import { useCallback, useEffect, useMemo, useState } from 'react';
import toast from 'react-hot-toast';
import {
  createBot,
  deleteBot,
  getBots,
  getProviderModels,
  getVoiceCatalog,
  uploadDocuments,
  updateBot,
} from '../services/botService';
import { getAllCampaigns } from '../services/campaignService';
import { formatDate } from '../utils/formatters';

const PROVIDERS = ['openai', 'anthropic', 'vertex'];
const FALLBACK_MODELS = {
  openai: {
    llm: ['gpt-4o-mini', 'gpt-4'],
    stt: ['whisper-1', 'whisper-2'],
    tts: ['eleven_multilingual_v2', 'voice-2'],
    voice: ['female_1', 'male_2'],
    language: ['en-US', 'hi-IN'],
  },
  anthropic: {
    llm: ['claude-3.5', 'claude-3'],
    stt: ['serenade'],
    tts: ['anthropic-tts'],
    voice: ['v1', 'v2'],
    language: ['en-US'],
  },
  vertex: {
    llm: ['gemini-pro', 'gemini-1.5'],
    stt: ['vertex-stt'],
    tts: ['vertex-tts'],
    voice: ['standard'],
    language: ['en-US', 'es-ES'],
  },
};

const DEFAULT_CONFIG = {
  bot_name: '',
  campaign_id: '',
  status: 'draft',
  provider: PROVIDERS[0],
  models: {
    llm: FALLBACK_MODELS[PROVIDERS[0]].llm[0],
    stt: FALLBACK_MODELS[PROVIDERS[0]].stt[0],
    tts: FALLBACK_MODELS[PROVIDERS[0]].tts[0],
    voice: FALLBACK_MODELS[PROVIDERS[0]].voice[0],
    language: FALLBACK_MODELS[PROVIDERS[0]].language[0],
  },
  system_prompt: 'Define bot behavior rules here...',
  temperature: 0.7,
  max_tokens: 1000,
  rag_documents: [],
};

const TABS = [
  { id: 'basic', label: 'Basic Settings', icon: 'settings' },
  { id: 'models', label: 'AI Models', icon: 'cpu' },
  { id: 'prompt', label: 'System Prompt', icon: 'book' },
  { id: 'rag', label: 'RAG Documents', icon: 'file' },
];

const normalizeModelOptions = (source, fallback) => ({
  llm: source?.llm?.length ? source.llm : fallback.llm,
  stt: source?.stt?.length ? source.stt : fallback.stt,
  tts: source?.tts?.length ? source.tts : fallback.tts,
  voice: source?.voice?.length ? source.voice : fallback.voice,
  language: source?.language?.length ? source.language : fallback.language,
});

const toTitle = (value) => {
  if (!value) return 'Draft';
  return value.charAt(0).toUpperCase() + value.slice(1);
};

const mapBotToConfig = (bot) => {
  const provider = bot?.provider || PROVIDERS[0];
  const fallback = FALLBACK_MODELS[provider] || FALLBACK_MODELS[PROVIDERS[0]];
  return {
    bot_name: bot?.bot_name || '',
    campaign_id: bot?.campaign_id || '',
    status: bot?.status || 'draft',
    provider,
    models: {
      llm: bot?.models?.llm || fallback.llm[0],
      stt: bot?.models?.stt || fallback.stt[0],
      tts: bot?.models?.tts || fallback.tts[0],
      voice: bot?.models?.voice || fallback.voice[0],
      language: bot?.models?.language || fallback.language[0],
    },
    system_prompt: bot?.system_prompt || DEFAULT_CONFIG.system_prompt,
    temperature: Number(bot?.temperature ?? DEFAULT_CONFIG.temperature),
    max_tokens: Number(bot?.max_tokens ?? DEFAULT_CONFIG.max_tokens),
    rag_documents: bot?.rag_documents || [],
  };
};

const toPayload = (config) => ({
  bot_name: config.bot_name || `bot-${Date.now()}`,
  campaign_id: config.campaign_id || 'cmp_default',
  status: config.status || 'draft',
  provider: config.provider,
  models: config.models,
  system_prompt: config.system_prompt,
  temperature: Number(config.temperature),
  max_tokens: Number(config.max_tokens),
  rag_documents: config.rag_documents,
});

const Icon = ({ name, size = 16, className = '' }) => {
  const icons = {
    bot: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className={className}><rect x="3" y="11" width="18" height="10" rx="2"/><circle cx="12" cy="5" r="2"/><path d="M12 7v4"/><line x1="8" y1="16" x2="8" y2="16"/><line x1="16" y1="16" x2="16" y2="16"/></svg>,
    plus: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" className={className}><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>,
    search: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={className}><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>,
    edit: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={className}><path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"/><path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"/></svg>,
    trash: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={className}><polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6"/><path d="M14 11v6"/><path d="M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"/></svg>,
    back: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={className}><line x1="19" y1="12" x2="5" y2="12"/><polyline points="12 19 5 12 12 5"/></svg>,
    save: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={className}><path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2z"/><polyline points="17 21 17 13 7 13 7 21"/><polyline points="7 3 7 8 15 8"/></svg>,
    file: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={className}><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg>,
    cpu: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={className}><rect x="4" y="4" width="16" height="16" rx="2"/><rect x="9" y="9" width="6" height="6"/></svg>,
    book: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={className}><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"/></svg>,
    settings: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={className}><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82"/></svg>,
    loader: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={`animate-spin ${className}`}><path d="M21 12a9 9 0 1 1-6.219-8.56"/></svg>,
  };

  return icons[name] || null;
};

const Label = ({ children }) => (
  <label className="block text-xs font-semibold uppercase tracking-wider text-slate-500">{children}</label>
);

const Card = ({ children, className = '' }) => (
  <div className={`rounded-xl border border-slate-200 bg-white p-5 shadow-sm ${className}`}>{children}</div>
);

const Input = ({ label, className = '', ...props }) => (
  <div>
    {label && <Label>{label}</Label>}
    <input
      className={`mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-700 outline-none transition focus:border-blue-500 focus:ring-2 focus:ring-blue-100 ${className}`}
      {...props}
    />
  </div>
);

const Select = ({ label, options = [], className = '', ...props }) => (
  <div>
    {label && <Label>{label}</Label>}
    <select
      className={`mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-700 outline-none transition focus:border-blue-500 focus:ring-2 focus:ring-blue-100 ${className}`}
      {...props}
    >
      {options.map((opt) => (
        <option key={opt.value ?? opt} value={opt.value ?? opt}>
          {opt.label ?? opt}
        </option>
      ))}
    </select>
  </div>
);

const Textarea = ({ label, className = '', rows = 8, ...props }) => (
  <div>
    {label && <Label>{label}</Label>}
    <textarea
      rows={rows}
      className={`mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-700 outline-none transition focus:border-blue-500 focus:ring-2 focus:ring-blue-100 ${className}`}
      {...props}
    />
  </div>
);

const WhiteButton = ({ className = '', ...props }) => (
  <button
    className={`rounded-lg border border-blue-200 bg-white px-4 py-2 text-sm font-semibold text-blue-700 transition hover:border-blue-400 hover:bg-blue-50 ${className}`}
    {...props}
  />
);

const BlueButton = ({ className = '', ...props }) => (
  <button
    className={`rounded-lg bg-blue-600 px-4 py-2 text-sm font-semibold text-white transition hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-60 ${className}`}
    {...props}
  />
);

const Badge = ({ status }) => {
  const styles = {
    active: 'bg-blue-50 text-blue-700 border border-blue-200',
    draft: 'bg-slate-100 text-slate-600 border border-slate-200',
    disabled: 'bg-slate-100 text-slate-600 border border-slate-200',
  };

  return (
    <span className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-semibold ${styles[status] || styles.draft}`}>
      {toTitle(status || 'draft')}
    </span>
  );
};

const ModelTab = ({ config, onChange, modelOptions, providerLoading, voiceCatalog }) => {
  const updateModel = (key, value) => onChange({ ...config, models: { ...config.models, [key]: value } });
  const sttInfo = voiceCatalog?.stt || { provider: 'azure', language: 'en-IN', label: 'STT' };
  const voices = voiceCatalog?.voices || [];
  const ttsProvider = config.models.tts_provider || voices[0]?.tts_provider || 'azure';
  const filteredVoices = voices.filter(
    (v) => String(v.tts_provider || v.provider_name || '').toLowerCase() === String(ttsProvider).toLowerCase(),
  );

  const handleVoiceChange = (voiceId) => {
    const voice = filteredVoices.find((v) => String(v.id || v.voice_id) === String(voiceId));
    onChange({
      ...config,
      models: {
        ...config.models,
        voice_id: voice?.id || voice?.voice_id || voiceId,
        voice: voice?.tts_voice || voice?.voice_name || config.models.voice,
        tts: voice?.tts_voice || voice?.voice_name || config.models.tts,
        tts_provider: voice?.tts_provider || voice?.provider_name || ttsProvider,
        language: voice?.language || config.models.language,
      },
    });
  };

  return (
    <div className="space-y-5">
      <Card>
        <div className="mb-4 flex items-center justify-between">
          <h3 className="text-sm font-bold uppercase tracking-wider text-slate-700">Large Language Model</h3>
          <span className="text-xs text-slate-500">{providerLoading ? 'Loading models...' : 'Tenant LLM config applies at runtime'}</span>
        </div>
        <div className="grid gap-4 md:grid-cols-2">
          <Select
            label="Provider"
            value={config.provider}
            onChange={(e) => onChange({ ...config, provider: e.target.value })}
            options={PROVIDERS}
          />
          <Select
            label="LLM Model"
            value={config.models.llm}
            onChange={(e) => updateModel('llm', e.target.value)}
            options={modelOptions.llm || []}
          />
        </div>
      </Card>

      <Card>
        <h3 className="mb-3 text-sm font-bold uppercase tracking-wider text-slate-700">Speech-to-Text (tenant)</h3>
        <div className="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3 text-sm text-slate-700">
          <div className="font-semibold text-slate-800">{sttInfo.label || 'Tenant STT'}</div>
          <div className="mt-1 text-slate-600">
            Provider: <span className="font-mono">{sttInfo.provider}</span>
            {' · '}
            Language: <span className="font-mono">{sttInfo.language || 'en-IN'}</span>
          </div>
          <p className="mt-2 text-xs text-slate-500">Configure STT provider and API keys under AI Providers in the sidebar.</p>
        </div>
      </Card>

      <Card>
        <h3 className="mb-4 text-sm font-bold uppercase tracking-wider text-slate-700">Bot Voice (TTS)</h3>
        <div className="grid gap-4 md:grid-cols-2">
          <Select
            label="TTS Provider"
            value={ttsProvider}
            onChange={(e) => updateModel('tts_provider', e.target.value)}
            options={[...new Set(voices.map((v) => v.tts_provider || v.provider_name).filter(Boolean))]}
          />
          <Select
            label="Voice"
            value={config.models.voice_id || ''}
            onChange={(e) => handleVoiceChange(e.target.value)}
            options={[
              { value: '', label: 'Select voice...' },
              ...(filteredVoices.length ? filteredVoices : voices).map((v) => ({
                value: v.id || v.voice_id,
                label: v.label || v.renamed_voice || v.id,
              })),
            ]}
          />
        </div>
        {!voices.length && (
          <p className="mt-3 text-xs text-amber-600">No tenant voices available. Save AI Provider configuration and enable voices first.</p>
        )}
      </Card>
    </div>
  );
};

const PromptTab = ({ config, onChange }) => (
  <div className="space-y-4">
    <Card>
      <h3 className="mb-4 text-sm font-bold uppercase tracking-wider text-slate-700">System Prompt</h3>
      <Textarea
        label="Behavior & Instructions"
        value={config.system_prompt}
        rows={12}
        onChange={(e) => onChange({ ...config, system_prompt: e.target.value })}
      />
    </Card>
    <div className="grid gap-4 md:grid-cols-2">
      <Card>
        <Input
          label="Temperature"
          type="number"
          step="0.1"
          min="0"
          max="1"
          value={config.temperature}
          onChange={(e) => onChange({ ...config, temperature: Number(e.target.value) })}
        />
      </Card>
      <Card>
        <Input
          label="Max Tokens"
          type="number"
          min="1"
          value={config.max_tokens}
          onChange={(e) => onChange({ ...config, max_tokens: Number(e.target.value) })}
        />
      </Card>
    </div>
  </div>
);

const RagTab = ({ config, onChange, onUploadDocuments }) => {
  const [uploading, setUploading] = useState(false);

  const onUpload = async (event) => {
    const files = Array.from(event.target.files || []);
    event.target.value = '';
    if (!files.length) return;

    if (!onUploadDocuments) {
      const names = files.map((file) => file.name);
      onChange({ ...config, rag_documents: [...config.rag_documents, ...names] });
      return;
    }

    setUploading(true);
    try {
      const updated = await onUploadDocuments(files);
      if (updated?.rag_documents) {
        onChange({ ...config, rag_documents: updated.rag_documents });
      }
    } finally {
      setUploading(false);
    }
  };

  const removeFile = (name) => {
    onChange({
      ...config,
      rag_documents: config.rag_documents.filter((doc) => doc !== name),
    });
  };

  return (
    <div className="space-y-4">
      <Card>
        <h3 className="mb-4 text-sm font-bold uppercase tracking-wider text-slate-700">Upload Documents</h3>
        <div className="rounded-xl border-2 border-dashed border-blue-200 bg-blue-50 p-6">
          <input type="file" multiple onChange={onUpload} className="w-full text-sm text-slate-700" disabled={uploading} />
          <p className="mt-2 text-xs text-slate-500">{uploading ? 'Uploading documents...' : 'Upload files to attach to this bot.'}</p>
        </div>
      </Card>

      {config.rag_documents.length > 0 && (
        <Card>
          <h3 className="mb-3 text-sm font-bold uppercase tracking-wider text-slate-700">Attached Documents</h3>
          <div className="space-y-2">
            {config.rag_documents.map((doc) => (
              <div key={doc} className="flex items-center justify-between rounded-lg border border-slate-200 px-3 py-2">
                <span className="text-sm text-slate-700">{doc}</span>
                <WhiteButton type="button" onClick={() => removeFile(doc)}>Remove</WhiteButton>
              </div>
            ))}
          </div>
        </Card>
      )}
    </div>
  );
};

const BotForm = ({
  bot,
  campaigns,
  onBack,
  onSave,
  onUploadDocuments,
  modelOptions,
  providerLoading,
  onProviderChange,
}) => {
  const [activeTab, setActiveTab] = useState('basic');
  const [config, setConfig] = useState(bot ? mapBotToConfig(bot) : { ...DEFAULT_CONFIG });
  const [saving, setSaving] = useState(false);
  const [voiceCatalog, setVoiceCatalog] = useState({ stt: null, voices: [] });

  useEffect(() => {
    onProviderChange(config.provider, config.models);
  }, [config.provider, onProviderChange, config.models]);

  useEffect(() => {
    getVoiceCatalog()
      .then((catalog) => setVoiceCatalog(catalog || { stt: null, voices: [] }))
      .catch(() => setVoiceCatalog({ stt: null, voices: [] }));
  }, []);

  const save = async () => {
    setSaving(true);
    await onSave(config);
    setSaving(false);
  };

  return (
    <div className="rounded-2xl border border-slate-200 bg-white shadow-sm">
      <div className="flex items-center justify-between border-b border-slate-200 px-6 py-4">
        <div className="flex items-center gap-2">
          <WhiteButton onClick={onBack} className="px-3 py-2"><Icon name="back" size={14} /></WhiteButton>
          <div>
            <h2 className="text-lg font-bold text-slate-900">{bot ? 'Edit Bot' : 'Create New Bot'}</h2>
            <p className="text-xs text-slate-500">Final UI style with live dynamic data</p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <WhiteButton onClick={onBack}>Cancel</WhiteButton>
          <BlueButton onClick={save} disabled={saving}>
            {saving ? <span className="inline-flex items-center gap-2"><Icon name="loader" size={14} />Saving...</span> : <span className="inline-flex items-center gap-2"><Icon name="save" size={14} />Save Bot</span>}
          </BlueButton>
        </div>
      </div>

      <div className="flex gap-1 overflow-x-auto border-b border-slate-200 px-6 pt-4">
        {TABS.map((tab) => (
          <button
            key={tab.id}
            onClick={() => setActiveTab(tab.id)}
            className={`-mb-px inline-flex items-center gap-2 rounded-t-lg border-b-2 px-4 py-2.5 text-sm font-semibold transition ${
              activeTab === tab.id
                ? 'border-blue-600 bg-blue-50 text-blue-700'
                : 'border-transparent text-slate-500 hover:bg-slate-50 hover:text-slate-700'
            }`}
          >
            <Icon name={tab.icon} size={13} />
            {tab.label}
          </button>
        ))}
      </div>

      <div className="p-6">
        {activeTab === 'basic' && (
          <div className="max-w-2xl space-y-4">
            <Card>
              <h3 className="mb-4 text-sm font-bold uppercase tracking-wider text-slate-700">Bot Identity</h3>
              <div className="space-y-4">
                <Input
                  label="Bot Name"
                  value={config.bot_name}
                  onChange={(e) => setConfig({ ...config, bot_name: e.target.value })}
                  placeholder="Enter bot name"
                />
                <Select
                  label="Campaign"
                  value={config.campaign_id}
                  onChange={(e) => setConfig({ ...config, campaign_id: e.target.value })}
                  options={[{ value: '', label: 'Select campaign...' }, ...campaigns.map((c) => ({ value: c.campaign_id, label: c.campaign_name || c.name || c.campaign_id }))]}
                />
                <Select
                  label="Status"
                  value={config.status}
                  onChange={(e) => setConfig({ ...config, status: e.target.value })}
                  options={[
                    { value: 'draft', label: 'Draft' },
                    { value: 'active', label: 'Active' },
                    { value: 'disabled', label: 'Disabled' },
                  ]}
                />
              </div>
            </Card>
          </div>
        )}

        {activeTab === 'models' && (
          <ModelTab
            config={config}
            onChange={setConfig}
            modelOptions={modelOptions}
            providerLoading={providerLoading}
            voiceCatalog={voiceCatalog}
          />
        )}

        {activeTab === 'prompt' && <PromptTab config={config} onChange={setConfig} />}
        {activeTab === 'rag' && (
          <RagTab
            config={config}
            onChange={setConfig}
            onUploadDocuments={onUploadDocuments}
          />
        )}
      </div>
    </div>
  );
};

const BotTable = ({ bots, campaignsById, onEdit, onDelete }) => {
  if (!bots.length) {
    return (
      <div className="py-16 text-center">
        <Icon name="bot" size={38} className="mx-auto mb-3 text-slate-300" />
        <p className="text-sm font-semibold text-slate-600">No bots found</p>
      </div>
    );
  }

  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b border-slate-200 bg-slate-50">
            {['Bot Name', 'Campaign', 'LLM', 'Status', 'Created', 'Actions'].map((header) => (
              <th key={header} className="px-4 py-3 text-left text-xs font-semibold uppercase tracking-wider text-slate-500">
                {header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {bots.map((bot) => (
            <tr key={bot.bot_id} className="hover:bg-slate-50">
              <td className="px-4 py-3.5 font-semibold text-slate-800">{bot.bot_name || 'Unnamed Bot'}</td>
              <td className="px-4 py-3.5 text-slate-600">{campaignsById[bot.campaign_id] || bot.campaign_id || '-'}</td>
              <td className="px-4 py-3.5 text-slate-600">{bot.models?.llm || '-'}</td>
              <td className="px-4 py-3.5"><Badge status={bot.status} /></td>
              <td className="px-4 py-3.5 text-slate-500">{bot.created_at ? formatDate(bot.created_at, 'yyyy-MM-dd') : '-'}</td>
              <td className="px-4 py-3.5">
                <div className="flex items-center gap-2">
                  <WhiteButton onClick={() => onEdit(bot)} className="px-3 py-1.5">Edit</WhiteButton>
                  <BlueButton onClick={() => onDelete(bot)} className="px-3 py-1.5">Delete</BlueButton>
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
};

const BotListPage = ({ bots, campaigns, onCreateBot, onEditBot, onDeleteBot }) => {
  const [search, setSearch] = useState('');
  const [filterStatus, setFilterStatus] = useState('');

  const campaignsById = useMemo(() => {
    return campaigns.reduce((acc, item) => {
      acc[item.campaign_id] = item.campaign_name || item.name || item.campaign_id;
      return acc;
    }, {});
  }, [campaigns]);

  const filtered = useMemo(() => {
    return bots.filter((bot) => {
      const nameMatch = (bot.bot_name || '').toLowerCase().includes(search.toLowerCase());
      const statusMatch = !filterStatus || bot.status === filterStatus;
      return nameMatch && statusMatch;
    });
  }, [bots, search, filterStatus]);

  const stats = useMemo(() => {
    const active = bots.filter((b) => b.status === 'active').length;
    const draft = bots.filter((b) => b.status === 'draft').length;
    const campaignsCount = new Set(bots.map((b) => b.campaign_id).filter(Boolean)).size;
    return [
      { label: 'Total Bots', value: bots.length },
      { label: 'Active', value: active },
      { label: 'Draft', value: draft },
      { label: 'Campaigns', value: campaignsCount },
    ];
  }, [bots]);

  return (
    <div className="space-y-5">
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
        {stats.map((item) => (
          <Card key={item.label}>
            <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">{item.label}</p>
            <p className="mt-1 text-3xl font-bold text-blue-700">{item.value}</p>
          </Card>
        ))}
      </div>

      <Card>
        <div className="flex flex-wrap items-center gap-3">
          <div className="relative min-w-56 flex-1">
            <Icon name="search" size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search bots..."
              className="w-full rounded-lg border border-slate-300 bg-white py-2.5 pl-9 pr-4 text-sm text-slate-700 outline-none transition focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
            />
          </div>
          <select
            value={filterStatus}
            onChange={(e) => setFilterStatus(e.target.value)}
            className="rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-700 outline-none transition focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
          >
            <option value="">All Status</option>
            <option value="active">Active</option>
            <option value="draft">Draft</option>
            <option value="disabled">Disabled</option>
          </select>
          <BlueButton onClick={onCreateBot} className="ml-auto inline-flex items-center gap-2">
            <Icon name="plus" size={14} />
            Create Bot
          </BlueButton>
        </div>
      </Card>

      <Card className="p-0">
        <div className="border-b border-slate-200 px-4 py-3 text-xs font-semibold uppercase tracking-wider text-slate-500">
          {filtered.length} bots
        </div>
        <BotTable bots={filtered} campaignsById={campaignsById} onEdit={onEditBot} onDelete={onDeleteBot} />
      </Card>
    </div>
  );
};

export default function BotManagement() {
  const [page, setPage] = useState('list');
  const [editingBot, setEditingBot] = useState(null);
  const [bots, setBots] = useState([]);
  const [campaigns, setCampaigns] = useState([]);
  const [providerModelOptions, setProviderModelOptions] = useState(FALLBACK_MODELS[PROVIDERS[0]]);
  const [providerLoading, setProviderLoading] = useState(false);

  const loadBots = useCallback(async () => {
    try {
      const list = await getBots();
      setBots(list || []);
    } catch {
      toast.error('Failed to load bots history');
    }
  }, []);

  const loadCampaigns = useCallback(async () => {
    try {
      const response = await getAllCampaigns();
      setCampaigns(response?.campaigns || response?.active_campaigns || []);
    } catch {
      toast.error('Unable to load campaigns');
    }
  }, []);

  useEffect(() => {
    loadBots();
    loadCampaigns();
  }, [loadBots, loadCampaigns]);

  const handleProviderChange = useCallback(async (provider, currentModels) => {
    setProviderLoading(true);
    try {
      const fetched = await getProviderModels(provider);
      const fallback = FALLBACK_MODELS[provider] || FALLBACK_MODELS[PROVIDERS[0]];
      const options = normalizeModelOptions(fetched, fallback);
      setProviderModelOptions(options);

      if (!currentModels) return;

      const hasAllSelected = ['llm', 'stt', 'tts', 'voice', 'language'].every((key) =>
        options[key]?.includes(currentModels[key]),
      );

      if (!hasAllSelected) {
        toast('Model options refreshed for selected provider');
      }
    } catch {
      setProviderModelOptions(FALLBACK_MODELS[provider] || FALLBACK_MODELS[PROVIDERS[0]]);
      toast.error('Failed to load provider models');
    } finally {
      setProviderLoading(false);
    }
  }, []);

  const handleCreateBot = () => {
    setEditingBot(null);
    setPage('form');
  };

  const handleEditBot = (bot) => {
    setEditingBot(bot);
    setPage('form');
  };

  const handleDeleteBot = async (bot) => {
    try {
      await deleteBot(bot.bot_id);
      setBots((prev) => prev.filter((item) => item.bot_id !== bot.bot_id));
      toast.success('Bot deleted');
    } catch (error) {
      toast.error(error?.message || 'Delete failed');
    }
  };

  const handleSave = async (config) => {
    try {
      const payload = toPayload(config);

      if (editingBot?.bot_id) {
        const updated = await updateBot(editingBot.bot_id, payload);
        setBots((prev) => prev.map((item) => (item.bot_id === editingBot.bot_id ? { ...item, ...updated } : item)));
        toast.success('Bot updated');
      } else {
        const result = await createBot(payload);
        const created = result?.bot || {
          ...payload,
          bot_id: `bot-${Date.now()}`,
        };
        setBots((prev) => [created, ...prev]);
        toast.success('Bot created');
      }

      setEditingBot(null);
      setPage('list');
    } catch (error) {
      toast.error(error?.message || 'Save failed');
    }
  };

  const handleUploadDocuments = async (files) => {
    if (!editingBot?.bot_id) {
      toast.error('Save the bot before uploading documents');
      return null;
    }
    try {
      const updated = await uploadDocuments(editingBot.bot_id, files);
      if (updated) {
        setEditingBot((prev) => (prev ? { ...prev, ...updated } : updated));
        setBots((prev) => prev.map((item) => (item.bot_id === updated.bot_id ? { ...item, ...updated } : item)));
        toast.success('Documents uploaded');
      }
      return updated;
    } catch (error) {
      toast.error(error?.message || 'Upload failed');
      return null;
    }
  };

  return (
    <div className="min-h-screen bg-slate-50 p-6">
      <div className="mx-auto max-w-[1400px] space-y-5">
        <div className="rounded-2xl border border-slate-200 bg-white px-6 py-5 shadow-sm">
          <h1 className="text-2xl font-bold text-slate-900">Bot Management</h1>
        </div>

        {page === 'list' && (
          <BotListPage
            bots={bots}
            campaigns={campaigns}
            onCreateBot={handleCreateBot}
            onEditBot={handleEditBot}
            onDeleteBot={handleDeleteBot}
          />
        )}

        {page === 'form' && (
          <BotForm
            key={editingBot?.bot_id || 'new'}
            bot={editingBot}
            campaigns={campaigns}
            onBack={() => {
              setEditingBot(null);
              setPage('list');
            }}
            onSave={handleSave}
            onUploadDocuments={handleUploadDocuments}
            modelOptions={providerModelOptions}
            providerLoading={providerLoading}
            onProviderChange={handleProviderChange}
          />
        )}
      </div>
    </div>
  );
}
