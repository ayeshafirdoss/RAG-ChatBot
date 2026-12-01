import { NavLink, useLocation } from 'react-router-dom';

const sideNav = [
  { label: 'Dashboard', to: '/sip' },
  { label: 'Customers', to: '/sip/customers' },
  { label: 'SIP Integration', to: '/sip/integration' },
  { label: 'Live Calls', to: '/sip/live-calls' },
  { label: 'Reports', to: '/sip/reports' },
  { label: 'Settings', to: '/sip/settings' },
];

export default function SipIntegrationShell({ children }) {
  const location = useLocation();
  const activePath = location.pathname || '/sip';

  return (
    <div className="min-h-screen bg-gray-50">
      <div className="mx-auto flex min-h-screen w-full max-w-7xl">
        <aside className="w-[260px] shrink-0 border-r border-gray-200 bg-white">
          <div className="sticky top-0 h-screen overflow-y-auto">
            <div className="border-b border-gray-100 px-4 py-4">
              <div className="text-sm font-semibold text-gray-900">SIP Integration</div>
              <div className="mt-0.5 text-xs text-gray-500">Operations & provisioning</div>
            </div>

            <div className="px-3 py-3">
              <div className="px-2 py-2 text-xs font-semibold uppercase tracking-wide text-gray-500">
                Navigation
              </div>
              <nav className="mt-1 space-y-1">
                {sideNav.map((item) => (
                  <NavLink
                    key={item.label}
                    to={item.to}
                    end={item.to === '/sip'}
                    className={({ isActive }) => {
                      const active = item.to === '/sip'
                        ? activePath === '/sip' || activePath === '/sip/'
                        : isActive;
                      return [
                        'flex items-center h-10 rounded-md px-3 text-sm font-medium transition-colors',
                        active
                          ? 'bg-blue-50 text-blue-700'
                          : 'text-gray-700 hover:bg-blue-50/60 hover:text-blue-700',
                      ].join(' ');
                    }}
                  >
                    {item.label}
                  </NavLink>
                ))}
              </nav>
            </div>
          </div>
        </aside>

        <main className="min-w-0 flex-1 px-6 py-8">
          {children}
        </main>
      </div>
    </div>
  );
}

