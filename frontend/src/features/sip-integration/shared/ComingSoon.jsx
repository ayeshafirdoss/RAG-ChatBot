export default function ComingSoon({ title = 'Coming Soon' }) {
  return (
    <div className="rounded-xl border border-gray-200 bg-white p-8 shadow-sm">
      <h1 className="text-2xl font-bold text-gray-900">{title}</h1>
      <p className="mt-2 text-sm text-gray-500">
        This section is scaffolded and ready to be wired to backend APIs.
      </p>
    </div>
  );
}

