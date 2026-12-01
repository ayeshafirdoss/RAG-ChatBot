import { useMemo } from 'react';
import {
  AUTH_TYPES,
  TRANSPORTS,
  DESTINATION_TYPES,
  buildSipConf,
  buildExtensionsConf,
} from '../utils/sipProvisioningUtils';

function Section({ step, title, subtitle, children, actions }) {
  return (
    <section className="rounded-xl border border-gray-200 bg-white shadow-sm overflow-hidden">
      <div className="border-b border-gray-100 px-6 py-5">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
          <div className="flex items-start gap-4">
            <div className="h-8 w-8 rounded-lg bg-blue-600 text-white grid place-items-center font-bold">
              {step}
            </div>
            <div>
              <h2 className="text-lg font-semibold text-gray-900">{title}</h2>
              {subtitle ? <p className="mt-1 text-sm text-gray-500">{subtitle}</p> : null}
            </div>
          </div>
          {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
        </div>
      </div>
      <div className="px-6 py-6">{children}</div>
    </section>
  );
}

function Field({ label, children }) {
  return (
    <label className="block">
      <div className="text-xs font-medium text-gray-700">{label}</div>
      <div className="mt-1">{children}</div>
    </label>
  );
}

function CodePreview({ title, filename, value }) {
  return (
    <div className="rounded-xl border border-gray-200 bg-white shadow-sm overflow-hidden">
      <div className="flex flex-col gap-1 border-b border-gray-100 px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="text-sm font-semibold text-gray-900">{title}</div>
        <div className="text-xs text-gray-500">Live preview · {filename}</div>
      </div>
      <div className="px-4 py-4 bg-gray-900 text-gray-100">
        <div className="text-[11px] uppercase tracking-wide text-gray-300">generated</div>
        <pre className="mt-3 overflow-x-auto text-xs leading-relaxed">
          <code>{value}</code>
        </pre>
      </div>
    </div>
  );
}

const inputClass = (readOnly) =>
  `w-full rounded-lg border border-gray-300 px-3 py-2 text-sm ${
    readOnly ? 'bg-gray-50 text-gray-700' : 'bg-white'
  }`;

export default function SipProvisioningForm({
  mode = 'create',
  customerName,
  onCustomerNameChange,
  server,
  onServerChange,
  serverIp,
  onServerIpChange,
  status,
  onStatusChange,
  context,
  onContextChange,
  dialplan,
  onDialplanChange,
  onSaveContext,
  onSaveDialplan,
  onSaveAll,
  onOperation,
  savingContext = false,
  savingDialplan = false,
  savingAll = false,
  showMetaFields = true,
  customerNameReadOnly = false,
}) {
  const readOnly = mode === 'view';
  const sipConf = useMemo(() => buildSipConf(context, serverIp), [context, serverIp]);
  const extensionsConf = useMemo(
    () => buildExtensionsConf(dialplan, serverIp),
    [dialplan, serverIp]
  );

  const handleOperation = (operation) => {
    if (readOnly) return;
    onOperation?.(operation);
  };

  return (
    <div className="space-y-6">
      {showMetaFields ? (
        <div className="rounded-xl border border-gray-200 bg-white p-5 shadow-sm">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Field label="Customer Name">
              <input
                value={customerName}
                readOnly={readOnly || customerNameReadOnly}
                onChange={(e) => onCustomerNameChange?.(e.target.value)}
                placeholder="Enter customer name"
                className={inputClass(readOnly || customerNameReadOnly)}
              />
            </Field>
            <Field label="Server">
              <select
                value={server}
                disabled={readOnly}
                onChange={(e) => onServerChange?.(e.target.value)}
                className={inputClass(readOnly)}
              >
                <option value="Mediant">Mediant</option>
                <option value="Asterisk">Asterisk</option>
              </select>
            </Field>
            <Field label="Server IP">
              <input
                value={serverIp}
                readOnly={readOnly}
                onChange={(e) => onServerIpChange?.(e.target.value)}
                className={inputClass(readOnly)}
              />
            </Field>
            <Field label="Status">
              <select
                value={status}
                disabled={readOnly}
                onChange={(e) => onStatusChange?.(e.target.value)}
                className={inputClass(readOnly)}
              >
                <option value="Active">Active</option>
                <option value="Inactive">Inactive</option>
                <option value="Pending">Pending</option>
              </select>
            </Field>
          </div>
        </div>
      ) : null}

      <Section
        step={1}
        title="Context Configuration"
        subtitle="Generates the customer's SIP peer context."
        actions={
          readOnly ? null : (
            <>
              {mode === 'create' ? (
                <button
                  type="button"
                  disabled={savingContext}
                  onClick={onSaveContext}
                  className="rounded-md border border-gray-200 bg-white px-4 py-2 text-sm font-semibold text-gray-700 hover:bg-gray-50 disabled:opacity-60"
                >
                  {savingContext ? 'Saving...' : 'Save Context'}
                </button>
              ) : null}
              <button
                type="button"
                onClick={() => handleOperation('sip_reload')}
                className="rounded-md border border-blue-200 bg-blue-50 px-4 py-2 text-sm font-semibold text-blue-700 hover:bg-blue-100"
              >
                SIP Reload
              </button>
              <button
                type="button"
                onClick={() => handleOperation('pjsip_reload')}
                className="rounded-md border border-blue-200 bg-blue-50 px-4 py-2 text-sm font-semibold text-blue-700 hover:bg-blue-100"
              >
                PJSIP Reload
              </button>
            </>
          )
        }
      >
        <div className="grid gap-6 lg:grid-cols-2">
          <div className="rounded-xl border border-gray-200 bg-gray-50 p-5">
            <div className="grid gap-4 md:grid-cols-2">
              <Field label="Context Name">
                <input
                  value={context.contextName}
                  readOnly={readOnly}
                  onChange={(e) => onContextChange((p) => ({ ...p, contextName: e.target.value }))}
                  className={inputClass(readOnly)}
                />
              </Field>
              <Field label="Peer Name">
                <input
                  value={context.peerName}
                  readOnly={readOnly}
                  onChange={(e) => onContextChange((p) => ({ ...p, peerName: e.target.value }))}
                  className={inputClass(readOnly)}
                />
              </Field>
              <Field label="Type">
                <select
                  value={context.type}
                  disabled={readOnly}
                  onChange={(e) => onContextChange((p) => ({ ...p, type: e.target.value }))}
                  className={inputClass(readOnly)}
                >
                  <option value="peer">peer</option>
                  <option value="friend">friend</option>
                  <option value="user">user</option>
                </select>
              </Field>
              <Field label="Authentication Type">
                <select
                  value={context.authType}
                  disabled={readOnly}
                  onChange={(e) => onContextChange((p) => ({ ...p, authType: e.target.value }))}
                  className={inputClass(readOnly)}
                >
                  {AUTH_TYPES.map((a) => (
                    <option key={a.value} value={a.value}>
                      {a.label}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Username">
                <input
                  value={context.username}
                  readOnly={readOnly}
                  onChange={(e) => onContextChange((p) => ({ ...p, username: e.target.value }))}
                  className={inputClass(readOnly)}
                />
              </Field>
              <Field label="Password">
                <input
                  type={readOnly ? 'text' : 'password'}
                  value={context.password}
                  readOnly={readOnly}
                  onChange={(e) => onContextChange((p) => ({ ...p, password: e.target.value }))}
                  className={inputClass(readOnly)}
                />
              </Field>
              <Field label="Host IP">
                <input
                  value={context.hostIp}
                  readOnly={readOnly}
                  onChange={(e) => onContextChange((p) => ({ ...p, hostIp: e.target.value }))}
                  className={inputClass(readOnly)}
                />
              </Field>
              <Field label="Host Port">
                <input
                  value={context.hostPort}
                  readOnly={readOnly}
                  onChange={(e) => onContextChange((p) => ({ ...p, hostPort: e.target.value }))}
                  className={inputClass(readOnly)}
                />
              </Field>
              <Field label="From User">
                <input
                  value={context.fromUser}
                  readOnly={readOnly}
                  onChange={(e) => onContextChange((p) => ({ ...p, fromUser: e.target.value }))}
                  className={inputClass(readOnly)}
                />
              </Field>
              <Field label="From Domain">
                <input
                  value={context.fromDomain}
                  readOnly={readOnly}
                  onChange={(e) => onContextChange((p) => ({ ...p, fromDomain: e.target.value }))}
                  className={inputClass(readOnly)}
                />
              </Field>
              <Field label="Transport">
                <select
                  value={context.transport}
                  disabled={readOnly}
                  onChange={(e) => onContextChange((p) => ({ ...p, transport: e.target.value }))}
                  className={inputClass(readOnly)}
                >
                  {TRANSPORTS.map((t) => (
                    <option key={t.value} value={t.value}>
                      {t.label}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Allow Codecs">
                <input
                  value={context.allowCodecs}
                  readOnly={readOnly}
                  onChange={(e) => onContextChange((p) => ({ ...p, allowCodecs: e.target.value }))}
                  className={inputClass(readOnly)}
                />
              </Field>
            </div>

            <div className="mt-4 grid gap-3 sm:grid-cols-2">
              {[
                ['NAT', 'nat'],
                ['Direct Media', 'directMedia'],
                ['Can Reinvite', 'canReinvite'],
                ['Allow Transfer', 'allowTransfer'],
                ['Accept REFER', 'acceptRefer'],
                ['Generate INVITE on REFER', 'generateInviteOnRefer'],
                ['Handle REFER Locally', 'handleReferLocally'],
                ['Promiscuous Redirect', 'promiscuousRedirect'],
                ['Registration Required', 'registrationRequired'],
              ].map(([label, key]) => (
                <label
                  key={key}
                  className="flex items-center gap-2 rounded-lg border border-gray-200 bg-white px-3 py-2 text-sm text-gray-700"
                >
                  <input
                    type="checkbox"
                    disabled={readOnly}
                    checked={!!context[key]}
                    onChange={(e) => onContextChange((p) => ({ ...p, [key]: e.target.checked }))}
                  />
                  <span className="font-medium">{label}</span>
                </label>
              ))}
              <Field label="Refer Context">
                <input
                  value={context.referContext}
                  readOnly={readOnly}
                  onChange={(e) => onContextChange((p) => ({ ...p, referContext: e.target.value }))}
                  className={inputClass(readOnly)}
                />
              </Field>
            </div>
          </div>

          <CodePreview title="Context config" filename="sip.conf" value={sipConf} />
        </div>
      </Section>

      <Section
        step={2}
        title="Dialplan Configuration"
        subtitle="Generates extensions.conf for inbound and outbound routing."
        actions={
          readOnly ? null : (
            <>
              {mode === 'create' ? (
                <button
                  type="button"
                  disabled={savingDialplan}
                  onClick={onSaveDialplan}
                  className="rounded-md border border-gray-200 bg-white px-4 py-2 text-sm font-semibold text-gray-700 hover:bg-gray-50 disabled:opacity-60"
                >
                  {savingDialplan ? 'Saving...' : 'Save Dialplan'}
                </button>
              ) : null}
              <button
                type="button"
                onClick={() => handleOperation('dialplan_reload')}
                className="rounded-md border border-blue-200 bg-blue-50 px-4 py-2 text-sm font-semibold text-blue-700 hover:bg-blue-100"
              >
                Dialplan Reload
              </button>
            </>
          )
        }
      >
        <div className="grid gap-6 lg:grid-cols-2">
          <div className="space-y-5">
            <div className="rounded-xl border border-gray-200 bg-gray-50 p-5">
              <div className="text-sm font-semibold text-gray-900">Incoming Calls</div>
              <div className="mt-4 grid gap-4 md:grid-cols-2">
                <Field label="Incoming DID">
                  <input
                    value={dialplan.inboundDid}
                    readOnly={readOnly}
                    onChange={(e) => onDialplanChange((p) => ({ ...p, inboundDid: e.target.value }))}
                    className={inputClass(readOnly)}
                  />
                </Field>
                <Field label="Destination Type">
                  <select
                    value={dialplan.inboundDestinationType}
                    disabled={readOnly}
                    onChange={(e) =>
                      onDialplanChange((p) => ({ ...p, inboundDestinationType: e.target.value }))
                    }
                    className={inputClass(readOnly)}
                  >
                    {DESTINATION_TYPES.map((d) => (
                      <option key={d.value} value={d.value}>
                        {d.label}
                      </option>
                    ))}
                  </select>
                </Field>
                <Field label="Destination IP">
                  <input
                    value={dialplan.inboundDestinationIp}
                    readOnly={readOnly}
                    onChange={(e) =>
                      onDialplanChange((p) => ({ ...p, inboundDestinationIp: e.target.value }))
                    }
                    className={inputClass(readOnly)}
                  />
                </Field>
                <Field label="Dial Options">
                  <input
                    value={dialplan.inboundDialOptions}
                    readOnly={readOnly}
                    onChange={(e) =>
                      onDialplanChange((p) => ({ ...p, inboundDialOptions: e.target.value }))
                    }
                    className={inputClass(readOnly)}
                  />
                </Field>
                <Field label="Timeout (s)">
                  <input
                    type="number"
                    min={1}
                    value={dialplan.inboundTimeoutSeconds}
                    readOnly={readOnly}
                    onChange={(e) =>
                      onDialplanChange((p) => ({
                        ...p,
                        inboundTimeoutSeconds: Number(e.target.value),
                      }))
                    }
                    className={inputClass(readOnly)}
                  />
                </Field>
              </div>
            </div>

            <div className="rounded-xl border border-gray-200 bg-gray-50 p-5">
              <div className="text-sm font-semibold text-gray-900">Outgoing Calls</div>
              <div className="mt-4 grid gap-4 md:grid-cols-2">
                <Field label="Dial Pattern">
                  <input
                    value={dialplan.outboundDialPattern}
                    readOnly={readOnly}
                    onChange={(e) =>
                      onDialplanChange((p) => ({ ...p, outboundDialPattern: e.target.value }))
                    }
                    className={inputClass(readOnly)}
                  />
                </Field>
                <Field label="Caller ID Number">
                  <input
                    value={dialplan.outboundCallerIdNumber}
                    readOnly={readOnly}
                    onChange={(e) =>
                      onDialplanChange((p) => ({ ...p, outboundCallerIdNumber: e.target.value }))
                    }
                    className={inputClass(readOnly)}
                  />
                </Field>
                <Field label="Destination SIP Server">
                  <select
                    value={dialplan.outboundDestinationType}
                    disabled={readOnly}
                    onChange={(e) =>
                      onDialplanChange((p) => ({ ...p, outboundDestinationType: e.target.value }))
                    }
                    className={inputClass(readOnly)}
                  >
                    {DESTINATION_TYPES.map((d) => (
                      <option key={d.value} value={d.value}>
                        {d.label}
                      </option>
                    ))}
                  </select>
                </Field>
                <Field label="Destination Public IP">
                  <input
                    value={dialplan.outboundPublicIp}
                    readOnly={readOnly}
                    onChange={(e) =>
                      onDialplanChange((p) => ({ ...p, outboundPublicIp: e.target.value }))
                    }
                    className={inputClass(readOnly)}
                  />
                </Field>
                <Field label="Dial Options">
                  <input
                    value={dialplan.outboundDialOptions}
                    readOnly={readOnly}
                    onChange={(e) =>
                      onDialplanChange((p) => ({ ...p, outboundDialOptions: e.target.value }))
                    }
                    className={inputClass(readOnly)}
                  />
                </Field>
                <Field label="Timeout (s)">
                  <input
                    type="number"
                    min={1}
                    value={dialplan.outboundTimeoutSeconds}
                    readOnly={readOnly}
                    onChange={(e) =>
                      onDialplanChange((p) => ({
                        ...p,
                        outboundTimeoutSeconds: Number(e.target.value),
                      }))
                    }
                    className={inputClass(readOnly)}
                  />
                </Field>
              </div>
            </div>
          </div>

          <CodePreview title="Dialplan config" filename="extensions.conf" value={extensionsConf} />
        </div>
      </Section>

      {mode === 'edit' ? (
        <div className="flex justify-end">
          <button
            type="button"
            disabled={savingAll}
            onClick={onSaveAll}
            className="rounded-md bg-blue-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-60"
          >
            {savingAll ? 'Saving...' : 'Save Changes'}
          </button>
        </div>
      ) : null}
    </div>
  );
}
