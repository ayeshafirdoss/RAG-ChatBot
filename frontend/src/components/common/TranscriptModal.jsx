import { useEffect, useMemo, useRef, useState } from 'react';
import Cookies from 'js-cookie';
import { API_BASE_URL } from '../../utils/constants';

const TranscriptModal = ({
  open,
  onClose,
  callSid,
  data,
  loading,
  error,
  onRefresh,
  autoRefreshMs = 3000,
  updatedAt,
}) => {
  const endRef = useRef(null);

  const [liveEntries, setLiveEntries] = useState([]);
  const [sseError, setSseError] = useState('');

  const entries = useMemo(() => {
    if (Array.isArray(data?.transcriptions)) return data.transcriptions;
    if (Array.isArray(data?.records)) return data.records;
    return [];
  }, [data]);

  useEffect(() => {
    setLiveEntries(entries);
  }, [entries]);

  /**
   * ✅ FIXED SSE IMPLEMENTATION
   * - Uses access token from cookies
   * - Passes token via query param (since headers not supported)
   */
  useEffect(() => {
    if (!open) return;
    if (!callSid) return;

    let es;
    setSseError('');

    try {
      const base = API_BASE_URL || '';

      // ✅ Get access token from cookie
      const accessToken = Cookies.get('user_access_token') || '';

      // ✅ Pass token in query param
      const url = `${base}/api/v1/live-calls/${encodeURIComponent(
        callSid
      )}/transcript/stream?access_token=${encodeURIComponent(accessToken)}`;

      es = new EventSource(url);

      es.onmessage = (evt) => {
        if (!evt?.data) return;
        try {
          const entry = JSON.parse(evt.data);
          setLiveEntries((prev) => [...prev, entry]);
        } catch (e) {
          // ignore malformed data
        }
      };

      es.onerror = () => {
        setSseError('Live updates unavailable');
        es.close();
      };
    } catch (e) {
      setSseError('Live updates unavailable');
    }

    return () => {
      if (es) es.close();
    };
  }, [open, callSid]);

  useEffect(() => {
    if (endRef.current) {
      endRef.current.scrollIntoView({ behavior: 'smooth' });
    }
  }, [liveEntries, loading]);

  const renderBubble = (item, idx) => {
    const role = String(item.role || item.type || '').toLowerCase();
    const sender = role === 'user' ? 'user' : 'bot';
    const text = item.transcription || item.text || '';
    const timestamp = item.timestamp || '';

    const bubbleStyle = {
      maxWidth: '75%',
      borderRadius: '16px',
      padding: '10px 14px',
      fontSize: '14px',
      lineHeight: 1.4,
      boxShadow: '0 1px 2px rgba(0,0,0,0.06)',
      background: sender === 'user' ? '#2563eb' : '#e5e7eb',
      color: sender === 'user' ? '#ffffff' : '#111827',
      alignSelf: sender === 'user' ? 'flex-end' : 'flex-start',
      borderBottomRightRadius: sender === 'user' ? '6px' : '16px',
      borderBottomLeftRadius: sender === 'user' ? '16px' : '6px',
      animation: 'fadeIn 0.2s ease',
      whiteSpace: 'pre-wrap',
      wordBreak: 'break-word',
    };

    const metaStyle = {
      marginTop: '6px',
      fontSize: '11px',
      color: sender === 'user' ? 'rgba(255,255,255,0.8)' : '#6b7280',
      textAlign: sender === 'user' ? 'right' : 'left',
    };

    return (
      <div key={`${sender}-${idx}`} style={bubbleStyle}>
        <div>{text}</div>
        <div style={metaStyle}>{timestamp}</div>
      </div>
    );
  };

  const containerStyle = {
    borderRadius: '14px',
    border: '1px solid #e5e7eb',
    background: '#f7f7f8',
  };

  const chatStyle = {
    height: '460px',
    overflowY: 'auto',
    padding: '16px',
    display: 'flex',
    flexDirection: 'column',
    gap: '10px',
  };

  const typingStyle = {
    maxWidth: '75%',
    borderRadius: '16px',
    padding: '10px 14px',
    fontSize: '14px',
    background: '#e5e7eb',
    color: '#374151',
    alignSelf: 'flex-start',
    borderBottomLeftRadius: '6px',
  };

  const typingDots = {
    display: 'inline-flex',
    gap: '6px',
    alignItems: 'center',
  };

  if (!open) return null;

  return (
    <div style={{ position: 'fixed', inset: 0, zIndex: 60 }}>
      <div
        onClick={onClose}
        style={{
          position: 'absolute',
          inset: 0,
          background: 'rgba(107,114,128,0.7)',
        }}
      />
      <div
        style={{
          position: 'relative',
          maxWidth: 900,
          margin: '6vh auto',
          background: '#ffffff',
          borderRadius: 14,
          boxShadow: '0 20px 40px rgba(0,0,0,0.18)',
          border: '1px solid #e5e7eb',
          overflow: 'hidden',
        }}
      >
        <div
          style={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            padding: '12px 16px',
            borderBottom: '1px solid #e5e7eb',
            background: '#f9fafb',
          }}
        >
          <div style={{ fontWeight: 600, fontSize: 15 }}>
            Live Call Transcript {callSid ? `• ${callSid}` : ''}
            {updatedAt && (
              <span style={{ marginLeft: 8, fontSize: 12, color: '#6b7280' }}>
                Updated {new Date(updatedAt).toLocaleTimeString()}
              </span>
            )}
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <button
              type="button"
              onClick={() => callSid && onRefresh?.(callSid)}
              style={{
                border: '1px solid #e5e7eb',
                background: '#ffffff',
                padding: '6px 10px',
                borderRadius: 8,
                fontSize: 12,
                cursor: 'pointer',
              }}
            >
              Refresh
            </button>

            <button
              type="button"
              onClick={onClose}
              style={{
                border: 'none',
                background: 'transparent',
                fontSize: 18,
                cursor: 'pointer',
                color: '#6b7280',
              }}
            >
              ×
            </button>
          </div>
        </div>

        <div style={containerStyle}>
          <div style={chatStyle}>
            {liveEntries.length === 0 && !loading && (
              <div style={{ fontSize: '14px', color: '#6b7280' }}>
                No transcript messages yet.
              </div>
            )}

            {liveEntries.map(renderBubble)}

            {loading && (
              <div style={typingStyle}>
                <div style={typingDots}>
                  <span style={{ width: 6, height: 6, borderRadius: 999, background: '#9ca3af' }} />
                  <span style={{ width: 6, height: 6, borderRadius: 999, background: '#9ca3af' }} />
                  <span style={{ width: 6, height: 6, borderRadius: 999, background: '#9ca3af' }} />
                  <span style={{ fontSize: 12, color: '#6b7280' }}>Typing…</span>
                </div>
              </div>
            )}

            {(error || sseError) && !loading && (
              <div style={{ fontSize: '13px', color: '#dc2626' }}>
                {error || sseError}
              </div>
            )}

            <div ref={endRef} />
          </div>
        </div>
      </div>
    </div>
  );
};

export default TranscriptModal;