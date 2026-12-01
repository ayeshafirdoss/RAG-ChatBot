const rows = [
  { customer: 'ABC Telecom', caller: '+14155550132', destination: '69059012', direction: 'Inbound', status: 'Bridged', duration: '2:23' },
  { customer: 'NexaVoice', caller: '69059012', destination: '+919845012233', direction: 'Outbound', status: 'Answered', duration: '0:42' },
  { customer: 'PhoenixTel', caller: '+442071838750', destination: '80012001', direction: 'Inbound', status: 'Ringing', duration: '0:06' },
];

function StatusPill({ value }) {
  const v = String(value || '').toLowerCase();
  const cls =
    v === 'bridged' || v === 'answered'
      ? 'border-emerald-200 bg-emerald-50 text-emerald-700'
      : v === 'ringing'
      ? 'border-amber-200 bg-amber-50 text-amber-700'
      : 'border-gray-200 bg-gray-50 text-gray-700';
  return (
    <span className={`inline-flex items-center rounded-full border px-2.5 py-1 text-xs font-semibold ${cls}`}>
      {value}
    </span>
  );
}

export default function SipLiveCallsPage() {
  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-1">
        <h1 className="text-2xl font-bold text-gray-900">Live Calls</h1>
        <p className="text-sm text-gray-500">Latest bridged and ringing channels across customers.</p>
      </div>

      <div className="rounded-xl border border-gray-200 bg-white p-6 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="text-sm font-semibold text-gray-900">Live calls</div>
          <button
            type="button"
            className="rounded-md bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-700"
          >
            Open monitor
          </button>
        </div>

        <div className="mt-4 overflow-x-auto rounded-xl border border-gray-200 bg-white">
          <table className="min-w-full divide-y divide-gray-200">
            <thead className="bg-white">
              <tr>
                {['Customer', 'Caller', 'Destination', 'Direction', 'Status', 'Duration'].map((h) => (
                  <th key={h} className="px-4 py-3 text-left text-xs font-semibold uppercase tracking-wide text-gray-500">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100 bg-white">
              {rows.map((r, idx) => (
                <tr key={`${r.customer}-${idx}`} className="text-sm text-gray-700">
                  <td className="px-4 py-3 font-semibold text-gray-900">{r.customer}</td>
                  <td className="px-4 py-3">{r.caller}</td>
                  <td className="px-4 py-3">{r.destination}</td>
                  <td className="px-4 py-3">{r.direction}</td>
                  <td className="px-4 py-3"><StatusPill value={r.status} /></td>
                  <td className="px-4 py-3">{r.duration}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

