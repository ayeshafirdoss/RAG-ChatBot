export const DEFAULT_CONTEXT = {
  contextName: 'default',
  peerName: 'AI',
  type: 'peer',
  username: '',
  password: '',
  hostIp: '192.168.0.252',
  hostPort: '5060',
  fromUser: '',
  fromDomain: '192.168.0.252',
  authType: 'userpass',
  transport: 'udp',
  nat: true,
  directMedia: false,
  canReinvite: false,
  allowTransfer: true,
  acceptRefer: true,
  referContext: 'refer-redirect',
  generateInviteOnRefer: false,
  handleReferLocally: true,
  promiscuousRedirect: false,
  allowCodecs: 'ulaw',
  registrationRequired: false,
};

export const DEFAULT_DIALPLAN = {
  inboundDid: '69059012',
  inboundDestinationType: 'SIP',
  inboundDestinationIp: '192.168.0.252',
  inboundDialOptions: 'tTo',
  inboundTimeoutSeconds: 30,
  outboundDialPattern: '_X.',
  outboundCallerIdNumber: '69059012',
  outboundDestinationType: 'SIP',
  outboundPublicIp: '183.82.112.103',
  outboundDialOptions: 'tTo',
  outboundTimeoutSeconds: 30,
};

export const AUTH_TYPES = [
  { value: 'userpass', label: 'userpass' },
  { value: 'md5', label: 'md5' },
  { value: 'none', label: 'none' },
];

export const TRANSPORTS = [
  { value: 'udp', label: 'udp' },
  { value: 'tcp', label: 'tcp' },
  { value: 'tls', label: 'tls' },
];

export const DESTINATION_TYPES = [
  { value: 'SIP', label: 'SIP' },
  { value: 'PJSIP', label: 'PJSIP' },
  { value: 'IAX2', label: 'IAX2' },
];

export function buildSipConf(context, serverIp) {
  const yesNo = (v) => (v ? 'yes' : 'no');
  const peer = (context.peerName || 'AI').trim() || 'AI';
  const hostIp = (context.hostIp || serverIp || '').trim();
  const hostPort = (context.hostPort || '5060').trim();
  const fromDomain = (context.fromDomain || hostIp || '').trim();
  const lines = [
    `[${peer}]`,
    `type=${context.type || 'peer'}`,
    `host=${hostIp}`,
    `port=${hostPort}`,
    `username=${(context.username || '').trim()}`,
    `secret=${(context.password || '').trim()}`,
    `fromuser=${(context.fromUser || '').trim()}`,
    `fromdomain=${fromDomain}`,
    `context=${(context.contextName || 'default').trim()}`,
    `transport=${context.transport || 'udp'}`,
    `allow=${(context.allowCodecs || 'ulaw').trim()}`,
    `nat=${yesNo(context.nat)}`,
    `directmedia=${yesNo(context.directMedia)}`,
    `canreinvite=${yesNo(context.canReinvite)}`,
    `allowtransfer=${yesNo(context.allowTransfer)}`,
    `accept_refer=${yesNo(context.acceptRefer)}`,
    `refercontext=${(context.referContext || '').trim()}`,
    `generate_invite_on_refer=${yesNo(context.generateInviteOnRefer)}`,
    `handle_refer_locally=${yesNo(context.handleReferLocally)}`,
    `promiscredir=${yesNo(context.promiscuousRedirect)}`,
    context.registrationRequired ? '' : '; registration disabled',
  ].filter((l) => l !== '');
  return lines.join('\n');
}

export function buildExtensionsConf(dialplan, serverIp) {
  const dest = (type, ext, ip) => `${type}/${ext}@${ip}`;
  const inboundExt = String(dialplan.inboundDid || '').trim() || '69059012';
  const inboundType = dialplan.inboundDestinationType || 'SIP';
  const inboundIp = String(dialplan.inboundDestinationIp || '').trim() || serverIp;
  const inboundTimeout = Number(dialplan.inboundTimeoutSeconds || 30);
  const inboundOpts = String(dialplan.inboundDialOptions || '').trim() || 'tTo';

  const outboundPattern = String(dialplan.outboundDialPattern || '').trim() || '_X.';
  const outboundCid = String(dialplan.outboundCallerIdNumber || '').trim() || inboundExt;
  const outboundType = dialplan.outboundDestinationType || 'SIP';
  const outboundIp = String(dialplan.outboundPublicIp || '').trim() || '';
  const outboundTimeout = Number(dialplan.outboundTimeoutSeconds || 30);
  const outboundOpts = String(dialplan.outboundDialOptions || '').trim() || 'tTo';

  return [
    '[default]',
    `exten => ${outboundPattern},1,NoOp(TRANSFER FROM AI)`,
    ` same => n,Set(CALLERID(num)=${outboundCid})`,
    ` same => n,Dial(${dest(outboundType, '${EXTEN}', outboundIp)},${outboundTimeout},${outboundOpts})`,
    ` same => n,Hangup()`,
    '',
    `exten => ${inboundExt},1,NoOp(INBOUND DID)`,
    ` same => n,Dial(${dest(inboundType, '${EXTEN}', inboundIp)},${inboundTimeout},${inboundOpts})`,
    ` same => n,Hangup()`,
  ].join('\n');
}

export function normalizeStatus(value) {
  const raw = String(value || 'active').trim().toLowerCase();
  if (raw === 'active') return 'Active';
  if (raw === 'inactive') return 'Inactive';
  if (raw === 'pending') return 'Pending';
  return 'Active';
}

export function statusToApi(value) {
  return String(value || 'Active').trim().toLowerCase();
}
