const ActiveCallsWidget = ({ metrics }) => {
  const activeCalls = metrics?.calls?.active_live_calls ?? metrics?.calls?.active ?? 0;

  return (
    <div className="bg-gradient-to-r from-blue-600 to-blue-700 shadow rounded-lg p-6 text-white">
      <div className="flex items-center justify-between">
        <h3 className="text-lg font-semibold">Active Calls</h3>
        <span className="text-xs bg-white/20 px-2 py-1 rounded">live_calls</span>
      </div>
      <div className="text-4xl font-bold mt-3">{activeCalls}</div>
      <p className="mt-2 text-sm text-blue-100">
        Current active call count from `live_calls` table
      </p>
    </div>
  );
};

export default ActiveCallsWidget;
