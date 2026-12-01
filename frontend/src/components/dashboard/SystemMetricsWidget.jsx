const SystemMetricsWidget = ({ metrics, health }) => {
  const systemStatus = metrics?.system?.status || 'unknown';
  const poolMetrics = metrics?.database?.connection_pool || {};

  return (
    <div className="bg-white shadow rounded-lg p-6">
      <h3 className="text-lg font-medium text-gray-900 mb-4">
        System Metrics
      </h3>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <div>
          <div className="text-sm text-gray-500">System Status</div>
          <div className="text-lg font-semibold text-gray-900 capitalize">
            {systemStatus}
          </div>
        </div>
        <div>
          <div className="text-sm text-gray-500">Database Pool</div>
          <div className="text-lg font-semibold text-gray-900">
            {poolMetrics.utilization_percent || 0}% utilized
          </div>
        </div>
      </div>
    </div>
  );
};

export default SystemMetricsWidget;
