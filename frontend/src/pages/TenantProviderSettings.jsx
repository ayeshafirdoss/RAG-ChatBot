import { useEffect, useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import toast from 'react-hot-toast';
import LoadingSpinner from '../components/common/LoadingSpinner';
import {
  getTenantProviderConfig,
  listAIProviders,
  saveTenantProviderConfig,
} from '../services/tenantProviderService';
import api from '../services/api';

const MASK = '********';

const emptySecrets = () => ({
  groq: { api_key: '' },
  openai: { api_key: '' },
  azure: { speech_key: '', speech_region: '' },
  sarvam: { api_key: '' },
  deepgram: { api_key: '' },
  elevenlabs: { api_key: '' },
});

const TenantProviderSettings = () => {
  const queryClient = useQueryClient();
  const [form, setForm] = useState({
    stt_provider: 'azure',
    tts_provider: 'azure',
    llm_provider: 'groq',
    stt_language: 'en-IN',
    stt_model: '',
    llm_model_default: 'llama-3.1-8b-instant',
    status: 'active',
    enabled_voice_ids: [],
    secrets: emptySecrets(),
  });

  const { data: providers = [], isLoading: providersLoading } = useQuery({
    queryKey: ['ai-providers'],
    queryFn: () => listAIProviders(),
  });

  const { data: config, isLoading: configLoading } = useQuery({
    queryKey: ['tenant-provider-config'],
    queryFn: getTenantProviderConfig,
  });

  const { data: allVoices = [] } = useQuery({
    queryKey: ['tts-voices-all'],
    queryFn: async () => {
      const response = await api.get('/api/tts-voices', { params: { include_disabled: false } });
      return response.data?.voices || [];
    },
  });

  useEffect(() => {
    if (!config || !Object.keys(config).length) return;
    setForm((prev) => ({
      ...prev,
      stt_provider: config.stt_provider || prev.stt_provider,
      tts_provider: config.tts_provider || prev.tts_provider,
      llm_provider: config.llm_provider || prev.llm_provider,
      stt_language: config.stt_language || prev.stt_language,
      stt_model: config.stt_model || '',
      llm_model_default: config.llm_model_default || prev.llm_model_default,
      status: config.status || 'active',
      enabled_voice_ids: config.enabled_voice_ids || [],
      secrets: { ...emptySecrets(), ...(config.secrets || {}) },
    }));
  }, [config]);

  const sttProviders = useMemo(
    () => providers.filter((p) => p.provider_type === 'stt'),
    [providers],
  );
  const ttsProviders = useMemo(
    () => providers.filter((p) => p.provider_type === 'tts'),
    [providers],
  );
  const llmProviders = useMemo(
    () => providers.filter((p) => p.provider_type === 'llm'),
    [providers],
  );

  const selectedStt = sttProviders.find((p) => p.provider_key === form.stt_provider);
  const selectedTts = ttsProviders.find((p) => p.provider_key === form.tts_provider);
  const selectedLlm = llmProviders.find((p) => p.provider_key === form.llm_provider);

  const ttsVoices = useMemo(() => {
    return allVoices.filter(
      (v) => String(v.provider_name || '').toLowerCase() === form.tts_provider,
    );
  }, [allVoices, form.tts_provider]);

  const saveMutation = useMutation({
    mutationFn: saveTenantProviderConfig,
    onSuccess: () => {
      toast.success('AI provider configuration saved');
      queryClient.invalidateQueries({ queryKey: ['tenant-provider-config'] });
      queryClient.invalidateQueries({ queryKey: ['voice-catalog'] });
    },
    onError: (err) => toast.error(err?.response?.data?.detail || err?.message || 'Save failed'),
  });

  const updateSecret = (provider, field, value) => {
    setForm((prev) => ({
      ...prev,
      secrets: {
        ...prev.secrets,
        [provider]: { ...(prev.secrets[provider] || {}), [field]: value },
      },
    }));
  };

  const toggleVoice = (voiceId) => {
    const key = String(voiceId);
    setForm((prev) => {
      const set = new Set(prev.enabled_voice_ids || []);
      if (set.has(key)) set.delete(key);
      else set.add(key);
      return { ...prev, enabled_voice_ids: Array.from(set) };
    });
  };

  const renderSecretFields = (providerMeta) => {
    if (!providerMeta) return null;
    const providerKey = providerMeta.provider_key;
    const fields = providerMeta.secret_fields || providerMeta.secret_fields_json || ['api_key'];
    return (
      <div className="mt-4 grid gap-3 md:grid-cols-2">
        {fields.map((field) => (
          <label key={field} className="block text-sm">
            <span className="mb-1 block font-medium text-slate-700">{field}</span>
            <input
              type="password"
              className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
              placeholder={form.secrets?.[providerKey]?.[field] === MASK ? MASK : `Enter ${field}`}
              value={form.secrets?.[providerKey]?.[field] === MASK ? '' : (form.secrets?.[providerKey]?.[field] || '')}
              onChange={(e) => updateSecret(providerKey, field, e.target.value)}
            />
          </label>
        ))}
      </div>
    );
  };

  if (providersLoading || configLoading) {
    return (
      <div className="flex justify-center py-16">
        <LoadingSpinner />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-bold text-slate-900">AI Provider Configuration</h1>
        <p className="mt-1 text-xs text-slate-500">
          Configure STT, TTS, and LLM providers and API keys for your organization. Bot voice options use this configuration.
        </p>
      </div>

      <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
        <h2 className="text-lg font-semibold text-slate-900">Speech-to-Text (STT)</h2>
        <div className="mt-4 grid gap-4 md:grid-cols-3">
          <label className="block text-sm md:col-span-1">
            <span className="mb-1 block font-medium text-slate-700">STT Provider</span>
            <select
              className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
              value={form.stt_provider}
              onChange={(e) => setForm((p) => ({ ...p, stt_provider: e.target.value }))}
            >
              {sttProviders.map((p) => (
                <option key={p.provider_key} value={p.provider_key}>{p.display_name}</option>
              ))}
            </select>
          </label>
          <label className="block text-sm">
            <span className="mb-1 block font-medium text-slate-700">Language</span>
            <input
              className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
              value={form.stt_language}
              onChange={(e) => setForm((p) => ({ ...p, stt_language: e.target.value }))}
            />
          </label>
          <label className="block text-sm">
            <span className="mb-1 block font-medium text-slate-700">STT Model</span>
            <select
              className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
              value={form.stt_model}
              onChange={(e) => setForm((p) => ({ ...p, stt_model: e.target.value }))}
            >
              <option value="">Default</option>
              {(selectedStt?.models || []).map((m) => (
                <option key={m} value={m}>{m}</option>
              ))}
            </select>
          </label>
        </div>
        {renderSecretFields(selectedStt)}
      </section>

      <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
        <h2 className="text-lg font-semibold text-slate-900">Text-to-Speech (TTS)</h2>
        <label className="mt-4 block text-sm md:max-w-sm">
          <span className="mb-1 block font-medium text-slate-700">TTS Provider</span>
          <select
            className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
            value={form.tts_provider}
            onChange={(e) => setForm((p) => ({ ...p, tts_provider: e.target.value, enabled_voice_ids: [] }))}
          >
            {ttsProviders.map((p) => (
              <option key={p.provider_key} value={p.provider_key}>{p.display_name}</option>
            ))}
          </select>
        </label>
        {renderSecretFields(selectedTts)}

        <div className="mt-6">
          <h3 className="text-sm font-semibold text-slate-800">Enabled voices for bots</h3>
          <p className="mt-1 text-xs text-slate-500">Select which voices appear when creating bots for this tenant.</p>
          <div className="mt-3 grid gap-2 md:grid-cols-2">
            {ttsVoices.map((voice) => {
              const id = voice.voice_id;
              const checked = (form.enabled_voice_ids || []).includes(String(id));
              return (
                <label key={id} className="flex items-start gap-2 rounded-lg border border-slate-200 px-3 py-2 text-sm">
                  <input type="checkbox" checked={checked} onChange={() => toggleVoice(id)} />
                  <span>
                    <span className="font-medium text-slate-800">{voice.label || voice.renamed_voice || id}</span>
                    <span className="block text-xs text-slate-500">{voice.description || voice.voice_name}</span>
                  </span>
                </label>
              );
            })}
            {!ttsVoices.length && (
              <p className="text-sm text-slate-500">No voices found for selected TTS provider.</p>
            )}
          </div>
        </div>
      </section>

      <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
        <h2 className="text-lg font-semibold text-slate-900">Large Language Model (LLM)</h2>
        <div className="mt-4 grid gap-4 md:grid-cols-2">
          <label className="block text-sm">
            <span className="mb-1 block font-medium text-slate-700">LLM Provider</span>
            <select
              className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
              value={form.llm_provider}
              onChange={(e) => setForm((p) => ({ ...p, llm_provider: e.target.value }))}
            >
              {llmProviders.map((p) => (
                <option key={p.provider_key} value={p.provider_key}>{p.display_name}</option>
              ))}
            </select>
          </label>
          <label className="block text-sm">
            <span className="mb-1 block font-medium text-slate-700">Default LLM Model</span>
            <select
              className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
              value={form.llm_model_default}
              onChange={(e) => setForm((p) => ({ ...p, llm_model_default: e.target.value }))}
            >
              {(selectedLlm?.models || []).map((m) => (
                <option key={m} value={m}>{m}</option>
              ))}
            </select>
          </label>
        </div>
        {renderSecretFields(selectedLlm)}
      </section>

      <div className="flex justify-end">
        <button
          type="button"
          className="rounded-lg bg-blue-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-60"
          disabled={saveMutation.isPending}
          onClick={() => saveMutation.mutate(form)}
        >
          {saveMutation.isPending ? 'Saving...' : 'Save Configuration'}
        </button>
      </div>
    </div>
  );
};

export default TenantProviderSettings;
