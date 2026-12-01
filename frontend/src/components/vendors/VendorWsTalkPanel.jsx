import { useEffect, useRef, useState } from 'react';
import toast from 'react-hot-toast';
import {
  createRawWsTalkSession,
  createVendorWsTalkSession,
} from '../../services/vendorService';
import { API_BASE_URL } from '../../utils/constants';

const SAMPLE_RATE = 16000;
const FRAME_SAMPLES = Math.floor(SAMPLE_RATE * 0.02); // 20ms

function toWsBase(httpBase) {
  // Prefer current page protocol so https pages always use wss (mixed-content safe).
  if (typeof window !== 'undefined') {
    const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    return `${proto}//${window.location.host}`;
  }
  return String(httpBase || '')
    .replace(/^https:/i, 'wss:')
    .replace(/^http:/i, 'ws:');
}

function floatTo16BitPCM(float32) {
  const out = new Int16Array(float32.length);
  for (let i = 0; i < float32.length; i += 1) {
    const s = Math.max(-1, Math.min(1, float32[i]));
    out[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
  }
  return out;
}

/** Average-window downsample (avoids aliasing from naive pick-one). */
function downsampleBuffer(buffer, inputRate, outputRate) {
  if (inputRate === outputRate) return buffer;
  const ratio = inputRate / outputRate;
  const newLen = Math.floor(buffer.length / ratio);
  const result = new Float32Array(newLen);
  for (let i = 0; i < newLen; i += 1) {
    const start = Math.floor(i * ratio);
    const end = Math.min(buffer.length, Math.floor((i + 1) * ratio));
    let sum = 0;
    let count = 0;
    for (let j = start; j < end; j += 1) {
      sum += buffer[j];
      count += 1;
    }
    result[i] = count ? sum / count : 0;
  }
  return result;
}

function applySoftGain(float32, gain = 2.5) {
  const out = new Float32Array(float32.length);
  for (let i = 0; i < float32.length; i += 1) {
    out[i] = Math.max(-1, Math.min(1, float32[i] * gain));
  }
  return out;
}

function bytesToBase64(bytes) {
  let binary = '';
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
  }
  return btoa(binary);
}

function base64ToInt16(b64) {
  const binary = atob(b64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
  return new Int16Array(bytes.buffer);
}

/**
 * Talk to a vendor bot over WebsocketUrl (browser mic/speaker).
 * Does not place a telephony call and does not use LiveKit.
 */
export default function VendorWsTalkPanel({ vendorId = null, defaultWebsocketUrl = '' }) {
  const [fromNumber, setFromNumber] = useState('1000');
  const [toNumber, setToNumber] = useState('2000');
  const [pasteUrl, setPasteUrl] = useState(defaultWebsocketUrl || '');
  const [protocol, setProtocol] = useState(''); // auto
  const [sampleRate, setSampleRate] = useState(''); // auto → server picks (Kapture=8000)
  const [status, setStatus] = useState('idle');
  const [logs, setLogs] = useState([]);
  const [busy, setBusy] = useState(false);

  const wsRef = useRef(null);
  const audioCtxRef = useRef(null);
  const mediaStreamRef = useRef(null);
  const processorRef = useRef(null);
  const playTimeRef = useRef(0);
  const pcmCarryRef = useRef(new Int16Array(0));

  const pushLog = (line) => {
    setLogs((prev) => [`${new Date().toLocaleTimeString()}  ${line}`, ...prev].slice(0, 40));
  };

  const cleanupAudio = async () => {
    try {
      processorRef.current?.disconnect();
    } catch {
      /* ignore */
    }
    processorRef.current = null;
    if (mediaStreamRef.current) {
      mediaStreamRef.current.getTracks().forEach((t) => t.stop());
      mediaStreamRef.current = null;
    }
    if (audioCtxRef.current) {
      try {
        await audioCtxRef.current.close();
      } catch {
        /* ignore */
      }
      audioCtxRef.current = null;
    }
    playTimeRef.current = 0;
    pcmCarryRef.current = new Int16Array(0);
  };

  const hangup = async () => {
    try {
      if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
        wsRef.current.send(JSON.stringify({ type: 'hangup' }));
        wsRef.current.close();
      }
    } catch {
      /* ignore */
    }
    wsRef.current = null;
    await cleanupAudio();
    setStatus('idle');
    setBusy(false);
    pushLog('Hung up');
  };

  useEffect(() => () => {
    hangup();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const playPcm16 = (int16) => {
    const ctx = audioCtxRef.current;
    if (!ctx || !int16?.length) return;
    const f32 = new Float32Array(int16.length);
    for (let i = 0; i < int16.length; i += 1) f32[i] = int16[i] / 32768;
    const buffer = ctx.createBuffer(1, f32.length, SAMPLE_RATE);
    buffer.copyToChannel(f32, 0);
    const src = ctx.createBufferSource();
    src.buffer = buffer;
    src.connect(ctx.destination);
    const now = ctx.currentTime;
    const startAt = Math.max(now + 0.02, playTimeRef.current);
    src.start(startAt);
    playTimeRef.current = startAt + buffer.duration;
  };

  const startMic = async (ws) => {
    const mediaDevices = navigator.mediaDevices;
    if (!mediaDevices?.getUserMedia) {
      const insecure =
        typeof window !== 'undefined' &&
        window.isSecureContext === false &&
        window.location.hostname !== 'localhost' &&
        window.location.hostname !== '127.0.0.1';
      throw new Error(
        insecure
          ? 'Microphone blocked on HTTP. Open https://convoxbots.deepijatel.in (secure context required for getUserMedia).'
          : 'Microphone API unavailable in this browser.'
      );
    }
    const stream = await mediaDevices.getUserMedia({
      audio: {
        channelCount: 1,
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
        sampleRate: SAMPLE_RATE,
      },
    });
    mediaStreamRef.current = stream;
    // Prefer 16 kHz graph when the browser allows it (better for bot STT).
    let ctx;
    try {
      ctx = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: SAMPLE_RATE });
    } catch {
      ctx = new (window.AudioContext || window.webkitAudioContext)();
    }
    if (ctx.state === 'suspended') {
      await ctx.resume();
    }
    audioCtxRef.current = ctx;
    pushLog(`AudioContext sampleRate=${ctx.sampleRate}`);
    const source = ctx.createMediaStreamSource(stream);
    const processor = ctx.createScriptProcessor(4096, 1, 1);
    processorRef.current = processor;

    let framesSent = 0;
    processor.onaudioprocess = (event) => {
      if (!ws || ws.readyState !== WebSocket.OPEN) return;
      const input = event.inputBuffer.getChannelData(0);
      // Resample 48k/44.1k → 16k with averaging, then gentle gain for STT.
      const down = applySoftGain(downsampleBuffer(input, ctx.sampleRate, SAMPLE_RATE), 2.8);
      const pcm = floatTo16BitPCM(down);
      const merged = new Int16Array(pcmCarryRef.current.length + pcm.length);
      merged.set(pcmCarryRef.current, 0);
      merged.set(pcm, pcmCarryRef.current.length);
      let offset = 0;
      while (offset + FRAME_SAMPLES <= merged.length) {
        const frame = merged.subarray(offset, offset + FRAME_SAMPLES);
        const bytes = new Uint8Array(frame.buffer, frame.byteOffset, frame.byteLength);
        // Always stream (incl. quiet frames) — bot VAD needs continuity.
        ws.send(
          JSON.stringify({
            type: 'audio',
            sample_rate: SAMPLE_RATE,
            payload: bytesToBase64(bytes),
          })
        );
        framesSent += 1;
        if (framesSent === 1 || framesSent % 50 === 0) {
          let sum = 0;
          for (let i = 0; i < frame.length; i += 1) sum += Math.abs(frame[i]);
          const avg = Math.round(sum / frame.length);
          pushLog(`mic uplink frames=${framesSent} avg_amp=${avg} ctx=${ctx.sampleRate}→${SAMPLE_RATE}`);
        }
        offset += FRAME_SAMPLES;
      }
      pcmCarryRef.current = merged.subarray(offset);
    };

    // Keep processor alive without playing mic into speakers (avoids feedback).
    const mute = ctx.createGain();
    mute.gain.value = 0;
    source.connect(processor);
    processor.connect(mute);
    mute.connect(ctx.destination);
  };

  const connectSession = async (session) => {
    const path = session.ws_path;
    const wsUrl = `${toWsBase(API_BASE_URL)}${path}`;
    pushLog(`Connecting ${wsUrl}`);
    const ws = new WebSocket(wsUrl);
    wsRef.current = ws;

    ws.onopen = async () => {
      setStatus('connected');
      pushLog('Browser socket open');
      try {
        await startMic(ws);
        pushLog('Microphone started');
      } catch (err) {
        pushLog(`Mic error: ${err.message || err}`);
        toast.error('Microphone permission required');
        hangup();
      }
    };

    ws.onmessage = (ev) => {
      let msg;
      try {
        msg = JSON.parse(ev.data);
      } catch {
        return;
      }
      const type = msg.type;
      if (type === 'ready') {
        pushLog(`Ready call_sid=${msg.call_sid} wire=${msg.wire_encoding}@${msg.wire_sample_rate}`);
        if (msg.wire_sample_rate) {
          pushLog(`STT wire rate ${msg.wire_sample_rate} Hz (mic 16 kHz resampled on server)`);
        }
      } else if (type === 'status') {
        pushLog(String(msg.message || 'status'));
      } else if (type === 'error') {
        pushLog(`ERROR: ${msg.message}`);
        toast.error(msg.message || 'Talk failed');
      } else if (type === 'transcript') {
        pushLog(`bot: ${msg.text}`);
      } else if (type === 'audio' && msg.payload) {
        playPcm16(base64ToInt16(msg.payload));
      } else if (type === 'clear') {
        playTimeRef.current = audioCtxRef.current?.currentTime || 0;
      } else if (type === 'closed') {
        pushLog('Session closed');
        if (msg.recording_path) {
          pushLog(`Recording: ${msg.recording_path}`);
        }
        if (msg.transcript_path) {
          pushLog(`Transcript: ${msg.transcript_path}`);
        }
        if (msg.duration_sec != null) {
          pushLog(`Duration: ${msg.duration_sec}s`);
        }
        hangup();
      }
    };

    ws.onerror = () => {
      pushLog('WebSocket error (check nginx Upgrade for /api/v1/ws-talk/)');
      toast.error('Talk WebSocket error');
    };
    ws.onclose = (ev) => {
      pushLog(`WebSocket closed code=${ev.code} reason=${ev.reason || '-'}`);
      setBusy(false);
      setStatus('idle');
      cleanupAudio();
    };
  };

  const startTalk = async () => {
    if (busy) return;
    setBusy(true);
    setStatus('starting');
    try {
      let session;
      if (vendorId) {
        session = await createVendorWsTalkSession(vendorId, {
          From: fromNumber,
          To: toNumber,
          protocol: protocol || undefined,
          sample_rate: sampleRate ? Number(sampleRate) : undefined,
        });
      } else {
        if (!pasteUrl.trim()) {
          toast.error('Enter a Websocket URL or open an existing vendor');
          setBusy(false);
          setStatus('idle');
          return;
        }
        session = await createRawWsTalkSession({
          websocket_url: pasteUrl.trim(),
          From: fromNumber,
          To: toNumber,
          protocol: protocol || undefined,
          sample_rate: sampleRate ? Number(sampleRate) : undefined,
        });
      }
      pushLog(
        `Format proto=${session.protocol || '?'} wire=${session.wire_encoding}@${session.wire_sample_rate}`
      );
      pushLog(`Session ${session.session_id?.slice(0, 8)}…`);
      if (session.resolved_websocket_url) {
        pushLog(`Bot WS (vendor): ${session.resolved_websocket_url}`);
      }
      pushLog('Browser connects to our proxy /api/v1/ws-talk/… then server opens the bot WS above');
      await connectSession(session);
    } catch (err) {
      const detail = err?.response?.data?.detail || err?.message || 'Failed to start talk';
      toast.error(typeof detail === 'string' ? detail : JSON.stringify(detail));
      pushLog(`Start failed: ${typeof detail === 'string' ? detail : JSON.stringify(detail)}`);
      setBusy(false);
      setStatus('idle');
    }
  };

  const talking = status === 'connected' || status === 'starting';

  return (
    <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-4 space-y-3">
      <div>
        <h4 className="text-sm font-semibold text-emerald-900">Talk to bot (Websocket only)</h4>
        <p className="text-xs text-emerald-800/80">
          Uses your vendor WebsocketUrl — no phone call, no LiveKit, does not touch Call Service.
          Open this page over <strong>HTTPS</strong> (mic APIs are blocked on plain HTTP), allow
          microphone, then speak after status shows <code>start_sent</code>.
        </p>
      </div>

      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
        <label className="text-xs text-emerald-900">
          From
          <input
            value={fromNumber}
            onChange={(e) => setFromNumber(e.target.value)}
            disabled={talking}
            className="mt-1 w-full rounded-lg border border-emerald-200 bg-white px-2 py-1.5 text-sm"
          />
        </label>
        <label className="text-xs text-emerald-900">
          To
          <input
            value={toNumber}
            onChange={(e) => setToNumber(e.target.value)}
            disabled={talking}
            className="mt-1 w-full rounded-lg border border-emerald-200 bg-white px-2 py-1.5 text-sm"
          />
        </label>
      </div>

      {!vendorId && (
        <label className="block text-xs text-emerald-900">
          Websocket URL
          <input
            value={pasteUrl}
            onChange={(e) => setPasteUrl(e.target.value)}
            disabled={talking}
            placeholder="wss://…/ws"
            className="mt-1 w-full rounded-lg border border-emerald-200 bg-white px-2 py-1.5 text-sm font-mono"
          />
        </label>
      )}

      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
        <label className="block text-xs text-emerald-900">
          Protocol
          <select
            value={protocol}
            onChange={(e) => setProtocol(e.target.value)}
            disabled={talking}
            className="mt-1 w-full rounded-lg border border-emerald-200 bg-white px-2 py-1.5 text-sm"
          >
            <option value="">Auto (Kapture → exotel)</option>
            <option value="exotel">exotel</option>
            <option value="convox">convox</option>
          </select>
        </label>
        <label className="block text-xs text-emerald-900">
          Sample rate
          <select
            value={sampleRate}
            onChange={(e) => setSampleRate(e.target.value)}
            disabled={talking}
            className="mt-1 w-full rounded-lg border border-emerald-200 bg-white px-2 py-1.5 text-sm"
          >
            <option value="">Auto (Kapture → 16000)</option>
            <option value="16000">16000</option>
            <option value="8000">8000</option>
          </select>
        </label>
      </div>
      <p className="text-[11px] text-emerald-800/70">
        For <strong>bajaj_kapture</strong> (orchestrator) leave Auto. Expect{' '}
        <code>exotel / linear16@8000</code>. Wait for <code>mic_enabled</code>, then speak.
        Log should show <code>mic uplink</code> with rising <code>avg_amp</code> while talking.
      </p>

      <div className="flex flex-wrap items-center gap-2">
        {!talking ? (
          <button
            type="button"
            onClick={startTalk}
            disabled={busy}
            className="rounded-lg border border-emerald-400 bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-700 disabled:opacity-50"
          >
            Start talk
          </button>
        ) : (
          <button
            type="button"
            onClick={hangup}
            className="rounded-lg border border-red-300 bg-red-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-red-700"
          >
            Hang up
          </button>
        )}
        <span className="text-xs text-emerald-900">Status: {status}</span>
      </div>

      <textarea
        readOnly
        rows={6}
        value={logs.join('\n')}
        placeholder="Session log…"
        className="w-full rounded-lg border border-emerald-200 bg-white px-3 py-2 text-xs font-mono text-emerald-950"
      />
    </div>
  );
}
