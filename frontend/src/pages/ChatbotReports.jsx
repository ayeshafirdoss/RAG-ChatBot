import { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { getBots } from '../services/botService';
import { getChatbotReport, getChatbotSession } from '../services/chatbotReportService';
import CallHistoryPagination from '../components/call-history/CallHistoryPagination';

const localDate = (date) => {
  const pad = (value) => String(value).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
};

const defaultRange = () => {
  const end = new Date();
  const start = new Date();
  start.setDate(end.getDate() - 14);
  return { start_date: localDate(start), end_date: localDate(end), bot_id: '' };
};

const money = (value) => {
  if (value == null || value === '') return '—';
  return Number(value).toFixed(4);
};

const when = (value) => {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value).replace('T', ' ').slice(0, 16);
  return date.toLocaleString();
};

export default function ChatbotReports() {
  const [filters, setFilters] = useState(defaultRange);
  const [applied, setApplied] = useState(defaultRange);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);
  const [selectedId, setSelectedId] = useState(null);

  const botsQuery = useQuery({
    queryKey: ['chatbot-report-bots'],
    queryFn: () => getBots(),
  });

  const reportQuery = useQuery({
    queryKey: ['chatbot-report', applied, page, pageSize],
    queryFn: () =>
      getChatbotReport({
        page,
        size: pageSize,
        bot_id: applied.bot_id || undefined,
        start_date: applied.start_date || undefined,
        end_date: applied.end_date || undefined,
      }),
    placeholderData: (prev) => prev,
  });

  const detailQuery = useQuery({
    queryKey: ['chatbot-session', selectedId],
    queryFn: () => getChatbotSession(selectedId),
    enabled: Boolean(selectedId),
  });

  const records = reportQuery.data?.records || reportQuery.data?.result || [];
  const summary = reportQuery.data?.summary || {};
  const total = reportQuery.data?.total || 0;
  const totalPages = reportQuery.data?.total_pages || 0;
  const bots = botsQuery.data || [];
  const detail = detailQuery.data;
  const billing = detail?.billing || detail?.metrics_json?.billing || {};
  const turns = Array.isArray(detail?.transcript) ? detail.transcript : [];

  const cards = useMemo(
    () => [
      { label: 'Sessions', value: summary.sessions ?? total },
      { label: 'Turns', value: summary.turns ?? 0 },
      { label: 'Tokens', value: summary.total_tokens ?? 0 },
      { label: 'Session amount', value: money(summary.query_amount) },
    ],
    [summary, total]
  );

  return (
    <div className="min-h-screen bg-slate-50 p-6">
      <div className="mx-auto max-w-[1400px] space-y-5">
        <div className="rounded-2xl border border-slate-200 bg-white px-6 py-5 shadow-sm">
          <h1 className="text-2xl font-bold text-slate-900">Chatbot Reports</h1>
          <p className="mt-1 text-sm text-slate-500">
            One row is one closed session. Cost is calculated from that session's input and output tokens when the chat is closed.
          </p>
        </div>

        <div className="grid gap-4 md:grid-cols-4">
          {cards.map((card) => (
            <div key={card.label} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
              <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">{card.label}</p>
              <p className="mt-1 text-2xl font-bold text-blue-700">{card.value}</p>
            </div>
          ))}
        </div>

        <div className="flex flex-wrap items-end gap-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <label className="text-xs font-semibold uppercase tracking-wider text-slate-500">
            From
            <input
              type="date"
              className="mt-1 block rounded-lg border border-slate-300 px-3 py-2 text-sm font-normal normal-case"
              value={filters.start_date}
              onChange={(e) => setFilters((prev) => ({ ...prev, start_date: e.target.value }))}
            />
          </label>
          <label className="text-xs font-semibold uppercase tracking-wider text-slate-500">
            To
            <input
              type="date"
              className="mt-1 block rounded-lg border border-slate-300 px-3 py-2 text-sm font-normal normal-case"
              value={filters.end_date}
              onChange={(e) => setFilters((prev) => ({ ...prev, end_date: e.target.value }))}
            />
          </label>
          <label className="text-xs font-semibold uppercase tracking-wider text-slate-500">
            Bot
            <select
              className="mt-1 block rounded-lg border border-slate-300 px-3 py-2 text-sm font-normal normal-case"
              value={filters.bot_id}
              onChange={(e) => setFilters((prev) => ({ ...prev, bot_id: e.target.value }))}
            >
              <option value="">All bots</option>
              {bots.map((bot) => (
                <option key={bot.bot_id} value={bot.bot_id}>
                  {bot.bot_name || `Bot ${bot.bot_id}`}
                </option>
              ))}
            </select>
          </label>
          <button
            type="button"
            className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-semibold text-white"
            onClick={() => {
              setPage(1);
              setApplied({ ...filters });
            }}
          >
            Apply
          </button>
        </div>

        <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 text-left text-xs uppercase tracking-wider text-slate-500">
              <tr>
                {['Session', 'Bot', 'Channel', 'Started', 'Queries', 'Rate', 'Amount', ''].map((heading) => (
                  <th key={heading} className="px-4 py-3">{heading}</th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {!records.length && (
                <tr>
                  <td colSpan={8} className="px-4 py-10 text-center text-slate-500">
                    {reportQuery.isLoading ? 'Loading sessions...' : 'No closed sessions in this range.'}
                  </td>
                </tr>
              )}
              {records.map((row) => (
                <tr key={row.session_id} className="hover:bg-slate-50">
                  <td className="px-4 py-3 font-mono text-xs text-slate-700">{row.session_id}</td>
                  <td className="px-4 py-3">{row.bot_name || row.bot_id}</td>
                  <td className="px-4 py-3 capitalize">{row.chat_channel || '—'}</td>
                  <td className="px-4 py-3 text-slate-600">{when(row.started_at)}</td>
                  <td className="px-4 py-3">{row.query_count ?? row.turn_count ?? 0}</td>
                  <td className="px-4 py-3">{row.query_rate == null ? '—' : row.query_rate}</td>
                  <td className="px-4 py-3 font-semibold text-slate-800">{money(row.query_amount)}</td>
                  <td className="px-4 py-3 text-right">
                    <button
                      type="button"
                      className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold"
                      onClick={() => setSelectedId(row.session_id)}
                    >
                      View
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <CallHistoryPagination
            page={page}
            pageSize={pageSize}
            total={total}
            totalPages={totalPages}
            rowsOnPage={records.length}
            onPageChange={setPage}
            onPageSizeChange={(size) => {
              setPageSize(size);
              setPage(1);
            }}
          />
        </div>
      </div>

      {selectedId && (
        <div className="fixed inset-0 z-40 flex justify-end bg-black/30" onClick={() => setSelectedId(null)}>
          <div
            className="h-full w-full max-w-xl overflow-y-auto bg-white p-6 shadow-xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-start justify-between gap-3">
              <div>
                <h2 className="text-lg font-bold text-slate-900">Session</h2>
                <p className="mt-1 break-all font-mono text-xs text-slate-500">{selectedId}</p>
              </div>
              <button type="button" className="text-sm text-slate-500" onClick={() => setSelectedId(null)}>
                Close
              </button>
            </div>

            {detailQuery.isLoading && <p className="mt-6 text-sm text-slate-500">Loading session...</p>}
            {detail && (
              <div className="mt-5 space-y-4">
                <div className="grid grid-cols-2 gap-3 text-sm">
                  <div className="rounded-lg bg-slate-50 p-3">
                    <p className="text-xs text-slate-500">Bot</p>
                    <p className="font-semibold">{detail.bot_name || detail.bot_id}</p>
                  </div>
                  <div className="rounded-lg bg-slate-50 p-3">
                    <p className="text-xs text-slate-500">Model</p>
                    <p className="font-semibold">{billing.model || detail.llm_model || '—'}</p>
                  </div>
                  <div className="rounded-lg bg-slate-50 p-3">
                    <p className="text-xs text-slate-500">Input tokens</p>
                    <p className="font-semibold">{billing.prompt_tokens ?? detail.prompt_tokens ?? 0}</p>
                  </div>
                  <div className="rounded-lg bg-slate-50 p-3">
                    <p className="text-xs text-slate-500">Output tokens</p>
                    <p className="font-semibold">{billing.completion_tokens ?? detail.completion_tokens ?? 0}</p>
                  </div>
                  <div className="rounded-lg bg-slate-50 p-3">
                    <p className="text-xs text-slate-500">Input cost</p>
                    <p className="font-semibold">{money(billing.input_cost_usd)}</p>
                  </div>
                  <div className="rounded-lg bg-slate-50 p-3">
                    <p className="text-xs text-slate-500">Output cost</p>
                    <p className="font-semibold">{money(billing.output_cost_usd)}</p>
                  </div>
                </div>
                <div className="rounded-lg border border-blue-100 bg-blue-50 px-4 py-3 text-sm">
                  Session amount {money(detail.query_amount ?? billing.query_amount)} at rate {detail.query_rate ?? billing.query_rate ?? '—'}
                  {billing.priced === false && (
                    <span className="mt-1 block text-xs text-blue-800">
                      This model has no stored price, so the token count is kept and the charge is zero.
                    </span>
                  )}
                </div>
                <div className="space-y-3">
                  {turns.map((turn, index) => (
                    <div key={turn.turn || index} className="rounded-lg border border-slate-200 p-3 text-sm">
                      <p className="text-xs font-semibold uppercase text-slate-400">Turn {turn.turn || index + 1}</p>
                      <p className="mt-2 text-slate-800"><span className="font-semibold">User: </span>{turn.user_response}</p>
                      <p className="mt-2 text-slate-800"><span className="font-semibold">Bot: </span>{turn.bot_response}</p>
                    </div>
                  ))}
                  {!turns.length && <p className="text-sm text-slate-500">This session has no saved turns.</p>}
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
