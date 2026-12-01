import CallCard from './CallCard';

const CallList = ({ calls = [] }) => {
  if (calls.length === 0) {
    return (
      <div className="text-center py-12 text-gray-500">No calls available</div>
    );
  }

  return (
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
      {calls.map((call) => (
        <CallCard key={call.call_id} call={call} />
      ))}
    </div>
  );
};

export default CallList;
