import { useState } from 'react';
import { useLocation } from 'react-router-dom';
import api from '../services/api';

const statusClass = {
  pass: 'bg-emerald-50 text-emerald-700 ring-emerald-600/15',
  fail: 'bg-rose-50 text-rose-700 ring-rose-600/15',
  skip: 'bg-slate-100 text-slate-500 ring-slate-500/10',
};

const WsHealth = () => {
  const location = useLocation();
  const preset = location.state?.url || '';
  const [url, setUrl] = useState(preset);
  const [authorization, setAuthorization] = useState('');
  const [includeMedia, setIncludeMedia] = useState(true);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [result, setResult] = useState(null);

  const runCheck = async (event) => {
    event.preventDefault();
    const target = url.trim();
    if (!target) return;
    setLoading(true);
    setError('');
    setResult(null);
    try {
      const response = await api.post('/api/v1/ws-health', {
        url: target,
        authorization: authorization.trim() || null,
        include_media: includeMedia,
      });
      setResult(response.data);
    } catch (err) {
      const detail = err?.response?.data?.detail;
      setError(typeof detail === 'string' ? detail : 'Health check failed');
    } finally {
      setLoading(false);
    }
  };

  const control = (result?.checks || []).filter((item) => item.group === 'control');
  const media = (result?.checks || []).filter((item) => item.group === 'media');

  return (
    <div className="space-y-5">
      <div>
        <h2 className="text-xl font-bold text-slate-900">WebSocket health</h2>
        <p className="mt-1 text-sm text-slate-500">
          Check a bot WebSocket, or the HTTPS URL that returns one. DNS, TCP, and TLS run on the server. SIP and RTP are not part of this check.
        </p>
      </div>

      <form onSubmit={runCheck} className="space-y-3 rounded-xl border border-slate-200 bg-white p-4">
        <label className="block text-xs font-semibold uppercase tracking-wider text-slate-500">
          WebSocket or HTTPS URL
          <input
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            placeholder="wss://vendor.example/telephony/... or https://vendor.example/inbound/..."
            className="mt-1 block w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-sm font-normal normal-case"
          />
        </label>
        <label className="block text-xs font-semibold uppercase tracking-wider text-slate-500">
          Authorization header
          <input
            value={authorization}
            onChange={(e) => setAuthorization(e.target.value)}
            placeholder="Optional. Bearer token or raw token"
            className="mt-1 block w-full rounded-lg border border-slate-300 px-3 py-2 text-sm font-normal normal-case"
          />
        </label>
        <label className="flex items-center gap-2 text-sm text-slate-700">
          <input
            type="checkbox"
            checked={includeMedia}
            onChange={(e) => setIncludeMedia(e.target.checked)}
          />
          Send one silent audio frame after the socket opens
        </label>
        <button
          type="submit"
          disabled={loading || !url.trim()}
          className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50"
        >
          {loading ? 'Checking…' : 'Run check'}
        </button>
      </form>

      {error ? (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">{error}</div>
      ) : null}

      {result ? (
        <div className="space-y-4">
          <div className={`rounded-lg px-4 py-3 text-sm font-medium ${result.ok ? 'bg-emerald-50 text-emerald-800' : 'bg-rose-50 text-rose-800'}`}>
            {result.ok ? 'All required checks passed' : 'One or more checks failed'}
            {result.websocket_url ? (
              <div className="mt-1 break-all font-mono text-xs font-normal">{result.websocket_url}</div>
            ) : null}
          </div>
          <CheckTable title="Control plane" rows={control} />
          <CheckTable title="Media" rows={media} />
        </div>
      ) : null}
    </div>
  );
};

const CheckTable = ({ title, rows }) => (
  <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
    <div className="border-b border-slate-100 px-4 py-3 text-sm font-semibold text-slate-800">{title}</div>
    <table className="w-full text-left text-sm">
      <thead className="bg-slate-50 text-xs uppercase tracking-wider text-slate-500">
        <tr>
          <th className="px-4 py-2">Check</th>
          <th className="px-4 py-2">Result</th>
          <th className="px-4 py-2">Detail</th>
        </tr>
      </thead>
      <tbody className="divide-y divide-slate-100">
        {rows.map((row) => (
          <tr key={row.id}>
            <td className="px-4 py-2.5 font-medium text-slate-800">{row.label}</td>
            <td className="px-4 py-2.5">
              <span className={`inline-flex rounded-md px-2 py-0.5 text-[11px] font-semibold uppercase ring-1 ring-inset ${statusClass[row.status] || statusClass.skip}`}>
                {row.status}
              </span>
              {row.elapsed_ms != null ? (
                <span className="ml-2 font-mono text-[11px] text-slate-400">{row.elapsed_ms} ms</span>
              ) : null}
            </td>
            <td className={`px-4 py-2.5 ${row.status === 'fail' ? 'text-rose-700' : 'text-slate-600'}`}>
              {row.detail}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  </div>
);

export default WsHealth;
