import { useMemo, useState } from 'react';
import { notificationsData } from '../data/notificationsData';

const folders = [
  { key: 'inbox', label: 'Inbox', icon: '📥' },
  { key: 'sent', label: 'Sent', icon: '📤' },
  { key: 'draft', label: 'Draft', icon: '📝' },
  { key: 'spam', label: 'Spam', icon: '🚫' },
  { key: 'trash', label: 'Trash', icon: '🗑️' },
];

const sortBy = [
  { key: 'starred', label: 'Starred', icon: '⭐' },
  { key: 'important', label: 'Important', icon: '⚠️' },
];

const labels = [
  { key: 'promotional', label: 'Promotional', color: 'bg-blue-100 text-blue-700' },
  { key: 'social', label: 'Social', color: 'bg-orange-100 text-orange-700' },
  { key: 'health', label: 'Health', color: 'bg-emerald-100 text-emerald-700' },
];

const attachmentsSeed = [
  { id: 'a1', title: 'adobe.pdf', size: '2MB' },
  { id: 'a2', title: 'abouts.html', size: '2MB' },
  { id: 'a3', title: 'cheese.zip', size: '2MB' },
];

const Notifications = () => {
  const [activeFilter, setActiveFilter] = useState('inbox');
  const [search, setSearch] = useState('');
  const [selectedId, setSelectedId] = useState(notificationsData[0]?.id ?? null);
  const [showCompose, setShowCompose] = useState(false);

  const visible = useMemo(() => {
    const term = search.trim().toLowerCase();
    return notificationsData.filter((item) => {
      if (['inbox', 'sent', 'draft', 'spam', 'trash'].includes(activeFilter)) {
        if (item.folder !== activeFilter) return false;
      }
      if (activeFilter === 'starred' && !item.starred) return false;
      if (activeFilter === 'important' && !item.important) return false;
      if (activeFilter === 'promotional' && item.label?.toLowerCase() !== 'promotional') return false;
      if (activeFilter === 'social' && item.label?.toLowerCase() !== 'social') return false;
      if (activeFilter === 'health' && item.label?.toLowerCase() !== 'health') return false;

      if (term) {
        const hay = `${item.from} ${item.subject} ${item.excerpt}`.toLowerCase();
        if (!hay.includes(term)) return false;
      }
      return true;
    });
  }, [activeFilter, search]);

  const selected = notificationsData.find((item) => item.id === selectedId) || visible[0];

  return (
    <div className="w-full">
      {/* Banner */}
      <div className="w-full bg-blue-50 border border-blue-100 rounded-xl px-6 py-5 flex items-center justify-between">
        <div>
          <div className="text-sm font-semibold text-gray-900">Email app</div>
          <div className="text-xs text-gray-600">Look at Inbox</div>
        </div>
        <div className="px-4 py-2 rounded-xl bg-blue-100 text-blue-700 text-xs font-semibold">
          Mail
        </div>
      </div>

      {/* Main container */}
      <div className="mt-4 w-full bg-white border border-gray-200 rounded-xl overflow-hidden">
        <div className="grid grid-cols-12">
          {/* LEFT: Filters */}
          <aside className="col-span-12 md:col-span-3 border-r border-gray-200 p-4">
            <button
              onClick={() => setShowCompose(true)}
              className="w-full mb-4 bg-blue-600 text-white text-sm py-2 rounded-lg"
            >
              Compose
            </button>

            <div className="space-y-1">
              {folders.map((f) => (
                <button
                  key={f.key}
                  type="button"
                  onClick={() => setActiveFilter(f.key)}
                  className={`w-full text-left px-3 py-2 rounded-lg text-sm font-medium transition-colors flex items-center gap-2 ${
                    activeFilter === f.key
                      ? 'bg-blue-100 text-blue-700'
                      : 'text-gray-700 hover:bg-gray-50'
                  }`}
                >
                  <span>{f.icon}</span>
                  {f.label}
                </button>
              ))}
            </div>

            <div className="mt-4 border-t border-gray-200 pt-4">
              <div className="text-xs font-semibold text-gray-600 mb-2">Sort By</div>
              <div className="space-y-1">
                {sortBy.map((s) => (
                  <button
                    key={s.key}
                    type="button"
                    onClick={() => setActiveFilter(s.key)}
                    className={`w-full text-left px-3 py-2 rounded-lg text-sm transition-colors flex items-center gap-2 ${
                      activeFilter === s.key
                        ? 'bg-blue-50 text-blue-700'
                        : 'text-gray-700 hover:bg-gray-50'
                    }`}
                  >
                    <span>{s.icon}</span>
                    {s.label}
                  </button>
                ))}
              </div>
            </div>

            <div className="mt-4 border-t border-gray-200 pt-4">
              <div className="text-xs font-semibold text-gray-600 mb-2">Labels</div>
              <div className="space-y-2">
                {labels.map((label) => (
                  <button
                    key={label.key}
                    type="button"
                    onClick={() => setActiveFilter(label.key)}
                    className={`w-full text-left px-3 py-2 rounded-lg text-sm ${label.color}`}
                  >
                    {label.label}
                  </button>
                ))}
              </div>
            </div>
          </aside>

          {/* MIDDLE: List */}
          <section className="col-span-12 md:col-span-4 border-r border-gray-200">
            <div className="p-4 border-b border-gray-200">
              <input
                type="text"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                placeholder="Search emails"
                className="w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm"
              />
            </div>

            <div className="max-h-[70vh] overflow-y-auto">
              {visible.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => setSelectedId(item.id)}
                  className={`w-full text-left px-4 py-3 border-b border-gray-100 transition-colors ${
                    selectedId === item.id ? 'bg-blue-50' : 'hover:bg-gray-50'
                  }`}
                >
                  <div className="flex items-start gap-3">
                    <input type="checkbox" className="mt-1" readOnly />
                    <img src={item.avatar} alt={item.from} className="h-9 w-9 rounded-full" />
                    <div className="min-w-0 flex-1">
                      <div className="text-sm font-semibold text-gray-900 truncate">
                        {item.from}
                      </div>
                      <div className="text-xs text-gray-600 truncate">{item.subject}</div>
                    </div>
                    <div className="text-xs text-gray-500 whitespace-nowrap">{item.time}</div>
                  </div>
                </button>
              ))}
            </div>
          </section>

          {/* RIGHT: Detail */}
          <section className="col-span-12 md:col-span-5 p-6">
            {selected ? (
              <>
                <div className="flex items-center gap-3">
                  <img src={selected.avatar} alt={selected.from} className="h-11 w-11 rounded-full" />
                  <div>
                    <div className="text-base font-semibold text-gray-900">{selected.subject}</div>
                    <div className="text-sm text-gray-600">{selected.from}</div>
                  </div>
                  <div className="ml-auto text-xs text-gray-500">{selected.time}</div>
                </div>

                <div
                  className="mt-4 text-sm text-gray-700"
                  dangerouslySetInnerHTML={{ __html: selected.content }}
                />

                <div className="mt-6 border-t border-gray-200 pt-4">
                  <div className="text-sm font-semibold text-gray-800 mb-2">
                    Attachments ({attachmentsSeed.length})
                  </div>
                  <div className="grid grid-cols-3 gap-3">
                    {attachmentsSeed.map((a) => (
                      <div
                        key={a.id}
                        className="flex items-center gap-2 rounded-lg border border-gray-200 p-2 text-xs"
                      >
                        <div className="h-7 w-7 rounded bg-gray-100 flex items-center justify-center">
                          📄
                        </div>
                        <div>
                          <div className="font-semibold text-gray-800">{a.title}</div>
                          <div className="text-gray-500">{a.size}</div>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>

                <div className="mt-4 flex gap-2">
                  <button className="px-3 py-1.5 border border-blue-300 text-blue-700 rounded-lg text-sm">
                    Reply
                  </button>
                  <button className="px-3 py-1.5 border border-blue-300 text-blue-700 rounded-lg text-sm">
                    Forward
                  </button>
                </div>
              </>
            ) : (
              <div className="text-sm text-gray-500">Select an email to view details.</div>
            )}
          </section>
        </div>
      </div>

      {/* Compose Modal */}
      {showCompose && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 px-4">
          <div className="w-full max-w-lg bg-white rounded-xl shadow-xl border border-gray-200 p-5">
            <div className="text-lg font-semibold mb-4">Compose Mail</div>
            <div className="space-y-3">
              <input className="w-full border rounded-md p-2 text-sm" placeholder="To" />
              <input className="w-full border rounded-md p-2 text-sm" placeholder="Subject" />
              <textarea className="w-full border rounded-md p-2 text-sm" rows={5} placeholder="Message" />
              <input type="file" className="w-full text-sm" />
              <div className="flex justify-end gap-2">
                <button className="px-4 py-2 bg-blue-600 text-white rounded-md text-sm">Send</button>
                <button
                  className="px-4 py-2 bg-gray-100 text-gray-700 rounded-md text-sm"
                  onClick={() => setShowCompose(false)}
                >
                  Cancel
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

export default Notifications;
