import { useCallback, useEffect, useState } from 'react';
import toast from 'react-hot-toast';
import {
  chatbotEmbedErrorMessage,
  createChatbotEmbedKey,
  deleteChatbotEmbedKey,
  listChatbotEmbedKeys,
  updateChatbotEmbedKey,
} from '../../services/chatbotEmbedService';

const emptyForm = {
  label: '',
  origins: '',
  rateLimit: 30,
};

export default function WebsiteEmbedKeysPanel({ bot }) {
  const botId = bot?.bot_id || bot?.id;
  const [keys, setKeys] = useState([]);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [form, setForm] = useState(emptyForm);
  const [issued, setIssued] = useState(null);

  const loadKeys = useCallback(async () => {
    if (!botId) return;
    setLoading(true);
    try {
      setKeys(await listChatbotEmbedKeys(botId));
    } catch (error) {
      toast.error(chatbotEmbedErrorMessage(error));
    } finally {
      setLoading(false);
    }
  }, [botId]);

  useEffect(() => {
    loadKeys();
  }, [loadKeys]);

  const copyText = async (value) => {
    try {
      await navigator.clipboard.writeText(value);
      toast.success('Copied');
    } catch {
      toast.error('Could not copy. Select the key and copy it manually.');
    }
  };

  const createKey = async () => {
    const allowed_origins = form.origins
      .split('\n')
      .map((line) => line.trim())
      .filter(Boolean);
    if (!allowed_origins.length) {
      toast.error('Add at least one website address, such as https://customer.com');
      return;
    }
    setSaving(true);
    try {
      const created = await createChatbotEmbedKey({
        bot_id: Number(botId),
        label: form.label.trim(),
        allowed_origins,
        rate_limit_per_minute: Number(form.rateLimit) || 30,
      });
      setIssued({
        public_key: created?.result?.public_key,
        usage: created?.usage || {},
      });
      setForm(emptyForm);
      await loadKeys();
      toast.success('Website key created. Copy it now.');
    } catch (error) {
      toast.error(chatbotEmbedErrorMessage(error));
    } finally {
      setSaving(false);
    }
  };

  const toggleKey = async (row) => {
    try {
      await updateChatbotEmbedKey(row.id, { enabled: !row.enabled });
      await loadKeys();
    } catch (error) {
      toast.error(chatbotEmbedErrorMessage(error));
    }
  };

  const removeKey = async (row) => {
    if (!window.confirm(`Delete website key ${row.key_prefix}? Sites using it will stop working.`)) return;
    try {
      await deleteChatbotEmbedKey(row.id);
      if (issued?.public_key?.startsWith(row.key_prefix)) setIssued(null);
      await loadKeys();
      toast.success('Website key deleted');
    } catch (error) {
      toast.error(chatbotEmbedErrorMessage(error));
    }
  };

  if (!botId) {
    return (
      <div className="max-w-3xl rounded-xl border border-slate-200 bg-white p-5 text-sm text-slate-600">
        Save the bot first. A website key can be created only for a saved bot.
      </div>
    );
  }

  return (
    <div className="max-w-3xl space-y-4">
      {bot?.status !== 'active' && (
        <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800">
          This bot is not active. You can create a key now, but the website can chat only after the bot status is Active.
        </div>
      )}

      <div className="rounded-xl border border-slate-200 bg-white p-5 space-y-4">
        <div>
          <h3 className="text-sm font-bold uppercase tracking-wider text-slate-700">Create website key</h3>
          <p className="mt-1 text-xs text-slate-500">
            The full key is shown once. The customer site uses it on the first message without a session id, then sends the returned session id on later messages.
          </p>
        </div>
        <label className="block text-xs font-semibold uppercase tracking-wider text-slate-500">
          Label
          <input
            className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2.5 text-sm font-normal normal-case tracking-normal text-slate-700 outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
            value={form.label}
            placeholder="Customer website"
            onChange={(e) => setForm((prev) => ({ ...prev, label: e.target.value }))}
          />
        </label>
        <label className="block text-xs font-semibold uppercase tracking-wider text-slate-500">
          Allowed websites, one per line
          <textarea
            rows={3}
            className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2.5 text-sm font-normal normal-case tracking-normal text-slate-700 outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
            value={form.origins}
            placeholder={'https://customer.com\nhttps://www.customer.com'}
            onChange={(e) => setForm((prev) => ({ ...prev, origins: e.target.value }))}
          />
        </label>
        <label className="block text-xs font-semibold uppercase tracking-wider text-slate-500">
          Messages per minute per visitor
          <input
            type="number"
            min={1}
            max={120}
            className="mt-1 w-40 rounded-lg border border-slate-300 px-3 py-2.5 text-sm font-normal text-slate-700 outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
            value={form.rateLimit}
            onChange={(e) => setForm((prev) => ({ ...prev, rateLimit: e.target.value }))}
          />
        </label>
        <button
          type="button"
          onClick={createKey}
          disabled={saving}
          className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-60"
        >
          {saving ? 'Creating...' : 'Create key'}
        </button>
      </div>

      {issued?.public_key && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-5 space-y-3">
          <p className="text-sm font-semibold text-emerald-900">Copy this key now. It will not be shown again.</p>
          <div className="flex gap-2">
            <input
              readOnly
              value={issued.public_key}
              className="flex-1 rounded-lg border border-emerald-200 bg-white px-3 py-2 text-sm text-slate-800"
            />
            <button
              type="button"
              onClick={() => copyText(issued.public_key)}
              className="rounded-lg border border-emerald-300 bg-white px-3 py-2 text-sm font-semibold text-emerald-800"
            >
              Copy
            </button>
          </div>
          <div className="space-y-1 text-xs text-emerald-900">
            <p>Chat: POST {issued.usage.chat}</p>
            <p>Close session: POST {issued.usage.close}</p>
          </div>
        </div>
      )}

      <div className="rounded-xl border border-slate-200 bg-white p-5">
        <h3 className="mb-3 text-sm font-bold uppercase tracking-wider text-slate-700">Existing keys</h3>
        {loading && <p className="text-sm text-slate-500">Loading keys...</p>}
        {!loading && !keys.length && (
          <p className="text-sm text-slate-500">No website keys for this bot yet.</p>
        )}
        <div className="space-y-3">
          {keys.map((row) => (
            <div key={row.id} className="rounded-lg border border-slate-200 px-3 py-3">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <p className="text-sm font-semibold text-slate-800">
                    {row.label || 'Website key'} <span className="font-mono text-slate-500">{row.key_prefix}…</span>
                  </p>
                  <p className="mt-1 text-xs text-slate-500">{(row.allowed_origins || []).join(', ') || 'No websites'}</p>
                  <p className="mt-1 text-xs text-slate-500">{row.rate_limit_per_minute} messages/minute</p>
                </div>
                <div className="flex items-center gap-2">
                  <span className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${row.enabled ? 'bg-blue-50 text-blue-700' : 'bg-slate-100 text-slate-500'}`}>
                    {row.enabled ? 'Enabled' : 'Disabled'}
                  </span>
                  <button
                    type="button"
                    onClick={() => toggleKey(row)}
                    className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-700"
                  >
                    {row.enabled ? 'Disable' : 'Enable'}
                  </button>
                  <button
                    type="button"
                    onClick={() => removeKey(row)}
                    className="rounded-lg border border-red-200 px-3 py-1.5 text-xs font-semibold text-red-600"
                  >
                    Delete
                  </button>
                </div>
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
