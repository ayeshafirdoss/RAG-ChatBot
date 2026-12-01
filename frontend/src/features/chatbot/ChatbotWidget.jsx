import { useCallback, useEffect, useRef, useState } from 'react';
import {
  ChatBubbleLeftEllipsisIcon,
  ChatBubbleLeftRightIcon,
  MicrophoneIcon,
  PaperAirplaneIcon,
  SpeakerWaveIcon,
  XMarkIcon,
} from '@heroicons/react/24/outline';
import toast from 'react-hot-toast';
import { closeChatbotSession, sendChatbotMessage, sendChatbotVoice, synthesizeChatbotSpeech } from './chatbotService';
import { useAutoVoiceRecorder } from './useAutoVoiceRecorder';

const formatAudioSrc = (base64, format) => {
  const mime = format === 'mp3' ? 'audio/mpeg' : 'audio/wav';
  return `data:${mime};base64,${base64}`;
};

const ChatMessage = ({ message, onPlayAudio }) => (
  <div className={`flex ${message.role === 'user' ? 'justify-end' : 'justify-start'}`}>
    <div
      className={`max-w-[85%] rounded-2xl px-3.5 py-2.5 text-sm leading-relaxed ${
        message.role === 'user'
          ? 'bg-blue-600 text-white rounded-br-sm'
          : 'bg-white text-slate-800 rounded-bl-sm border border-slate-200 shadow-sm'
      }`}
    >
      <p>{message.text}</p>
      {message.role === 'assistant' && message.audioBase64 && (
        <button
          type="button"
          onClick={() => onPlayAudio(message)}
          className="mt-2 inline-flex items-center gap-1 text-xs font-medium text-blue-600 hover:text-blue-700"
        >
          <SpeakerWaveIcon className="h-3.5 w-3.5" />
          Play voice
        </button>
      )}
    </div>
  </div>
);

const ModeSelection = ({ onSelectChat, onSelectTalk, disabled }) => (
  <div className="flex flex-col gap-3 px-4 py-8">
    <p className="text-center text-sm text-slate-600 mb-1">How would you like to interact?</p>
    <button
      type="button"
      onClick={onSelectChat}
      disabled={disabled}
      className="flex items-center gap-3 rounded-xl border border-slate-200 bg-white px-4 py-4 text-left shadow-sm transition-colors hover:border-blue-300 hover:bg-blue-50 disabled:opacity-40"
    >
      <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-blue-100 text-blue-600">
        <ChatBubbleLeftRightIcon className="h-6 w-6" />
      </span>
      <span>
        <span className="block text-sm font-semibold text-slate-900">Click to Chat</span>
        <span className="block text-xs text-slate-500">Type messages in a normal chat interface</span>
      </span>
    </button>
    <button
      type="button"
      onClick={onSelectTalk}
      disabled={disabled}
      className="flex items-center gap-3 rounded-xl border border-slate-200 bg-white px-4 py-4 text-left shadow-sm transition-colors hover:border-emerald-300 hover:bg-emerald-50 disabled:opacity-40"
    >
      <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-emerald-100 text-emerald-600">
        <MicrophoneIcon className="h-6 w-6" />
      </span>
      <span>
        <span className="block text-sm font-semibold text-slate-900">Click to Talk</span>
        <span className="block text-xs text-slate-500">Speak naturally — mic activates automatically</span>
      </span>
    </button>
  </div>
);

export default function ChatbotWidget({
  bots = [],
  defaultBotId = '',
  embedded = false,
  onClose,
}) {
  const [open, setOpen] = useState(embedded);
  const [interactionMode, setInteractionMode] = useState(null); // null | 'chat' | 'talk'
  const [botId, setBotId] = useState(defaultBotId || String(bots[0]?.bot_id || ''));
  const [sessionId, setSessionId] = useState(null);
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  const [playingAudio, setPlayingAudio] = useState(false);
  const [synthesizingAudio, setSynthesizingAudio] = useState(false);
  const [micStream, setMicStream] = useState(null);
  const bottomRef = useRef(null);
  const audioRef = useRef(null);
  const voiceCleanupRef = useRef(null);

  const finalizeSession = useCallback(
    async (modeOverride = interactionMode) => {
      if (!sessionId || !botId) return;
      try {
        await closeChatbotSession(botId, {
          sessionId,
          interactionMode: modeOverride,
        });
      } catch {
        // Best-effort persistence when widget closes.
      }
    },
    [sessionId, botId, interactionMode],
  );
  const selectedBot = bots.find((b) => String(b.bot_id) === String(botId));
  const isTalkMode = interactionMode === 'talk';
  const isChatMode = interactionMode === 'chat';

  useEffect(() => {
    if (defaultBotId) setBotId(String(defaultBotId));
  }, [defaultBotId]);

  useEffect(() => {
    if (bots.length === 0) return;
    const hasValidBot = bots.some((b) => String(b.bot_id) === String(botId));
    if (!hasValidBot) {
      setBotId(String(bots[0].bot_id));
    }
  }, [bots, botId]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, loading]);

  const playMessageAudio = useCallback((message) => {
    if (!message?.audioBase64) return;
    const src = formatAudioSrc(message.audioBase64, message.audioFormat || 'wav');
    if (audioRef.current) {
      setPlayingAudio(true);
      audioRef.current.pause();
      audioRef.current.src = src;
      audioRef.current.play().catch(() => {
        setPlayingAudio(false);
        toast.error('Could not play audio. Check browser sound permissions.');
      });
    }
  }, []);

  const appendBotReply = useCallback(
    (result, { autoPlay = false, deferAudio = false } = {}) => {
      if (result?.session_id) setSessionId(result.session_id);
      const replyId = `${Date.now()}-${Math.random().toString(36).slice(2)}`;
      const reply = {
        id: replyId,
        role: 'assistant',
        text: result?.response || 'No response.',
        audioBase64: result?.audio_base64,
        audioFormat: result?.audio_format,
      };
      setMessages((prev) => [...prev, reply]);

      if (autoPlay && reply.audioBase64) {
        playMessageAudio(reply);
        return;
      }

      const shouldSynthesize = (deferAudio || autoPlay) && !reply.audioBase64 && reply.text && botId;
      if (!shouldSynthesize) {
        if (autoPlay && !reply.audioBase64) {
          toast.error('Voice response unavailable. Check TTS settings for this agent.');
        }
        return;
      }

      setSynthesizingAudio(true);
      synthesizeChatbotSpeech(botId, reply.text)
        .then((audioResult) => {
          if (!audioResult?.audio_base64) {
            toast.error('Could not generate voice for this response.');
            return;
          }
          const audioMessage = {
            audioBase64: audioResult.audio_base64,
            audioFormat: audioResult.audio_format || 'wav',
          };
          setMessages((prev) =>
            prev.map((msg) =>
              msg.id === replyId
                ? { ...msg, ...audioMessage }
                : msg,
            ),
          );
          if (autoPlay) playMessageAudio(audioMessage);
        })
        .catch((err) => {
          toast.error(err?.message || 'Voice synthesis failed. Check TTS provider credentials.');
        })
        .finally(() => setSynthesizingAudio(false));
    },
    [botId, playMessageAudio],
  );

  const processVoiceBlob = useCallback(
    async (blob) => {
      if (!botId || loading) return;

      setMessages((prev) => [...prev, { role: 'user', text: '🎤 Listening…' }]);
      setLoading(true);
      try {
        const result = await sendChatbotVoice(botId, blob, {
          sessionId,
          includeAudio: true,
          interactionMode: 'talk',
        });
        setMessages((prev) => {
          const updated = [...prev];
          const lastUser = updated.findIndex((m) => m.text === '🎤 Listening…');
          if (lastUser >= 0) {
            updated[lastUser] = { role: 'user', text: result?.user_message || 'Voice message' };
          }
          return updated;
        });
        appendBotReply(result, { autoPlay: true, deferAudio: true });
      } catch (err) {
        setMessages((prev) => prev.filter((m) => m.text !== '🎤 Listening…'));
        toast.error(err?.message || 'Voice message failed');
      } finally {
        setLoading(false);
      }
    },
    [botId, loading, sessionId, appendBotReply],
  );

  const { status: voiceStatus, cleanup: cleanupVoice } = useAutoVoiceRecorder({
    enabled: isTalkMode && !!botId && bots.length > 0,
    paused: loading || playingAudio || synthesizingAudio,
    onAudioReady: processVoiceBlob,
    preGrantedStream: micStream,
  });

  useEffect(() => {
    voiceCleanupRef.current = cleanupVoice;
  }, [cleanupVoice]);

  const sendText = async () => {
    const text = input.trim();
    if (!text || !botId || loading) return;

    setMessages((prev) => [...prev, { role: 'user', text }]);
    setInput('');
    setLoading(true);
    try {
      const result = await sendChatbotMessage(botId, {
        message: text,
        session_id: sessionId,
        include_audio: true,
        interaction_mode: 'chat',
      });
      appendBotReply(result, { autoPlay: false, deferAudio: false });
    } catch (err) {
      toast.error(err?.message || 'Failed to send message');
      setMessages((prev) => [
        ...prev,
        { role: 'assistant', text: 'Sorry, I could not process your message. Please try again.' },
      ]);
    } finally {
      setLoading(false);
    }
  };

  const handleBotChange = async (nextBotId) => {
    await finalizeSession();
    setBotId(nextBotId);
    setSessionId(null);
    setMessages([]);
  };

  const handleClose = async () => {
    await finalizeSession();
    voiceCleanupRef.current?.();
    micStream?.getTracks().forEach((track) => track.stop());
    setMicStream(null);
    setOpen(false);
    setInteractionMode(null);
    setMessages([]);
    setSessionId(null);
    onClose?.();
  };

  const handleBackToModeSelection = async () => {
    await finalizeSession();
    voiceCleanupRef.current?.();
    micStream?.getTracks().forEach((track) => track.stop());
    setMicStream(null);
    setInteractionMode(null);
    setMessages([]);
    setSessionId(null);
  };

  const handleSelectTalk = async () => {
    if (!botId) {
      toast.error('Select an agent first');
      return;
    }
    if (!navigator.mediaDevices?.getUserMedia) {
      toast.error('Microphone is not available in this browser');
      return;
    }
    if (!window.isSecureContext) {
      toast.error('Microphone requires a secure connection (HTTPS). Your browser shows "Not secure".');
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      setMicStream(stream);
      setInteractionMode('talk');
    } catch {
      toast.error('Microphone permission denied. Click the lock icon in the address bar and allow mic access.');
    }
  };

  const panelClass = embedded
    ? 'w-full max-w-3xl mx-auto rounded-2xl border border-slate-200 bg-slate-50 shadow-sm'
    : 'fixed bottom-24 right-6 z-50 w-[min(100vw-2rem,380px)] rounded-2xl border border-slate-200 bg-slate-50 shadow-2xl';

  if (!embedded && !open) {
    return (
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="fixed bottom-6 right-6 z-50 flex h-14 w-14 items-center justify-center rounded-full bg-blue-600 text-white shadow-lg hover:bg-blue-700 transition-colors"
        aria-label="Open knowledge chatbot"
      >
        <ChatBubbleLeftEllipsisIcon className="h-7 w-7" />
      </button>
    );
  }

  const emptyStateText = isTalkMode
    ? 'Start speaking — your microphone will activate automatically when you talk.'
    : 'Ask anything from the knowledge base.';

  const voiceStatusLabel = (() => {
    if (voiceStatus === 'error') return 'Microphone unavailable';
    if (loading) return 'Processing your message…';
    if (synthesizingAudio) return 'Preparing voice response…';
    if (playingAudio) return 'Playing response…';
    if (voiceStatus === 'recording') return 'Listening to you…';
    return 'Ready — speak anytime';
  })();

  return (
    <>
      <audio
        ref={audioRef}
        className="hidden"
        onEnded={() => setPlayingAudio(false)}
        onPause={() => setPlayingAudio(false)}
      />
      <div className={panelClass}>
        <div className="flex items-center justify-between gap-2 border-b border-slate-200 bg-white px-4 py-3 rounded-t-2xl">
          <div className="min-w-0 flex-1">
            <p className="text-sm font-semibold text-slate-900">Knowledge Chatbot</p>
            <p className="text-xs text-slate-500 truncate">
              {interactionMode
                ? `${selectedBot?.bot_name || 'Select an agent'} · ${isTalkMode ? 'Voice' : 'Chat'}`
                : selectedBot?.bot_name || 'Select an agent'}
            </p>
          </div>
          {interactionMode && (
            <button
              type="button"
              onClick={handleBackToModeSelection}
              className="rounded-lg px-2 py-1 text-xs font-medium text-slate-500 hover:bg-slate-100 hover:text-slate-700"
            >
              Back
            </button>
          )}
          {!embedded && (
            <button
              type="button"
              onClick={handleClose}
              className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
              aria-label="Close chatbot"
            >
              <XMarkIcon className="h-5 w-5" />
            </button>
          )}
        </div>

        {bots.length > 0 && (
          <div className="px-4 py-2 bg-white border-b border-slate-100">
            <label className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
              Agent
            </label>
            <select
              value={botId}
              onChange={(e) => handleBotChange(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800 focus:border-blue-500 focus:outline-none"
            >
              {bots.map((bot) => (
                <option key={bot.bot_id} value={bot.bot_id}>
                  {bot.bot_name || `Bot ${bot.bot_id}`}
                </option>
              ))}
            </select>
          </div>
        )}

        {!interactionMode ? (
          <ModeSelection
            onSelectChat={() => setInteractionMode('chat')}
            onSelectTalk={handleSelectTalk}
            disabled={bots.length === 0}
          />
        ) : (
          <>
            <div className="h-72 overflow-y-auto px-4 py-3 space-y-3" style={{ scrollbarWidth: 'thin' }}>
              {bots.length === 0 && (
                <div className="text-center py-8 text-sm text-amber-700">
                  No active agents found. Create and activate an agent in Bot Management first.
                </div>
              )}
              {bots.length > 0 && messages.length === 0 && (
                <div className="text-center py-8 text-sm text-slate-500">{emptyStateText}</div>
              )}
          {messages.map((msg, i) => (
            <ChatMessage key={msg.id || i} message={msg} onPlayAudio={playMessageAudio} />
          ))}
              {loading && (
                <div className="flex justify-start">
                  <div className="rounded-2xl rounded-bl-sm border border-slate-200 bg-white px-4 py-3 flex gap-1.5">
                    {[0, 0.15, 0.3].map((d, i) => (
                      <span
                        key={i}
                        className="h-1.5 w-1.5 rounded-full bg-blue-500 animate-bounce"
                        style={{ animationDelay: `${d}s` }}
                      />
                    ))}
                  </div>
                </div>
              )}
              <div ref={bottomRef} />
            </div>

            {isChatMode && (
              <div className="border-t border-slate-200 bg-white px-3 py-3 rounded-b-2xl">
                <div className="flex items-center gap-2">
                  <input
                    value={input}
                    onChange={(e) => setInput(e.target.value)}
                    onKeyDown={(e) => e.key === 'Enter' && sendText()}
                    placeholder="Type your message…"
                    disabled={loading || !botId}
                    className="flex-1 rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-900 placeholder-slate-400 focus:border-blue-500 focus:outline-none disabled:opacity-50"
                  />
                  <button
                    type="button"
                    onClick={sendText}
                    disabled={loading || !input.trim() || !botId}
                    className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-blue-600 text-white hover:bg-blue-700 disabled:opacity-40"
                    aria-label="Send message"
                  >
                    <PaperAirplaneIcon className="h-5 w-5" />
                  </button>
                </div>
              </div>
            )}

            {isTalkMode && (
              <div className="border-t border-slate-200 bg-white px-4 py-4 rounded-b-2xl">
                <div
                  className={`flex items-center justify-center gap-3 rounded-xl px-4 py-3 ${
                    voiceStatus === 'recording'
                      ? 'bg-emerald-50 border border-emerald-200'
                      : voiceStatus === 'error'
                        ? 'bg-red-50 border border-red-200'
                        : 'bg-slate-50 border border-slate-200'
                  }`}
                >
                  <span
                    className={`flex h-10 w-10 items-center justify-center rounded-full ${
                      voiceStatus === 'recording'
                        ? 'bg-emerald-500 text-white animate-pulse'
                        : voiceStatus === 'error'
                          ? 'bg-red-100 text-red-600'
                          : 'bg-emerald-100 text-emerald-600'
                    }`}
                  >
                    <MicrophoneIcon className="h-5 w-5" />
                  </span>
                  <div className="min-w-0">
                    <p className="text-sm font-medium text-slate-800">{voiceStatusLabel}</p>
                    <p className="text-xs text-slate-500">
                      {voiceStatus === 'error'
                        ? 'Allow microphone in browser settings, or use HTTPS with a valid certificate'
                        : 'No button needed — just speak naturally'}
                    </p>
                  </div>
                </div>
              </div>
            )}
          </>
        )}
      </div>
    </>
  );
}
