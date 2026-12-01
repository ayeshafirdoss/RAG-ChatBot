/**
 * Generic helpers for bot dynamic variables (no domain-specific fields).
 */

const RESERVED = new Set([
  'bot_id',
  'botId',
  'platform_agent_id',
  'public_key',
  'call_sid',
  'sample_rate',
  'dynamic_variables',
  'variables',
]);

export function getBotDynamicVariables(bot) {
  if (!bot) return [];
  const raw =
    bot.dynamic_variables
    || bot.voice_settings?.dynamic_variables
    || bot.voice_settings?.dynamicVariables
    || [];
  if (!Array.isArray(raw)) return [];
  return raw
    .map((v) => ({
      name: String(v?.name || v?.variable_name || '').trim(),
      display_name: String(v?.display_name || v?.displayName || v?.name || '').trim(),
      description: String(v?.description || '').trim(),
      required: !!(v?.required ?? v?.is_required),
      default_value: v?.default_value != null ? String(v.default_value) : (v?.default != null ? String(v.default) : ''),
    }))
    .filter((v) => v.name);
}

/** Build empty value map for a list of definitions */
export function emptyVariableValues(definitions) {
  const out = {};
  (definitions || []).forEach((d) => {
    out[d.name] = d.default_value || '';
  });
  return out;
}

export function missingRequiredVariables(definitions, values) {
  const missing = [];
  (definitions || []).forEach((d) => {
    if (!d.required) return;
    const val = (values?.[d.name] ?? '').toString().trim();
    if (!val) missing.push(d.name);
  });
  return missing;
}

/** Nested payload: custom_field.dynamic_variables = { name: value, ... } */
export function packDynamicVariableValues(values) {
  const nested = {};
  Object.entries(values || {}).forEach(([key, value]) => {
    const k = String(key || '').trim();
    if (!k || RESERVED.has(k)) return;
    nested[k] = value == null ? '' : String(value);
  });
  return nested;
}
