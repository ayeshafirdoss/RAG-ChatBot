export function collectOutboundCallerIds(trunks = []) {
  const seen = new Set();
  const options = [];

  for (const trunk of trunks || []) {
    const routeType = String(trunk?.route_type || '').toLowerCase();
    if (routeType !== 'outbound') continue;
    const status = String(trunk?.status || '').toLowerCase();
    if (status && status !== 'active') continue;

    const dids = Array.isArray(trunk?.did_numbers)
      ? trunk.did_numbers
      : String(trunk?.did_numbers || '')
          .split(/[,;\s]+/)
          .map((did) => did.trim())
          .filter(Boolean);

    const prefix = String(trunk?.add_digits || '').replace(/\D/g, '');
    const trunkName = trunk?.trunk_name || `Route ${trunk?.trunk_id || ''}`.trim();

    for (const did of dids) {
      const value = String(did).trim();
      if (!value || seen.has(value)) continue;
      seen.add(value);
      options.push({
        value,
        prefix,
        trunkId: trunk?.trunk_id,
        trunkName,
        label: prefix
          ? `${value} — ${trunkName} (prefix ${prefix})`
          : `${value} — ${trunkName}`,
      });
    }
  }

  return options;
}
