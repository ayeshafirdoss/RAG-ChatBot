/** Convert http(s) URLs to ws(s) for WebSocket connections. */
export function normalizeWsUrl(url) {
  if (!url || typeof url !== 'string') return url;
  const trimmed = url.trim();
  if (!trimmed) return url;

  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol === 'http:') {
      parsed.protocol = 'ws:';
    } else if (parsed.protocol === 'https:') {
      parsed.protocol = 'wss:';
    }
    return parsed.toString();
  } catch {
    if (trimmed.startsWith('http://')) {
      return `ws://${trimmed.slice('http://'.length)}`;
    }
    if (trimmed.startsWith('https://')) {
      return `wss://${trimmed.slice('https://'.length)}`;
    }
    return trimmed;
  }
}

/** Append bot_id query param so voicebot loads the correct bot + TTS voice. */
export function appendBotIdToWsUrl(url, botId) {
  const normalized = normalizeWsUrl(url);
  if (!normalized || !botId) return normalized;
  try {
    const parsed = new URL(normalized);
    parsed.searchParams.set('bot_id', String(botId));
    return parsed.toString();
  } catch {
    const separator = normalized.includes('?') ? '&' : '?';
    return `${normalized}${separator}bot_id=${encodeURIComponent(String(botId))}`;
  }
}
