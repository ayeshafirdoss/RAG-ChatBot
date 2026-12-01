import { useEffect, useMemo, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import SingleCall from './SingleCall';
import BulkCalls from './BulkCalls';
import usePermissions from '../hooks/usePermissions'; // ✅ NEW

const TAB_MAP = {
  single: '/single-call',
  bulk: '/bulk-calls',
};

const Calls = () => {
  const location = useLocation();
  const navigate = useNavigate();
  const [activeTab, setActiveTab] = useState('single');

  const { canView, loading } = usePermissions({
    featureName: 'Calls',
    featureId: 59,
  });

  useEffect(() => {
    if (location.pathname.includes('/bulk-calls')) {
      setActiveTab('bulk');
    } else {
      setActiveTab('single');
    }
  }, [location.pathname]);

  const handleTabChange = (tab) => {
    setActiveTab(tab);
    navigate(TAB_MAP[tab]);
  };

  // ✅ NEW: Block access if no view
  if (loading) return null;

  if (!canView) {
    return <div>Access Denied</div>;
  }

  return (
    <div className="space-y-6">
      {activeTab === 'single' ? (
        <SingleCall
          headerActions={
            <div className="inline-flex rounded-xl border border-blue-200 bg-white p-1 shadow-sm">
              <button
                type="button"
                onClick={() => handleTabChange('single')}
                className={`px-4 py-2 text-sm font-semibold rounded-lg transition-all ${
                  activeTab === 'single'
                    ? 'bg-blue-50 text-blue-700 border border-blue-200 shadow-sm'
                    : 'text-gray-600 hover:bg-blue-50'
                }`}
              >
                Single Call
              </button>
              <button
                type="button"
                onClick={() => handleTabChange('bulk')}
                className={`px-4 py-2 text-sm font-semibold rounded-lg transition-all ${
                  activeTab === 'bulk'
                    ? 'bg-blue-50 text-blue-700 border border-blue-200 shadow-sm'
                    : 'text-gray-600 hover:bg-blue-50'
                }`}
              >
                Multi Calls
              </button>
            </div>
          }
        />
      ) : (
        <BulkCalls
          headerActions={
            <div className="inline-flex rounded-xl border border-blue-200 bg-white p-1 shadow-sm">
              <button
                type="button"
                onClick={() => handleTabChange('single')}
                className={`px-4 py-2 text-sm font-semibold rounded-lg transition-all ${
                  activeTab === 'single'
                    ? 'bg-blue-50 text-blue-700 border border-blue-200 shadow-sm'
                    : 'text-gray-600 hover:bg-blue-50'
                }`}
              >
                Single Call
              </button>
              <button
                type="button"
                onClick={() => handleTabChange('bulk')}
                className={`px-4 py-2 text-sm font-semibold rounded-lg transition-all ${
                  activeTab === 'bulk'
                    ? 'bg-blue-50 text-blue-700 border border-blue-200 shadow-sm'
                    : 'text-gray-600 hover:bg-blue-50'
                }`}
              >
                Multi Calls
              </button>
            </div>
          }
        />
      )}
    </div>
  );
};

export default Calls;