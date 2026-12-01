import SidebarItems from './SidebarItems'; // ✅ ADD THIS
import {
  HomeIcon,
  ArrowTrendingUpIcon,
  PhoneIcon,
  PhoneArrowUpRightIcon,
  QueueListIcon,
  RocketLaunchIcon,
  DocumentArrowUpIcon,
  ClockIcon,
  CpuChipIcon,
  BuildingStorefrontIcon,
  Squares2X2Icon,
  KeyIcon,
  ChatBubbleLeftEllipsisIcon,
  ChartBarIcon,
  DevicePhoneMobileIcon,
  SignalIcon,
} from '@heroicons/react/24/outline';

const navigation = [
  { name: 'Dashboard', href: '/dashboard', icon: HomeIcon },
  { name: 'Routes', href: '/routes', icon: ArrowTrendingUpIcon },
  { name: 'Vendor Config', href: '/vendor-configuration', icon: BuildingStorefrontIcon },
  { name: 'AI Providers', href: '/ai-provider-config', icon: KeyIcon },
  { name: 'Calls', href: '/single-call', icon: PhoneIcon },
  { name: 'Vendor Call', href: '/vendor-call', icon: PhoneArrowUpRightIcon },
  { name: 'Campaigns', href: '/campaigns', icon: RocketLaunchIcon },
  { name: 'Bulk Upload', href: '/mobile-numbers', icon: DocumentArrowUpIcon },
  { name: 'CRM Fields', href: '/crm-fields', icon: QueueListIcon },
  { name: 'Bot Management', href: '/bot-management', icon: CpuChipIcon },
  { name: 'Knowledge Chatbot', href: '/knowledge-chatbot', icon: ChatBubbleLeftEllipsisIcon },
  { name: 'Chatbot Reports', href: '/chatbot-reports', icon: ChartBarIcon },
  { name: 'Agent Panel', href: '/agent-panel', icon: Squares2X2Icon },
  { name: 'Call History', href: '/call-history', icon: ClockIcon },
  { name: 'WS Health', href: '/ws-health', icon: SignalIcon, alwaysShow: true },
  { name: 'SMS Reports', href: '/sms-reports', icon: DevicePhoneMobileIcon },
];

const Sidebar = ({ open = false }) => {
  const collapsed = !open;

  return (
    <>
      {open && (
        <div
          className="fixed inset-0 z-20 bg-black/30 md:hidden"
          aria-hidden="true"
        />
      )}

      <div
        className={`fixed top-14 bottom-0 left-0 z-30 transform transition-all duration-200 ease-in-out 
        ${open ? 'translate-x-0' : '-translate-x-full'} 
        md:translate-x-0 
        ${collapsed ? 'md:w-[4.5rem]' : 'md:w-60'} 
        md:hover:w-60 group`}
      >
        <div className="flex h-full flex-col overflow-hidden border-r border-slate-200 bg-white">
          <nav className="sidebar-nav flex-1 min-h-0 overflow-y-auto px-2 py-3 space-y-0.5 group">
            <SidebarItems navigation={navigation} collapsed={collapsed} />
          </nav>
          <style>{`
            .sidebar-nav {
              scrollbar-width: none; /* Firefox */
              -ms-overflow-style: none; /* IE/Edge legacy */
            }
            .sidebar-nav::-webkit-scrollbar {
              display: none; /* Chrome, Safari, Edge */
              width: 0;
              height: 0;
            }
          `}</style>
        </div>
      </div>
    </>
  );
};

export default Sidebar;