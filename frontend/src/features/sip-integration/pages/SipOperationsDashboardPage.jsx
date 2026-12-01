const kpiCardBase =
  'rounded-xl border border-gray-200 bg-white p-5 shadow-sm';

function Kpi({ label, value, sublabel }) {
  return (
    <div className={kpiCardBase}>
      <div className="text-[11px] font-semibold uppercase tracking-wide text-gray-500">
        {label}
      </div>
      <div className="mt-2 flex items-end justify-between gap-3">
        <div className="text-3xl font-bold text-gray-900">{value}</div>
        {sublabel ? (
          <div className="text-xs font-medium text-gray-500">{sublabel}</div>
        ) : null}
      </div>
    </div>
  );
}

const recentCustomers = [
  { name: 'ABC Telecom', ip: '192.168.0.252', type: 'SIP', status: 'Active' },
  { name: 'NexaVoice', ip: '10.24.11.44', type: 'PJSIP', status: 'Active' },
  { name: 'Orbit Connect', ip: '172.16.4.19', type: 'SIP', status: 'Pending' },
  { name: 'PhoenixTel', ip: '203.0.113.42', type: 'PJSIP', status: 'Active' },
  { name: 'LinkWave', ip: '192.168.10.8', type: 'SIP', status: 'Inactive' },
];

const liveCalls = [
  { customer: 'ABC Telecom', caller: '+14155550132', destination: '69059012', direction: 'Inbound', status: 'Bridged', duration: '2:23' },
  { customer: 'NexaVoice', caller: '69059012', destination: '+919845012233', direction: 'Outbound', status: 'Answered', duration: '0:42' },
  { customer: 'PhoenixTel', caller: '+442071838750', destination: '80012001', direction: 'Inbound', status: 'Ringing', duration: '0:06' },
  { customer: 'ABC Telecom', caller: '69059013', destination: '+13105550188', direction: 'Outbound', status: 'Bridged', duration: '5:11' },
  { customer: 'NexaVoice', caller: '+61255509902', destination: '70012009', direction: 'Inbound', status: 'Answered', duration: '1:28' },
];

function StatusPill({ value }) {
  const v = String(value || '').toLowerCase();
  const cls =
    v === 'active' || v === 'bridged' || v === 'answered'
      ? 'border-emerald-200 bg-emerald-50 text-emerald-700'
      : v === 'pending' || v === 'ringing'
      ? 'border-amber-200 bg-amber-50 text-amber-700'
      : 'border-gray-200 bg-gray-50 text-gray-700';
  return (
    <span className={`inline-flex items-center rounded-full border px-2.5 py-1 text-xs font-semibold ${cls}`}>
      {value}
    </span>
  );
}

export default function SipOperationsDashboardPage() {
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-gray-900">Operations Dashboard</h1>
        <p className="mt-1 text-sm text-gray-500">
          Real-time overview of SIP provisioning and channel utilization
        </p>
      </div>

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Kpi label="Active customers" value="27" sublabel="+3 this week" />
        <Kpi label="Concurrent calls" value="184" sublabel="Peak 62% today" />
        <Kpi label="Channel utilization" value="36.8%" sublabel="Last 24h" />
        <Kpi label="Reload success" value="99.4%" sublabel="Last 24h" />
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <section className="rounded-xl border border-gray-200 bg-white p-6 shadow-sm">
          <div className="flex items-center justify-between">
            <h2 className="text-lg font-semibold text-gray-900">Concurrent calls — today</h2>
            <span className="text-xs font-medium text-gray-500">Auto-refresh 5s</span>
          </div>
          <div className="mt-4 rounded-xl border border-gray-200 bg-gray-50 p-6 text-sm text-gray-500">
            Chart placeholder (wire to metrics later)
          </div>
        </section>

        <section className="rounded-xl border border-gray-200 bg-white p-6 shadow-sm">
          <div className="flex items-center justify-between">
            <h2 className="text-lg font-semibold text-gray-900">Recent customers</h2>
            <span className="text-sm font-medium text-blue-700">View all</span>
          </div>
          <div className="mt-4 space-y-3">
            {recentCustomers.map((c) => (
              <div key={c.name} className="flex items-center justify-between rounded-xl border border-gray-200 bg-white px-4 py-3">
                <div>
                  <div className="text-sm font-semibold text-gray-900">{c.name}</div>
                  <div className="mt-1 text-xs text-gray-500">
                    {c.ip} · {c.type}
                  </div>
                </div>
                <StatusPill value={c.status} />
              </div>
            ))}
          </div>
        </section>
      </div>

      <section className="rounded-xl border border-gray-200 bg-white p-6 shadow-sm">
        <div className="flex items-center justify-between">
          <h2 className="text-lg font-semibold text-gray-900">Live calls sample</h2>
          <button
            type="button"
            className="rounded-md bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-700"
          >
            Open monitor
          </button>
        </div>
        <p className="mt-1 text-sm text-gray-500">Latest bridged and ringing channels</p>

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
              {liveCalls.map((row, idx) => (
                <tr key={`${row.customer}-${idx}`} className="text-sm text-gray-700">
                  <td className="px-4 py-3 font-semibold text-gray-900">{row.customer}</td>
                  <td className="px-4 py-3">{row.caller}</td>
                  <td className="px-4 py-3">{row.destination}</td>
                  <td className="px-4 py-3">{row.direction}</td>
                  <td className="px-4 py-3">
                    <StatusPill value={row.status} />
                  </td>
                  <td className="px-4 py-3">{row.duration}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}

