// import { useState, useEffect, useRef } from "react";
// import toast from "react-hot-toast";
// import { Room, createLocalAudioTrack, RoomEvent } from "livekit-client";
// import { createBot, createVoiceTestSession, deleteBot, getBotUsage, getBots, updateBot, uploadDocuments, removeDocuments } from "../services/botService";
// import { getAllCampaigns } from "../services/campaignService";

// const LLM_PROVIDERS = {
//   Groq: ["llama3-70b", "llama3-8b", "mixtral-8x7b", "gemma-7b"],
//   OpenAI: ["gpt-4o", "gpt-4-turbo", "gpt-3.5-turbo"],
//   Anthropic: ["claude-opus-4", "claude-sonnet-4", "claude-haiku-4"],
//   Azure: ["gpt-4o-azure", "gpt-4-azure", "gpt-35-turbo"],
// };

// const STT_PROVIDERS = {
//   Azure: ["whisper", "azure-speech-v3", "azure-speech-v2"],
//   Deepgram: ["nova-2", "nova", "enhanced", "base"],
//   "Groq Whisper": ["whisper-large-v3", "whisper-large-v3-turbo"],
//   AssemblyAI: ["best", "nano", "slam-1"],
// };

// const TTS_PROVIDERS = {
//   "Azure TTS": ["en-US-JennyNeural", "en-US-GuyNeural", "en-US-AriaNeural", "en-GB-SoniaNeural"],
//   ElevenLabs: ["Rachel", "Drew", "Clyde", "Paul", "Domi", "Dave"],
//   PlayHT: ["en-US-ryan", "en-US-linda", "en-US-olivia"],
//   Google: ["en-US-Wavenet-A", "en-US-Wavenet-B", "en-US-Neural2-A"],
// };

// const MOCK_TRANSCRIPT = [];

// const LANGUAGES = ["en", "en-US", "en-GB", "es", "fr", "de", "hi", "ar", "zh", "ja"];

// const DEFAULT_BOT_CONFIG = {
//   bot_name: "",
//   campaign_id: "",
//   language: "en",
//   call_type: "inbound",
//   status: "active",
//   llm: { provider: "Groq", model: "llama3-70b", temperature: 0.7, max_tokens: 500 },
//   stt: { provider: "Azure", model: "whisper", language: "en-US" },
//   tts: { provider: "Azure TTS", voice: "en-US-JennyNeural", speed: 1.0, pitch: 0 },
//   prompt: { system_prompt: "You are a helpful customer support assistant. Always greet the caller politely and keep answers short.", max_response_length: 30, memory_size: 10 },
//   voice_settings: { greeting: "Hello! How can I help you today?", silence_timeout: 2, interrupt_sensitivity: "medium", response_delay: 0.3 },
//   rag: { documents: [] },
//   credits: {
//     monthly_limit: 100,
//     warning_threshold: 80,
//     stop_on_exhausted: true,
//     llm_credit_limit: 500000,
//     llm_credit_used: 0,
//     stt_credit_limit: 100,
//     stt_credit_used: 0,
//     tts_credit_limit: 100,
//     tts_credit_used: 0,
//   },
// };

// const toUiProvider = (value, fallback) => {
//   const raw = String(value || "").trim().toLowerCase();
//   if (!raw) return fallback;
//   const map = {
//     groq: "Groq",
//     openai: "OpenAI",
//     anthropic: "Anthropic",
//     azure: "Azure",
//     deepgram: "Deepgram",
//     "groq whisper": "Groq Whisper",
//     assemblyai: "AssemblyAI",
//     "azure tts": "Azure TTS",
//     elevenlabs: "ElevenLabs",
//     playht: "PlayHT",
//     google: "Google",
//   };
//   return map[raw] || fallback;
// };

// const toStoredProvider = (uiValue) => {
//   const raw = String(uiValue || "").trim().toLowerCase();
//   const map = {
//     "groq whisper": "groq",
//     "azure tts": "azure",
//     elevenlabs: "elevenlabs",
//   };
//   return map[raw] || raw;
// };

// const mapRagDocuments = (documents = []) =>
//   (documents || []).map((doc) => {
//     if (typeof doc === "string") {
//       return {
//         id: `doc_${doc}`,
//         name: doc,
//         stored: doc,
//         size: 0,
//         type: doc.split(".").pop()?.toUpperCase() || "DOC",
//         status: "indexed",
//         uploadedAt: "",
//       };
//     }
//     const displayName = doc?.original || doc?.name || doc?.stored || "document";
//     return {
//       id: doc?.id || `doc_${displayName}`,
//       name: displayName,
//       stored: doc?.stored || doc?.name || displayName,
//       size: doc?.size ?? 0,
//       type: doc?.type || displayName.split(".").pop()?.toUpperCase() || "DOC",
//       status: doc?.status || "indexed",
//       uploadedAt: doc?.uploadedAt || "",
//     };
//   });

// const mapBotToConfig = (bot) => ({
//   ...DEFAULT_BOT_CONFIG,
//   bot_name: bot?.bot_name || "",
//   campaign_id: bot?.campaign_id || "",
//   status: bot?.status || "active",
//   llm: {
//     ...DEFAULT_BOT_CONFIG.llm,
//     provider: toUiProvider(bot?.provider, DEFAULT_BOT_CONFIG.llm.provider),
//     model: bot?.models?.llm || DEFAULT_BOT_CONFIG.llm.model,
//     temperature: Number(bot?.temperature ?? DEFAULT_BOT_CONFIG.llm.temperature),
//     max_tokens: Number(bot?.max_tokens ?? DEFAULT_BOT_CONFIG.llm.max_tokens),
//   },
//   stt: {
//     ...DEFAULT_BOT_CONFIG.stt,
//     provider: toUiProvider(bot?.models?.stt_provider, DEFAULT_BOT_CONFIG.stt.provider),
//     model: bot?.models?.stt || DEFAULT_BOT_CONFIG.stt.model,
//     language: bot?.models?.language || DEFAULT_BOT_CONFIG.stt.language,
//   },
//   tts: {
//     ...DEFAULT_BOT_CONFIG.tts,
//     provider: toUiProvider(bot?.models?.tts_provider, DEFAULT_BOT_CONFIG.tts.provider),
//     voice: bot?.models?.voice || DEFAULT_BOT_CONFIG.tts.voice,
//   },
//   prompt: {
//     ...DEFAULT_BOT_CONFIG.prompt,
//     system_prompt: bot?.system_prompt || DEFAULT_BOT_CONFIG.prompt.system_prompt,
//   },
//   voice_settings: {
//     ...DEFAULT_BOT_CONFIG.voice_settings,
//     greeting:
//       bot?.voice_settings?.greeting_message
//         ?? bot?.voice_settings?.greetingMessage
//         ?? DEFAULT_BOT_CONFIG.voice_settings.greeting,
//     interrupt_sensitivity:
//       bot?.voice_settings?.interrupt_sensitivity
//         ?? bot?.voice_settings?.interruptSensitivity
//         ?? DEFAULT_BOT_CONFIG.voice_settings.interrupt_sensitivity,
//     silence_timeout: Number(
//       bot?.voice_settings?.silence_timeout_seconds
//         ?? bot?.voice_settings?.silenceTimeoutSeconds
//         ?? DEFAULT_BOT_CONFIG.voice_settings.silence_timeout
//     ),
//     response_delay: Number(
//       bot?.voice_settings?.response_delay_seconds
//         ?? bot?.voice_settings?.responseDelaySeconds
//         ?? DEFAULT_BOT_CONFIG.voice_settings.response_delay
//     ),
//   },
//   credits: {
//     ...DEFAULT_BOT_CONFIG.credits,
//     ...(bot?.credits || {}),
//   },
//   rag: {
//     documents: mapRagDocuments(bot?.rag_documents || []),
//   },
// });

// // ─── Icons ────────────────────────────────────────────────────────────────────
// const Icon = ({ name, size = 16, className = "" }) => {
//   const icons = {
//     bot: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className={className}><rect x="3" y="11" width="18" height="10" rx="2"/><circle cx="12" cy="5" r="2"/><path d="M12 7v4"/><line x1="8" y1="16" x2="8" y2="16"/><line x1="16" y1="16" x2="16" y2="16"/></svg>,
//     plus: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" className={className}><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>,
//     search: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={className}><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>,
//     edit: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={className}><path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"/><path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"/></svg>,
//     copy: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={className}><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>,
//     trash: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={className}><polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6"/><path d="M14 11v6"/><path d="M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"/></svg>,
//     back: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={className}><line x1="19" y1="12" x2="5" y2="12"/><polyline points="12 19 5 12 12 5"/></svg>,
//     save: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={className}><path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2z"/><polyline points="17 21 17 13 7 13 7 21"/><polyline points="7 3 7 8 15 8"/></svg>,
//     upload: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={className}><polyline points="16 16 12 12 8 16"/><line x1="12" y1="12" x2="12" y2="21"/><path d="M20.39 18.39A5 5 0 0 0 18 9h-1.26A8 8 0 1 0 3 16.3"/></svg>,
//     file: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={className}><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg>,
//     send: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={className}><line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/></svg>,
//     play: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className={className}><polygon points="8 5 19 12 8 19 8 5" /></svg>,
//     zap: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={className}><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>,
//     mic: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={className}><path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/><line x1="12" y1="19" x2="12" y2="23"/><line x1="8" y1="23" x2="16" y2="23"/></svg>,
//     volume: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={className}><polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><path d="M19.07 4.93a10 10 0 0 1 0 14.14"/><path d="M15.54 8.46a5 5 0 0 1 0 7.07"/></svg>,
//     cpu: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={className}><rect x="4" y="4" width="16" height="16" rx="2"/><rect x="9" y="9" width="6" height="6"/><line x1="9" y1="1" x2="9" y2="4"/><line x1="15" y1="1" x2="15" y2="4"/><line x1="9" y1="20" x2="9" y2="23"/><line x1="15" y1="20" x2="15" y2="23"/><line x1="20" y1="9" x2="23" y2="9"/><line x1="20" y1="14" x2="23" y2="14"/><line x1="1" y1="9" x2="4" y2="9"/><line x1="1" y1="14" x2="4" y2="14"/></svg>,
//     credit: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={className}><rect x="1" y="4" width="22" height="16" rx="2"/><line x1="1" y1="10" x2="23" y2="10"/></svg>,
//     check: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" className={className}><polyline points="20 6 9 17 4 12"/></svg>,
//     x: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" className={className}><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>,
//     filter: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={className}><polygon points="22 3 2 3 10 12.46 10 19 14 21 14 12.46 22 3"/></svg>,
//     loader: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={`animate-spin ${className}`}><path d="M21 12a9 9 0 1 1-6.219-8.56"/></svg>,
//     book: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={className}><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"/></svg>,
//     settings: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={className}><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.68 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.68a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.4 9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>,
//   };
//   return icons[name] || null;
// };

// // ─── Shared UI Primitives ─────────────────────────────────────────────────────
// const Badge = ({ status }) => {
//   const safeStatus = status || "indexed";
//   const styles = {
//     active: "bg-blue-50 text-blue-600 border border-blue-200",
//     disabled: "bg-red-50 text-red-600 border border-red-200",
//     indexing: "bg-blue-50 text-blue-600 border border-blue-200",
//     indexed: "bg-blue-50 text-blue-600 border border-blue-200",
//   };
//   return (
//     <span className={`inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-xs font-medium ${styles[safeStatus] || styles.disabled}`}>
//       <span
//         className={`w-1.5 h-1.5 rounded-full ${
//           safeStatus === "active"
//             ? "bg-blue-500"
//             : safeStatus === "disabled"
//               ? "bg-red-500"
//               : safeStatus === "indexing"
//                 ? "bg-blue-500 animate-pulse"
//                 : "bg-blue-500"
//         }`}
//       />
//       {safeStatus.charAt(0).toUpperCase() + safeStatus.slice(1)}
//     </span>
//   );
// };

// const Label = ({ children, required }) => (
//   <label className="block text-xs font-semibold text-slate-600 uppercase tracking-wider mb-1.5">
//     {children}{required && <span className="text-blue-600 ml-1">*</span>}
//   </label>
// );

// const Input = ({ label, required, className = "", ...props }) => (
//   <div>
//     {label && <Label required={required}>{label}</Label>}
//     <input
//       className={`w-full bg-white border border-slate-300 rounded-lg px-3.5 py-2.5 text-sm text-slate-900 placeholder-slate-400 focus:outline-none focus:border-blue-500 focus:ring-1 focus:ring-blue-100 transition-all ${className}`}
//       {...props}
//     />
//   </div>
// );

// const Select = ({ label, required, options = [], className = "", ...props }) => (
//   <div>
//     {label && <Label required={required}>{label}</Label>}
//     <select
//       className={`w-full bg-white border border-slate-300 rounded-lg px-3.5 py-2.5 text-sm text-slate-900 focus:outline-none focus:border-blue-500 focus:ring-1 focus:ring-blue-100 transition-all appearance-none cursor-pointer ${className}`}
//       {...props}
//     >
//       {options.map(opt => (
//         <option key={opt.value ?? opt} value={opt.value ?? opt} className="bg-white">{opt.label ?? opt}</option>
//       ))}
//     </select>
//   </div>
// );

// const Textarea = ({ label, required, rows = 4, className = "", ...props }) => (
//   <div>
//     {label && <Label required={required}>{label}</Label>}
//     <textarea
//       rows={rows}
//       className={`w-full bg-white border border-slate-300 rounded-lg px-3.5 py-2.5 text-sm text-slate-900 placeholder-slate-400 focus:outline-none focus:border-blue-500 focus:ring-1 focus:ring-blue-100 transition-all resize-none font-mono ${className}`}
//       {...props}
//     />
//   </div>
// );

// const Toggle = ({ checked, onChange, label }) => (
//   <label className="flex items-center gap-3 cursor-pointer select-none">
//     <button
//       type="button"
//       aria-pressed={checked}
//       onClick={() => onChange(!checked)}
//       className={`relative h-6 w-11 rounded-full transition-colors duration-200 ${
//         checked ? "bg-blue-600" : "bg-slate-300"
//       }`}
//     >
//       <span
//         className={`absolute left-0.5 top-0.5 h-5 w-5 rounded-full bg-white shadow-sm transition-transform duration-200 ${
//           checked ? "translate-x-5" : "translate-x-0"
//         }`}
//       />
//     </button>
//     {label && <span className="text-sm text-slate-700">{label}</span>}
//   </label>
// );

// const RangeInput = ({ label, min, max, step = 0.1, value, onChange, suffix = "" }) => (
//   <div>
//     {label && <Label>{label}</Label>}
//     <div className="flex items-center gap-3">
//       <input
//         type="range" min={min} max={max} step={step} value={value}
//         onChange={e => onChange(parseFloat(e.target.value))}
//         className="flex-1 h-1.5 bg-slate-300 rounded-full appearance-none cursor-pointer accent-blue-600"
//       />
//       <span className="text-sm text-slate-700 w-14 text-right font-mono bg-slate-100 px-2 py-1 rounded">{value}{suffix}</span>
//     </div>
//   </div>
// );

// const Card = ({ children, className = "" }) => (
//   <div className={`bg-white border border-slate-200 rounded-xl p-5 ${className}`}>{children}</div>
// );

// const SectionTitle = ({ icon, children }) => (
//   <div className="flex items-center gap-2 mb-4">
//     <span className="text-blue-600">{icon}</span>
//     <h3 className="text-sm font-bold text-slate-800 uppercase tracking-wider">{children}</h3>
//   </div>
// );

// // ─── ModelSelector ────────────────────────────────────────────────────────────
// const ModelSelector = ({ config, onChange }) => {
//   const update = (section, key, value) => onChange({ ...config, [section]: { ...config[section], [key]: value } });

//   return (
//     <div className="space-y-6">
//       {/* LLM */}
//       <Card>
//         <SectionTitle icon={<Icon name="cpu" size={15} />}>Large Language Model</SectionTitle>
//         <div className="grid grid-cols-2 gap-4">
//           <Select label="Provider" value={config.llm.provider}
//             onChange={e => update("llm", "provider", e.target.value)}
//             options={Object.keys(LLM_PROVIDERS)} />
//           <Select label="Model" value={config.llm.model}
//             onChange={e => update("llm", "model", e.target.value)}
//             options={LLM_PROVIDERS[config.llm.provider] || []} />
//           <div>
//             <RangeInput label="Temperature" min={0} max={2} step={0.1} value={config.llm.temperature}
//               onChange={v => update("llm", "temperature", v)} />
//           </div>
//           <Input label="Max Tokens" type="number" value={config.llm.max_tokens}
//             onChange={e => update("llm", "max_tokens", parseInt(e.target.value))} />
//         </div>
//       </Card>

//       {/* STT */}
//       <Card>
//         <SectionTitle icon={<Icon name="mic" size={15} />}>Speech-to-Text</SectionTitle>
//         <div className="grid grid-cols-3 gap-4">
//           <Select label="Provider" value={config.stt.provider}
//             onChange={e => update("stt", "provider", e.target.value)}
//             options={Object.keys(STT_PROVIDERS)} />
//           <Select label="Model" value={config.stt.model}
//             onChange={e => update("stt", "model", e.target.value)}
//             options={STT_PROVIDERS[config.stt.provider] || []} />
//           <Select label="Language" value={config.stt.language}
//             onChange={e => update("stt", "language", e.target.value)}
//             options={["en-US", "en-GB", "es-ES", "fr-FR", "de-DE", "hi-IN"]} />
//         </div>
//       </Card>

//       {/* TTS */}
//       <Card>
//         <SectionTitle icon={<Icon name="volume" size={15} />}>Text-to-Speech</SectionTitle>
//         <div className="grid grid-cols-2 gap-4">
//           <Select label="Provider" value={config.tts.provider}
//             onChange={e => update("tts", "provider", e.target.value)}
//             options={Object.keys(TTS_PROVIDERS)} />
//           <Select label="Voice" value={config.tts.voice}
//             onChange={e => update("tts", "voice", e.target.value)}
//             options={TTS_PROVIDERS[config.tts.provider] || []} />
//           <RangeInput label="Speed" min={0.5} max={2} step={0.1} value={config.tts.speed}
//             onChange={v => update("tts", "speed", v)} suffix="x" />
//           <RangeInput label="Pitch" min={-10} max={10} step={1} value={config.tts.pitch}
//             onChange={v => update("tts", "pitch", v)} />
//         </div>
//       </Card>
//     </div>
//   );
// };

// // ─── PromptEditor ─────────────────────────────────────────────────────────────
// const PromptEditor = ({ prompt, onChange }) => {
//   const update = (key, value) => onChange({ ...prompt, [key]: value });
//   const charCount = (prompt.system_prompt || "").length;

//   return (
//     <div className="space-y-5">
//       <Card>
//         <SectionTitle icon={<Icon name="book" size={15} />}>System Prompt</SectionTitle>
//         <div className="relative">
//           <Textarea rows={12} value={prompt.system_prompt} placeholder="Enter system prompt..."
//             onChange={e => update("system_prompt", e.target.value)} />
//           <span className="absolute bottom-3 right-3 text-xs text-slate-400">{charCount} chars</span>
//         </div>
//       </Card>
//       <div className="grid grid-cols-2 gap-4">
//         <Card>
//           <Label>Max Response Length (words)</Label>
//           <input type="number" value={prompt.max_response_length}
//             onChange={e => update("max_response_length", parseInt(e.target.value))}
//             className="w-full bg-white border border-slate-300 rounded-lg px-3.5 py-2.5 text-sm text-slate-900 focus:outline-none focus:border-blue-500 transition-all" />
//         </Card>
//         <Card>
//           <Label>Conversation Memory Size (turns)</Label>
//           <input type="number" value={prompt.memory_size}
//             onChange={e => update("memory_size", parseInt(e.target.value))}
//             className="w-full bg-white border border-slate-300 rounded-lg px-3.5 py-2.5 text-sm text-slate-900 focus:outline-none focus:border-blue-500 transition-all" />
//         </Card>
//       </div>
//     </div>
//   );
// };

// // ─── RAGUploader ──────────────────────────────────────────────────────────────
// const RAGUploader = ({ rag, onChange, onUploadDocuments, onDeleteDocument }) => {
//   const [dragging, setDragging] = useState(false);
//   const [uploading, setUploading] = useState(false);
//   const fileRef = useRef();

//   const addDocs = async (files) => {
//     const list = Array.from(files || []);
//     if (!list.length) return;

//     if (!onUploadDocuments) {
//       const newDocs = list.map((f) => ({
//         id: `doc_${Date.now()}_${Math.random().toString(36).slice(2)}`,
//         name: f.name,
//         size: f.size,
//         type: f.name.split(".").pop().toUpperCase(),
//         status: "indexing",
//         uploadedAt: new Date().toISOString().split("T")[0],
//       }));
//       const updated = { ...rag, documents: [...rag.documents, ...newDocs] };
//       onChange(updated);
//       // Simulate indexing after 2s
//       setTimeout(() => {
//         onChange({
//           ...updated,
//           documents: updated.documents.map((d) =>
//             newDocs.find((n) => n.id === d.id) ? { ...d, status: "indexed" } : d
//           ),
//         });
//       }, 2000);
//       return;
//     }

//     setUploading(true);
//     try {
//       const updated = await onUploadDocuments(list);
//       if (updated?.rag_documents) {
//         onChange({ ...rag, documents: mapRagDocuments(updated.rag_documents) });
//       }
//     } finally {
//       setUploading(false);
//     }
//   };

//   const deleteDoc = async (doc) => {
//     if (!onDeleteDocument) {
//       onChange({ ...rag, documents: rag.documents.filter(d => d.id !== doc.id) });
//       return;
//     }
//     await onDeleteDocument(doc);
//   };

//   return (
//     <div className="space-y-5">
//       <div
//         onDragOver={e => { e.preventDefault(); setDragging(true); }}
//         onDragLeave={() => setDragging(false)}
//         onDrop={e => { e.preventDefault(); setDragging(false); addDocs(e.dataTransfer.files); }}
//         onClick={() => !uploading && fileRef.current?.click()}
//         className={`border-2 border-dashed rounded-xl p-10 text-center cursor-pointer transition-all ${dragging ? "border-blue-500 bg-blue-50" : "border-slate-300 hover:border-slate-300 hover:bg-slate-100"}`}
//       >
//         <input ref={fileRef} type="file" multiple accept=".pdf,.docx,.txt" className="hidden"
//           onChange={e => { addDocs(e.target.files); e.target.value = ""; }} disabled={uploading} />
//         <Icon name="upload" size={32} className="mx-auto mb-3 text-slate-500" />
//         <p className="text-sm text-slate-600 font-medium">{uploading ? "Uploading documents..." : "Drop files here or click to upload"}</p>
//         <p className="text-xs text-slate-400 mt-1">Supported formats: PDF, DOCX, and TXT. Images are not supported.</p>
//       </div>

//       {rag.documents.length > 0 && (
//         <Card>
//           <SectionTitle icon={<Icon name="file" size={15} />}>Uploaded Documents ({rag.documents.length})</SectionTitle>
//           <div className="space-y-2">
//             {rag.documents.map(doc => (
//               <div key={doc.id} className="flex items-center gap-3 bg-slate-100 rounded-lg px-4 py-3 group">
//                 <div className="w-8 h-8 bg-slate-300 rounded-lg flex items-center justify-center text-xs font-bold text-slate-700">{doc.type}</div>
//                 <div className="flex-1 min-w-0">
//                   <p className="text-sm text-slate-800 truncate font-medium">{doc.name}</p>
//                   <p className="text-xs text-slate-500">{(doc.size / 1024).toFixed(1)} KB · {doc.uploadedAt}</p>
//                 </div>
//                 <Badge status={doc.status} />
//                 <button onClick={() => deleteDoc(doc)} className="p-1.5 text-slate-500 hover:text-blue-600 transition-all">
//                   <Icon name="trash" size={14} />
//                 </button>
//               </div>
//             ))}
//           </div>
//         </Card>
//       )}
//     </div>
//   );
// };

// // ─── VoiceSettings ────────────────────────────────────────────────────────────
// const VoiceSettingsPanel = ({ settings, onChange }) => {
//   const update = (key, value) => onChange({ ...settings, [key]: value });
//   return (
//     <div className="space-y-5">
//       <Card>
//         <SectionTitle icon={<Icon name="volume" size={15} />}>Greeting & Behavior</SectionTitle>
//         <div className="space-y-4">
//           <Input label="Greeting Message" value={settings.greeting} onChange={e => update("greeting", e.target.value)}
//             placeholder="Hello! How can I help you today?" />
//           <Select label="Interrupt Sensitivity" value={settings.interrupt_sensitivity}
//             onChange={e => update("interrupt_sensitivity", e.target.value)}
//             options={["low", "medium", "high"]} />
//         </div>
//       </Card>
//       <div className="grid grid-cols-2 gap-4">
//         <Card>
//           <RangeInput label="Silence Timeout (seconds)" min={0.5} max={10} step={0.5} value={settings.silence_timeout}
//             onChange={v => update("silence_timeout", v)} suffix="s" />
//         </Card>
//         <Card>
//           <RangeInput label="Response Delay (seconds)" min={0} max={3} step={0.1} value={settings.response_delay}
//             onChange={v => update("response_delay", v)} suffix="s" />
//         </Card>
//       </div>
//     </div>
//   );
// };

// // ─── CreditsPanel ─────────────────────────────────────────────────────────────
// const CreditsPanel = ({ credits, onChange }) => {
//   const update = (key, value) => onChange({ ...credits, [key]: value });
//   const getUsageColor = (percent) => {
//     if (percent >= 80) return "bg-red-500";
//     if (percent > 60) return "bg-yellow-500";
//     return "bg-blue-600";
//   };

//   const usageData = [
//     { label: "LLM Tokens Used", value: Number(credits.llm_credit_used || 0), max: Number(credits.llm_credit_limit || 0), unit: "tokens" },
//     { label: "STT Minutes", value: Number(credits.stt_credit_used || 0), max: Number(credits.stt_credit_limit || 0), unit: "min" },
//     { label: "TTS Minutes", value: Number(credits.tts_credit_used || 0), max: Number(credits.tts_credit_limit || 0), unit: "min" },
//   ];

//   return (
//     <div className="space-y-5">
//       <div className="grid grid-cols-2 gap-4">
//         <Card>
//           <Label>Monthly Credit Limit (USD)</Label>
//           <input type="number" value={credits.monthly_limit}
//             onChange={e => update("monthly_limit", parseInt(e.target.value))}
//             className="w-full bg-white border border-slate-300 rounded-lg px-3.5 py-2.5 text-sm text-slate-900 focus:outline-none focus:border-blue-500 transition-all" />
//         </Card>
//         <Card>
//           <Label>Warning Threshold (%)</Label>
//           <RangeInput min={10} max={95} step={5} value={credits.warning_threshold}
//             onChange={v => update("warning_threshold", v)} suffix="%" />
//         </Card>
//       </div>
//       <Card>
//         <Toggle checked={credits.stop_on_exhausted} onChange={v => update("stop_on_exhausted", v)}
//           label="Stop bot when credits are exhausted" />
//       </Card>
//       <Card>
//         <SectionTitle icon={<Icon name="zap" size={15} />}>Current Usage</SectionTitle>
//         <div className="space-y-4">
//           {usageData.map(item => {
//             const percent = item.max > 0 ? Math.min((item.value / item.max) * 100, 100) : 0;
//             return (
//               <div key={item.label}>
//                 <div className="flex justify-between items-center mb-1.5">
//                   <span className="text-sm text-slate-600">{item.label}</span>
//                   <span className="text-xs text-slate-600 font-mono">{item.value.toLocaleString()} / {item.max.toLocaleString()} {item.unit}</span>
//                 </div>
//                 <div className="h-2 bg-slate-100 rounded-full overflow-hidden">
//                   <div className={`h-full ${getUsageColor(percent)} rounded-full transition-all`} style={{ width: `${percent}%` }} />
//                 </div>
//               </div>
//             );
//           })}
//         </div>
//       </Card>
//     </div>
//   );
// };

// // ─── BotTester ────────────────────────────────────────────────────────────────
// const BotTester = ({ botName }) => {
//   const [messages, setMessages] = useState(MOCK_TRANSCRIPT);
//   const [input, setInput] = useState("");
//   const [loading, setLoading] = useState(false);
//   const [stats, setStats] = useState({ latency: 0, tokens: 0 });
//   const bottomRef = useRef();

//   useEffect(() => {
//     bottomRef.current?.scrollIntoView({ behavior: "smooth" });
//   }, [messages]);

//   const sendMessage = async () => {
//     if (!input.trim()) return;
//     const userMsg = { role: "user", text: input };
//     setMessages(m => [...m, userMsg]);
//     setInput("");
//     setLoading(true);
//     await new Promise(r => setTimeout(r, 1200 + Math.random() * 800));
//     const latency = Math.floor(800 + Math.random() * 600);
//     const tokens = Math.floor(40 + Math.random() * 120);
//     setStats({ latency, tokens });
//     setMessages(m => [...m, { role: "bot", text: "Thank you for your message. I'm processing your request and will provide the best assistance possible for your query." }]);
//     setLoading(false);
//   };

//   return (
//     <div className="space-y-4">
//       <div className="flex items-center justify-between">
//         <div className="flex items-center gap-2">
//           <span className="w-2 h-2 bg-blue-500 rounded-full animate-pulse" />
//           <span className="text-sm text-slate-600">Testing: <span className="text-slate-800 font-medium">{botName || "Bot"}</span></span>
//         </div>
//         {stats.latency > 0 && (
//           <div className="flex items-center gap-4 text-xs text-slate-500">
//             <span className="flex items-center gap-1"><Icon name="zap" size={11} className="text-blue-600" />{stats.latency}ms</span>
//             <span className="flex items-center gap-1"><Icon name="cpu" size={11} className="text-blue-600" />{stats.tokens} tokens</span>
//           </div>
//         )}
//       </div>

//       <Card>
//         <div className="h-80 overflow-y-auto space-y-3 mb-4 pr-1" style={{ scrollbarWidth: "thin" }}>
//           {messages.map((msg, i) => (
//             <div key={i} className={`flex ${msg.role === "user" ? "justify-end" : "justify-start"}`}>
//               <div className={`max-w-[80%] rounded-2xl px-4 py-2.5 text-sm ${
//                 msg.role === "user"
//                   ? "bg-blue-100 text-blue-900 rounded-br-sm border border-blue-200"
//                   : "bg-slate-100 text-slate-800 rounded-bl-sm border border-slate-300"
//               }`}>
//                 {msg.text}
//               </div>
//             </div>
//           ))}
//           {loading && (
//             <div className="flex justify-start">
//               <div className="bg-slate-100 border border-slate-300 rounded-2xl rounded-bl-sm px-4 py-3 flex items-center gap-1.5">
//                 {[0, 0.15, 0.3].map((d, i) => (
//                   <span key={i} className="w-1.5 h-1.5 bg-blue-500 rounded-full animate-bounce" style={{ animationDelay: `${d}s` }} />
//                 ))}
//               </div>
//             </div>
//           )}
//           <div ref={bottomRef} />
//         </div>
//         <div className="flex gap-2">
//           <input value={input} onChange={e => setInput(e.target.value)}
//             onKeyDown={e => e.key === "Enter" && sendMessage()}
//             placeholder="Type a test message..."
//             className="flex-1 bg-white border border-slate-300 rounded-lg px-3.5 py-2.5 text-sm text-slate-900 placeholder-slate-400 focus:outline-none focus:border-blue-500 transition-all" />
//           <button onClick={sendMessage} disabled={loading || !input.trim()}
//             className="px-4 py-2.5 rounded-lg border border-blue-200 bg-blue-100 text-blue-700 hover:bg-blue-200 disabled:opacity-40 font-semibold text-sm flex items-center gap-2 transition-all">
//             <Icon name="send" size={14} />
//             Send
//           </button>
//         </div>
//       </Card>
//     </div>
//   );
// };

// const VoiceBotTestModal = ({ bot, onClose }) => {
//   const [session, setSession] = useState(null);
//   const [loadingSession, setLoadingSession] = useState(true);
//   const [connecting, setConnecting] = useState(false);
//   const [connected, setConnected] = useState(false);
//   const [micEnabled, setMicEnabled] = useState(true);
//   const roomRef = useRef(null);
//   const localTrackRef = useRef(null);
//   const audioElRef = useRef(null);

//   const botId = bot?.bot_id || bot?.id;
//   const canUseMic =
//     typeof window !== "undefined" &&
//     typeof navigator !== "undefined" &&
//     !!navigator.mediaDevices &&
//     typeof navigator.mediaDevices.getUserMedia === "function";

//   useEffect(() => {
//     let cancelled = false;
//     const loadSession = async () => {
//       if (!botId) return;
//       setLoadingSession(true);
//       try {
//         const data = await createVoiceTestSession(botId);
//         if (cancelled) return;
//         setSession(data);
//       } catch (e) {
//         toast.error(e?.message || "Failed to create voice test session");
//       } finally {
//         if (!cancelled) setLoadingSession(false);
//       }
//     };
//     loadSession();
//     return () => { cancelled = true; };
//   }, [botId]);

//   const cleanup = async () => {
//     try {
//       if (localTrackRef.current) {
//         try { localTrackRef.current.stop(); } catch {}
//         localTrackRef.current = null;
//       }
//       if (roomRef.current) {
//         try { roomRef.current.disconnect(); } catch {}
//         roomRef.current = null;
//       }
//     } finally {
//       setConnected(false);
//       setConnecting(false);
//       setMicEnabled(true);
//     }
//   };

//   useEffect(() => () => { cleanup(); }, []);

//   const handleConnect = async () => {
//     if (!session?.ws_url || !session?.token || connecting || connected) return;
//     if (!canUseMic) {
//       toast.error("Mic access not available. Open this page on HTTPS (or localhost) and allow microphone permission.");
//       return;
//     }
//     setConnecting(true);
//     try {
//       const room = new Room({ autoSubscribe: true });
//       await room.connect(session.ws_url, session.token);
//       roomRef.current = room;

// 	      room.on(RoomEvent.TrackSubscribed, (track) => {
// 	        try {
// 	          if (track?.kind === "audio" && audioElRef.current) {
// 	            track.attach(audioElRef.current);
// 	            // Some browsers require an explicit play() call even with autoplay.
// 	            const el = audioElRef.current;
// 	            if (el && typeof el.play === "function") {
// 	              Promise.resolve(el.play()).catch(() => {});
// 	            }
// 	          }
// 	        } catch {}
// 	      });

//       room.on(RoomEvent.Disconnected, () => {
//         cleanup();
//       });

//       const localTrack = await createLocalAudioTrack({
//         echoCancellation: true,
//         noiseSuppression: true,
//         autoGainControl: true,
//       });
//       localTrackRef.current = localTrack;
//       await room.localParticipant.publishTrack(localTrack);

//       setConnected(true);
//     } catch (e) {
//       toast.error(e?.message || "Failed to connect to voice test room");
//       await cleanup();
//     } finally {
//       setConnecting(false);
//     }
//   };

//   const handleDisconnect = async () => {
//     await cleanup();
//   };

//   const setMic = async (enabled) => {
//     setMicEnabled(enabled);
//     const track = localTrackRef.current;
//     if (!track) return;
//     try {
//       if (enabled && track.unmute) await track.unmute();
//       else if (!enabled && track.mute) await track.mute();
//       else if (track.setMuted) track.setMuted(!enabled);
//       else if (track.mediaStreamTrack) track.mediaStreamTrack.enabled = enabled;
//     } catch {}
//   };

//   return (
//     <div className="fixed inset-0 z-50 flex items-center justify-center">
//       <div className="absolute inset-0 bg-slate-900/40 backdrop-blur-sm" onClick={() => { cleanup(); onClose(); }} />
//       <div className="relative w-full max-w-3xl rounded-2xl border border-slate-200 bg-white p-5 shadow-2xl">
//         <div className="mb-4 flex items-center justify-between">
//           <div className="flex items-center gap-3">
//             <div className="relative flex h-10 w-10 items-center justify-center">
//               <span className={`absolute inline-flex h-10 w-10 rounded-full ${connected ? "bg-blue-300/60 animate-ping" : "bg-slate-200"}`} />
//               <span className={`relative inline-flex h-8 w-8 rounded-full ${connected ? "bg-blue-600" : "bg-slate-300"}`} />
//             </div>
//             <div>
//               <h3 className="text-base font-bold text-slate-900">Voicebot Testing</h3>
//               <p className="text-xs text-slate-500">{bot?.bot_name || "Bot"} • Speak using your mic</p>
//             </div>
//           </div>
//           <button onClick={async () => { await cleanup(); onClose(); }} className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm text-slate-600 hover:bg-slate-100">
//             Close
//           </button>
//         </div>

//         <Card className="mb-4">
//           <div className="flex items-center justify-between gap-3 flex-wrap">
//             <div className="text-sm text-slate-700">
//               {loadingSession ? "Preparing voice test session..." : session?.room_name ? (
//                 <span>Room: <span className="font-mono text-slate-900">{session.room_name}</span></span>
//               ) : "Session unavailable"}
//             </div>
//             <div className="flex items-center gap-2">
//               {!connected ? (
//                 <button
//                   onClick={handleConnect}
//                   disabled={loadingSession || connecting || !session?.token || !canUseMic}
//                   className="px-4 py-2.5 rounded-lg border border-blue-200 bg-blue-100 text-blue-700 hover:bg-blue-200 disabled:opacity-50 font-semibold text-sm flex items-center gap-2 transition-all"
//                 >
//                   {connecting ? "Connecting..." : "Connect"}
//                 </button>
//               ) : (
//                 <>
//                   <button
//                     onClick={() => setMic(!micEnabled)}
//                     className={`px-3 py-2.5 rounded-lg text-sm font-semibold border transition-all flex items-center gap-2 ${
//                       micEnabled ? "bg-white border-slate-300 text-slate-700 hover:bg-slate-50" : "bg-blue-50 border-blue-200 text-blue-700 hover:bg-blue-100"
//                     }`}
//                   >
//                     <Icon name="mic" size={14} />
//                     {micEnabled ? "Mute Mic" : "Unmute Mic"}
//                   </button>
//                   <button
//                     onClick={handleDisconnect}
//                     className="px-3 py-2.5 rounded-lg text-sm font-semibold border border-slate-300 text-slate-700 hover:bg-slate-50 transition-all"
//                   >
//                     Disconnect
//                   </button>
//                 </>
//               )}
//             </div>
//           </div>

//           {session?.configs && (
//             <div className="mt-3 grid grid-cols-3 gap-3 text-xs text-slate-600">
//               <div className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2">
//                 <div className="font-semibold text-slate-700">LLM</div>
//                 <div className="font-mono">{session.configs.llm?.provider || "-"} / {session.configs.llm?.model || "-"}</div>
//               </div>
//               <div className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2">
//                 <div className="font-semibold text-slate-700">STT</div>
//                 <div className="font-mono">{session.configs.stt?.provider || "-"} / {session.configs.stt?.model || "-"}</div>
//               </div>
//               <div className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2">
//                 <div className="font-semibold text-slate-700">TTS</div>
//                 <div className="font-mono">{session.configs.tts?.provider || "-"} / {session.configs.tts?.voice || "-"}</div>
//               </div>
//             </div>
//           )}
//         </Card>

//         <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
//           <div className="flex items-start justify-between gap-4 flex-wrap">
//             <div className="text-sm text-slate-700">
//               <div className="font-semibold text-slate-800 mb-1">How to test</div>
//               <div className="text-slate-600">1. Click Connect</div>
//               <div className="text-slate-600">2. Speak normally into your microphone</div>
//               <div className="text-slate-600">3. You will hear the bot response in this modal</div>
//             </div>
//             <div className="min-w-[240px]">
//               <audio ref={audioElRef} autoPlay playsInline className="w-full" />
//               <div className="mt-2 text-xs text-slate-500">
//                 {!canUseMic
//                   ? "Mic requires HTTPS (or localhost). Use a secure URL and allow microphone permission."
//                   : "If you cannot hear audio, check browser autoplay and mic permissions."}
//               </div>
//             </div>
//           </div>
//         </div>
//       </div>
//     </div>
//   );
// };

// // ─── BotForm ──────────────────────────────────────────────────────────────────
// const TABS = [
//   { id: "basic", label: "Basic Settings", icon: "settings" },
//   { id: "models", label: "AI Models", icon: "cpu" },
//   { id: "prompt", label: "System Prompt", icon: "book" },
//   { id: "rag", label: "RAG Documents", icon: "file" },
//   { id: "voice", label: "Voice Settings", icon: "volume" },
//   { id: "credits", label: "Credits", icon: "credit" },
// ];

// const BotForm = ({ bot, campaigns, onBack, onSave, onUploadDocuments, onDeleteDocuments }) => {
//   const [activeTab, setActiveTab] = useState("basic");
//   const [config, setConfig] = useState(bot ? mapBotToConfig(bot) : { ...DEFAULT_BOT_CONFIG });
//   const [saving, setSaving] = useState(false);
//   const [saved, setSaved] = useState(false);
//   const hasCreditExceeded = (creditConfig) => {
//     const checks = [
//       [creditConfig?.llm_credit_used, creditConfig?.llm_credit_limit],
//       [creditConfig?.stt_credit_used, creditConfig?.stt_credit_limit],
//       [creditConfig?.tts_credit_used, creditConfig?.tts_credit_limit],
//     ];
//     return checks.some(([used, limit]) => Number(limit || 0) > 0 && (Number(used || 0) / Number(limit || 1)) * 100 >= 100);
//   };

//   const creditExceeded = hasCreditExceeded(config.credits);

//   const handleSave = async () => {
//     setSaving(true);
//     await new Promise(r => setTimeout(r, 900));
//     setSaving(false);
//     setSaved(true);
//     onSave(creditExceeded ? { ...config, status: "active" } : config);
//     setTimeout(() => setSaved(false), 2000);
//   };

//   const update = (key, value) => setConfig(c => ({ ...c, [key]: value }));

//   const handleUploadDocuments = async (files) => {
//     const botId = bot?.bot_id || bot?.id;
//     if (!botId) {
//       toast.error("Save the bot before uploading documents");
//       return null;
//     }
//     if (!onUploadDocuments) return null;
//     const updated = await onUploadDocuments(botId, files);
//     if (updated?.rag_documents) {
//       setConfig((prev) => ({
//         ...prev,
//         rag: { ...prev.rag, documents: mapRagDocuments(updated.rag_documents) },
//       }));
//     }
//     return updated;
//   };

//   const handleDeleteDocument = async (doc) => {
//     const botId = bot?.bot_id || bot?.id;
//     if (!botId) {
//       toast.error("Save the bot before removing documents");
//       return null;
//     }
//     if (!onDeleteDocuments) return null;
//     const storedName = doc?.stored || doc?.name;
//     if (!storedName) return null;
//     const updated = await onDeleteDocuments(botId, [storedName]);
//     if (updated?.rag_documents) {
//       setConfig((prev) => ({
//         ...prev,
//         rag: { ...prev.rag, documents: mapRagDocuments(updated.rag_documents) },
//       }));
//     }
//     return updated;
//   };

//   const handleStatusToggle = (isEnabled) => {
//     if (!isEnabled && creditExceeded) {
//       toast.error("Limit exceeded ,Please contact convox team");
//       setConfig((prev) => ({ ...prev, status: "active" }));
//       return;
//     }
//     update("status", isEnabled ? "active" : "disabled");
//   };

//   useEffect(() => {
//     const botId = bot?.bot_id || bot?.id;
//     if (!botId) return undefined;

//     let cancelled = false;
//     const syncUsage = async () => {
//       try {
//         const usage = await getBotUsage(botId);
//         if (!usage || cancelled) return;
//         setConfig((prev) => ({
//           ...prev,
//           credits: {
//             ...prev.credits,
//             llm_credit_used: usage.llm?.used ?? prev.credits.llm_credit_used,
//             llm_credit_limit: usage.llm?.limit ?? prev.credits.llm_credit_limit,
//             stt_credit_used: usage.stt?.used ?? prev.credits.stt_credit_used,
//             stt_credit_limit: usage.stt?.limit ?? prev.credits.stt_credit_limit,
//             tts_credit_used: usage.tts?.used ?? prev.credits.tts_credit_used,
//             tts_credit_limit: usage.tts?.limit ?? prev.credits.tts_credit_limit,
//           },
//         }));
//       } catch {
//         // Keep current values; polling failures should not block editing.
//       }
//     };

//     syncUsage();
//     const intervalId = setInterval(syncUsage, 10000);
//     return () => {
//       cancelled = true;
//       clearInterval(intervalId);
//     };
//   }, [bot?.bot_id, bot?.id]);

//   return (
//     <div className="h-full flex flex-col">
//       {/* Header */}
//       <div className="flex items-center justify-between px-6 py-4 border-b border-slate-200 shrink-0">
//         <div className="flex items-center gap-3">
//           <button onClick={onBack} className="p-2 text-slate-500 hover:text-slate-800 hover:bg-slate-100 rounded-lg transition-all">
//             <Icon name="back" size={18} />
//           </button>
//           <div>
//             <h2 className="text-lg font-bold text-slate-900">{bot ? `${bot.bot_name}` : "Create New Bot"}</h2>
//             {/* <p className="text-xs text-slate-500 mt-0.5">{bot ? `Name: ${bot.bot_name || bot.id}` : "Configure your AI voice bot"}</p> */}
//           </div>
//         </div>
//         <div className="flex items-center gap-3">
//           <button onClick={onBack} className="px-4 py-2 text-sm text-slate-600 hover:text-slate-800 border border-slate-300 rounded-lg transition-all">Cancel</button>
//           <button onClick={handleSave} disabled={saving}
//             className="px-5 py-2 rounded-lg border border-blue-200 bg-blue-100 text-blue-700 hover:bg-blue-200 disabled:opacity-70 font-semibold text-sm flex items-center gap-2 transition-all shadow-sm">
//             {saving ? <Icon name="loader" size={15} /> : saved ? <Icon name="check" size={15} /> : <Icon name="save" size={15} />}
//             {saving ? "Saving..." : saved ? "Saved!" : "Save Bot"}
//           </button>
//         </div>
//       </div>

//       {/* Tabs */}
//       <div className="flex gap-1 px-6 pt-4 pb-0 border-b border-slate-200 overflow-x-auto shrink-0">
//         {TABS.map(tab => (
//           <button key={tab.id} onClick={() => setActiveTab(tab.id)}
//             className={`flex items-center gap-2 px-4 py-2.5 text-sm font-medium rounded-t-lg transition-all whitespace-nowrap border-b-2 -mb-px ${
//               activeTab === tab.id
//                 ? "text-blue-600 border-blue-500 bg-blue-50"
//                 : "text-slate-500 border-transparent hover:text-slate-700 hover:bg-slate-100"
//             }`}>
//             <Icon name={tab.icon} size={13} />
//             {tab.label}
//           </button>
//         ))}
//       </div>

//       {/* Tab Content */}
//       <div className="flex-1 overflow-y-auto p-6">
//         {activeTab === "basic" && (
//           <div className="max-w-8xl space-y-4">
//             <Card>
//               <SectionTitle icon={<Icon name="bot" size={15} />}>Bot Identity</SectionTitle>
//               <div className="space-y-4">
//                 <Input label="Bot Name" required value={config.bot_name} onChange={e => update("bot_name", e.target.value)} placeholder="e.g. Health Insurance Bot" />
//                 <Select label="Campaign" required value={config.campaign_id} onChange={e => update("campaign_id", e.target.value)}
//                   options={[{ value: "", label: "Select campaign..." }, ...(campaigns || []).map(c => ({ value: c.campaign_id, label: c.campaign_name || c.name || c.campaign_id }))]} />
//                 <div className="grid grid-cols-2 gap-4">
//                   <Select label="Language" value={config.language} onChange={e => update("language", e.target.value)} options={LANGUAGES} />
//                   <Select label="Call Type" value={config.call_type} onChange={e => update("call_type", e.target.value)}
//                     options={[{ value: "inbound", label: "Inbound" }, { value: "outbound", label: "Outbound" }]} />
//                 </div>
//                 <div className="flex items-center justify-between bg-slate-100 rounded-lg px-4 py-3">
//                   <div>
//                     <p className="text-sm font-medium text-slate-700">Bot Status</p>
//                     <p className="text-xs text-slate-500 mt-0.5">Enable or disable this bot</p>
//                   </div>
//                   <Toggle checked={creditExceeded || config.status === "active"} onChange={handleStatusToggle} />
//                 </div>
//               </div>
//             </Card>
//           </div>
//         )}
//         {activeTab === "models" && <ModelSelector config={config} onChange={setConfig} />}
//         {activeTab === "prompt" && <PromptEditor prompt={config.prompt} onChange={v => update("prompt", v)} />}
//         {activeTab === "rag" && (
//           <RAGUploader
//             rag={config.rag}
//             onChange={v => update("rag", v)}
//             onUploadDocuments={handleUploadDocuments}
//             onDeleteDocument={handleDeleteDocument}
//           />
//         )}
//         {activeTab === "voice" && <VoiceSettingsPanel settings={config.voice_settings} onChange={v => update("voice_settings", v)} />}
//         {activeTab === "credits" && <CreditsPanel credits={config.credits} onChange={v => update("credits", v)} />}
//       </div>
//     </div>
//   );
// };

// // ─── BotTable ─────────────────────────────────────────────────────────────────
// const BotTable = ({ bots, campaignsById, onEdit, onClone, onDelete, onTest }) => {
//   const findProviderByModel = (providerMap, modelName) => {
//     if (!modelName) return "-";
//     const match = Object.entries(providerMap).find(([, models]) => (models || []).includes(modelName));
//     return match?.[0] || "-";
//   };

//   const getLlmInfo = (bot) => {
//     const model = bot.models?.llm || "-";
//     const provider = bot.provider || findProviderByModel(LLM_PROVIDERS, model);
//     return { provider, model };
//   };

//   const getSttInfo = (bot) => {
//     const model = bot.models?.stt || "-";
//     const provider = findProviderByModel(STT_PROVIDERS, model);
//     return { provider, model };
//   };

//   const getTtsInfo = (bot) => {
//     const model = bot.models?.tts || "-";
//     const provider = findProviderByModel(TTS_PROVIDERS, model);
//     return { provider, model };
//   };

//   if (!bots.length) {
//     return (
//       <div className="py-20 text-center">
//         <Icon name="bot" size={40} className="mx-auto mb-4 text-slate-400" />
//         <p className="text-slate-500 font-medium">No bots found</p>
//         <p className="text-slate-400 text-sm mt-1">Try adjusting your search or create a new bot</p>
//       </div>
//     );
//   }

//   return (
//     <div className="overflow-x-auto">
//       <table className="w-full text-sm">
//         <thead>
//           <tr className="border-b border-slate-200">
//             {["Bot Name", "Campaign", "LLM", "STT", "TTS", "Status", "Created", "Testing", "Actions"].map(h => (
//               <th key={h} className="px-4 py-3 text-left text-xs font-semibold text-slate-500 uppercase tracking-wider">{h}</th>
//             ))}
//           </tr>
//         </thead>
//         <tbody className="divide-y divide-slate-200">
//           {bots.map(bot => (
//             <tr key={bot.bot_id || bot.id} className="hover:bg-slate-100 group transition-colors">
//               <td className="px-4 py-3.5">
//                 <div className="flex items-center gap-2.5">
//                   <div className="w-8 h-8 bg-gradient-to-br from-blue-500/20 to-blue-500/20 border border-slate-300 rounded-lg flex items-center justify-center shrink-0">
//                     <Icon name="bot" size={14} className="text-blue-600" />
//                   </div>
//                   <span className="font-medium text-slate-800">{bot.bot_name || "Unnamed Bot"}</span>
//                 </div>
//               </td>
//               <td className="px-4 py-3.5 text-slate-600">{campaignsById[bot.campaign_id] || bot.campaign_id || "-"}</td>
//               <td className="px-4 py-3.5">
//                 <div className="text-xs">
//                   <div className="font-semibold text-slate-700">{getLlmInfo(bot).provider}</div>
//                   <div className="text-slate-500">{getLlmInfo(bot).model}</div>
//                 </div>
//               </td>
//               <td className="px-4 py-3.5">
//                 <div className="text-xs">
//                   <div className="font-semibold text-slate-700">{getSttInfo(bot).provider}</div>
//                   <div className="text-slate-500">{getSttInfo(bot).model}</div>
//                 </div>
//               </td>
//               <td className="px-4 py-3.5">
//                 <div className="text-xs">
//                   <div className="font-semibold text-slate-700">{getTtsInfo(bot).provider}</div>
//                   <div className="text-slate-500">{getTtsInfo(bot).model}</div>
//                 </div>
//               </td>
//               <td className="px-4 py-3.5"><Badge status={bot.status} /></td>
//               <td className="px-4 py-3.5 text-slate-500 font-mono text-xs">{String(bot.created_at || "").slice(0, 10) || "-"}</td>
//               <td className="px-4 py-3.5">
//                 <button
//                   type="button"
//                   onClick={() => onTest(bot)}
//                   className="inline-flex items-center justify-center rounded-lg border border-blue-200 bg-blue-50 p-1.5 text-blue-600 transition hover:bg-blue-100 hover:text-blue-700"
//                   title="Test Bot"
//                 >
//                   <Icon name="play" size={14} />
//                 </button>
//               </td>
//               <td className="px-4 py-3.5">
//                 <div className="flex items-center gap-1 transition-opacity">
//                   <button onClick={() => onEdit(bot)} className="p-1.5 text-slate-500 hover:text-blue-600 hover:bg-blue-50 rounded-lg transition-all" title="Edit">
//                     <Icon name="edit" size={14} />
//                   </button>
//                   <button onClick={() => onClone(bot)} className="p-1.5 text-slate-500 hover:text-slate-800 hover:bg-slate-200 rounded-lg transition-all" title="Clone">
//                     <Icon name="copy" size={14} />
//                   </button>
//                   <button onClick={() => onDelete(bot)} className="p-1.5 text-slate-500 hover:text-blue-600 hover:bg-blue-50 rounded-lg transition-all" title="Delete">
//                     <Icon name="trash" size={14} />
//                   </button>
//                 </div>
//               </td>
//             </tr>
//           ))}
//         </tbody>
//       </table>
//     </div>
//   );
// };

// // ─── Delete Dialog ────────────────────────────────────────────────────────────
// const DeleteDialog = ({ onConfirm, onCancel }) => (
//   <div className="fixed inset-0 z-50 flex items-center justify-center">
//     <div className="absolute inset-0 bg-slate-900/40 backdrop-blur-sm" onClick={onCancel} />
//     <div className="relative bg-white border border-slate-200 rounded-xl p-6 w-80 shadow-2xl">
//       <div className="w-12 h-12 bg-blue-50 border border-blue-200 rounded-xl flex items-center justify-center mb-4 mx-auto">
//         <Icon name="trash" size={20} className="text-blue-600" />
//       </div>
//       <h3 className="text-base font-bold text-slate-900 text-center mb-1">Delete Bot</h3>
//       <p className="text-sm text-slate-500 text-center mb-5">This action cannot be undone. The bot will be permanently removed.</p>
//       <div className="flex gap-3">
//         <button onClick={onCancel} className="flex-1 px-4 py-2.5 border border-slate-300 text-slate-600 hover:text-slate-800 rounded-lg text-sm transition-all">Cancel</button>
//         <button onClick={onConfirm} className="flex-1 px-4 py-2.5 border border-red-200 bg-red-100 text-red-700 hover:bg-red-300 rounded-lg text-sm font-semibold transition-all">Delete</button>
//       </div>
//     </div>
//   </div>
// );

// // ─── Bot List Page ────────────────────────────────────────────────────────────
// const BotListPage = ({ bots, campaigns, onCreateBot, onEditBot, onCloneBot, onDeleteBot, onTestBot }) => {
//   const [search, setSearch] = useState("");
//   const [filterCampaign, setFilterCampaign] = useState("");
//   const [filterProvider, setFilterProvider] = useState("");
//   const [deleteBot, setDeleteBot] = useState(null);

//   const campaignsById = (campaigns || []).reduce((acc, camp) => {
//     acc[camp.campaign_id] = camp.campaign_name || camp.name || camp.campaign_id;
//     return acc;
//   }, {});

//   const providers = [...new Set(bots.map(b => b.models?.llm || b.llm?.provider).filter(Boolean))];

//   const filtered = bots.filter(b => {
//     const matchSearch = (b.bot_name || "").toLowerCase().includes(search.toLowerCase());
//     const matchCampaign =
//       !filterCampaign || String(b.campaign_id ?? "") === String(filterCampaign);
//     const matchProvider = !filterProvider || (b.models?.llm || b.llm?.provider) === filterProvider;
//     return matchSearch && matchCampaign && matchProvider;
//   });

//   const handleDelete = async () => {
//     if (!deleteBot) return;
//     await onDeleteBot(deleteBot);
//     setDeleteBot(null);
//   };

//   return (
//     <div className="p-6 space-y-5">
//       {/* Stats */}
//       <div className="grid grid-cols-4 gap-4">
//         {[
//           { label: "Total Bots", value: bots.length, color: "text-blue-600" },
//           { label: "Active", value: bots.filter(b => b.status === "active").length, color: "text-blue-600" },
//           { label: "Disabled", value: bots.filter(b => b.status === "disabled").length, color: "text-slate-600" },
//           { label: "Campaigns", value: new Set(bots.map(b => b.campaign_id)).size, color: "text-blue-600" },
//         ].map(s => (
//           <div key={s.label} className="bg-white border border-slate-200 rounded-xl p-4">
//             <p className="text-xs text-slate-500 uppercase tracking-wider font-semibold">{s.label}</p>
//             <p className={`text-2xl font-bold mt-1 ${s.color}`}>{s.value}</p>
//           </div>
//         ))}
//       </div>

//       {/* Filters + Create */}
//       <div className="flex items-center gap-3 flex-wrap">
//         <div className="relative flex-1 min-w-56">
//           <Icon name="search" size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" />
//           <input value={search} onChange={e => setSearch(e.target.value)} placeholder="Search bots..."
//             className="w-full bg-white border border-slate-200 rounded-lg pl-9 pr-4 py-2.5 text-sm text-slate-800 placeholder-slate-400 focus:outline-none focus:border-blue-500 transition-all" />
//         </div>
//         <div className="relative">
//           <Icon name="filter" size={13} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" />
//           <select value={filterCampaign} onChange={e => setFilterCampaign(e.target.value)}
//             className="bg-white border border-slate-200 rounded-lg pl-8 pr-8 py-2.5 text-sm text-slate-600 focus:outline-none focus:border-blue-500 transition-all appearance-none cursor-pointer">
//             <option value="">All Campaigns</option>
//             {(campaigns || []).map(c => (
//               <option key={c.campaign_id} value={c.campaign_id}>
//                 {c.campaign_name || c.name || c.campaign_id}
//               </option>
//             ))}
//           </select>
//         </div>
//         <div className="relative">
//           <select value={filterProvider} onChange={e => setFilterProvider(e.target.value)}
//             className="bg-white border border-slate-200 rounded-lg px-3 py-2.5 text-sm text-slate-600 focus:outline-none focus:border-blue-500 transition-all appearance-none cursor-pointer">
//             <option value="">All LLM Providers</option>
//             {providers.map(p => <option key={p} value={p}>{p}</option>)}
//           </select>
//         </div>
//         <button onClick={onCreateBot}
//           className="flex items-center gap-2 px-4 py-2.5 rounded-lg border border-blue-200 bg-blue-100 text-blue-700 hover:bg-blue-200 font-bold text-sm shadow-sm transition-all ml-auto">
//           <Icon name="plus" size={15} />
//           Create Bot
//         </button>
//       </div>

//       {/* Table */}
//       <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
//         <BotTable
//           bots={filtered}
//           campaignsById={campaignsById}
//           onEdit={onEditBot}
//           onClone={onCloneBot}
//           onDelete={setDeleteBot}
//           onTest={onTestBot}
//         />
//       </div>

//       {deleteBot && <DeleteDialog onConfirm={handleDelete} onCancel={() => setDeleteBot(null)} />}
//     </div>
//   );
// };

// // ─── Root App ─────────────────────────────────────────────────────────────────
// export default function BotManagementApp() {
//   const [page, setPage] = useState("list"); // "list" | "form"
//   const [editingBot, setEditingBot] = useState(null);
//   const [testingBot, setTestingBot] = useState(null);
//   const [bots, setBots] = useState([]);
//   const [campaigns, setCampaigns] = useState([]);

//   const handleCreateBot = () => { setEditingBot(null); setPage("form"); };
//   const handleEditBot = (bot) => { setEditingBot(bot); setPage("form"); };
//   const handleBack = () => { setEditingBot(null); setPage("list"); };

//   useEffect(() => {
//     const loadData = async () => {
//       try {
//         const [botsData, campaignsData] = await Promise.all([getBots(), getAllCampaigns()]);
//         setBots(botsData || []);
//         setCampaigns(campaignsData?.campaigns || campaignsData?.active_campaigns || []);
//       } catch {
//         toast.error("Failed to load bot management data");
//       }
//     };
//     loadData();
//   }, []);

//   const toPayload = (config) => ({
//     bot_name: config.bot_name || `bot-${Date.now()}`,
//     campaign_id: config.campaign_id || "",
//     status: config.status || "draft",
//     provider: (config.llm?.provider || "openai").toLowerCase(),
//     models: {
//       llm_provider: toStoredProvider(config.llm?.provider),
//       llm: config.llm?.model,
//       stt_provider: toStoredProvider(config.stt?.provider),
//       stt: config.stt?.model,
//       tts_provider: toStoredProvider(config.tts?.provider),
//       tts: config.tts?.voice,
//       voice: config.tts?.voice,
//       language: config.stt?.language,
//     },
//     voice_settings: {
//       greeting_message: config.voice_settings?.greeting,
//       interrupt_sensitivity: config.voice_settings?.interrupt_sensitivity,
//       silence_timeout_seconds: Number(config.voice_settings?.silence_timeout ?? 0),
//       response_delay_seconds: Number(config.voice_settings?.response_delay ?? 0),
//     },
//     system_prompt: config.prompt?.system_prompt,
//     temperature: Number(config.llm?.temperature ?? 0.7),
//     max_tokens: Number(config.llm?.max_tokens ?? 500),
//     rag_documents: (config.rag?.documents || []).map((doc) => {
//       if (typeof doc === "string") return doc;
//       return doc.stored || doc.name || doc.original || doc;
//     }),
//     credits: {
//       llm_credit_limit: Number(config.credits?.llm_credit_limit || 0),
//       llm_credit_used: Number(config.credits?.llm_credit_used || 0),
//       stt_credit_limit: Number(config.credits?.stt_credit_limit || 0),
//       stt_credit_used: Number(config.credits?.stt_credit_used || 0),
//       tts_credit_limit: Number(config.credits?.tts_credit_limit || 0),
//       tts_credit_used: Number(config.credits?.tts_credit_used || 0),
//     },
//   });

//   const handleSave = async (config) => {
//     try {
//       const payload = toPayload(config);
//       if (editingBot?.bot_id) {
//         const updated = await updateBot(editingBot.bot_id, payload);
//         setBots((prev) => prev.map((b) => (b.bot_id === editingBot.bot_id ? { ...b, ...updated } : b)));
//         toast.success("Bot updated");
//       } else {
//         const result = await createBot(payload);
//         const bot = result?.bot;
//         if (!bot?.bot_id) {
//           throw new Error("Backend did not return saved bot data");
//         }
//         setBots((prev) => [bot, ...prev]);
//         toast.success("Bot created");
//       }
//       setEditingBot(null);
//       setPage("list");
//     } catch (error) {
//       toast.error(error?.message || "Failed to save bot");
//     }
//   };

//   const handleUploadDocuments = async (botId, files) => {
//     if (!botId) {
//       toast.error("Save the bot before uploading documents");
//       return null;
//     }
//     try {
//       const updated = await uploadDocuments(botId, files);
//       if (updated) {
//         setBots((prev) => prev.map((b) => (b.bot_id === updated.bot_id ? { ...b, ...updated } : b)));
//         setEditingBot((prev) => (prev && (prev.bot_id === updated.bot_id) ? { ...prev, ...updated } : prev));
//         toast.success("Documents uploaded");
//       }
//       return updated;
//     } catch (error) {
//       toast.error(error?.message || "Upload failed");
//       return null;
//     }
//   };

//   const handleDeleteDocuments = async (botId, documents) => {
//     if (!botId) {
//       toast.error("Save the bot before removing documents");
//       return null;
//     }
//     try {
//       const updated = await removeDocuments(botId, documents);
//       if (updated) {
//         setBots((prev) => prev.map((b) => (b.bot_id === updated.bot_id ? { ...b, ...updated } : b)));
//         setEditingBot((prev) => (prev && (prev.bot_id === updated.bot_id) ? { ...prev, ...updated } : prev));
//         toast.success("Document removed");
//       }
//       return updated;
//     } catch (error) {
//       toast.error(error?.message || "Remove failed");
//       return null;
//     }
//   };

//   const handleDeleteBot = async (bot) => {
//     try {
//       const botId = bot?.bot_id || bot?.id;
//       if (!botId) return;
//       await deleteBot(botId);
//       setBots((prev) => prev.filter((b) => (b.bot_id || b.id) !== botId));
//       toast.success("Bot deleted");
//     } catch (error) {
//       toast.error(error?.message || "Failed to delete bot");
//     }
//   };

//   const handleCloneBot = async (bot) => {
//     try {
//       const clonePayload = {
//         bot_name: `${bot.bot_name || "Bot"} (Copy)`,
//         campaign_id: bot.campaign_id || "",
//         status: bot.status || "draft",
//         provider: bot.provider || "openai",
//         models: bot.models || {},
//         system_prompt: bot.system_prompt || DEFAULT_BOT_CONFIG.prompt.system_prompt,
//         temperature: Number(bot.temperature ?? DEFAULT_BOT_CONFIG.llm.temperature),
//         max_tokens: Number(bot.max_tokens ?? DEFAULT_BOT_CONFIG.llm.max_tokens),
//         rag_documents: bot.rag_documents || [],
//         credits: {
//           llm_credit_limit: Number(bot.credits?.llm_credit_limit ?? DEFAULT_BOT_CONFIG.credits.llm_credit_limit),
//           llm_credit_used: Number(bot.credits?.llm_credit_used ?? DEFAULT_BOT_CONFIG.credits.llm_credit_used),
//           stt_credit_limit: Number(bot.credits?.stt_credit_limit ?? DEFAULT_BOT_CONFIG.credits.stt_credit_limit),
//           stt_credit_used: Number(bot.credits?.stt_credit_used ?? DEFAULT_BOT_CONFIG.credits.stt_credit_used),
//           tts_credit_limit: Number(bot.credits?.tts_credit_limit ?? DEFAULT_BOT_CONFIG.credits.tts_credit_limit),
//           tts_credit_used: Number(bot.credits?.tts_credit_used ?? DEFAULT_BOT_CONFIG.credits.tts_credit_used),
//         },
//       };
//       const result = await createBot(clonePayload);
//       const cloned = result?.bot;
//       if (!cloned?.bot_id) {
//         throw new Error("Backend did not return cloned bot data");
//       }
//       setBots((prev) => [cloned, ...prev]);
//       toast.success("Bot cloned");
//     } catch (error) {
//       toast.error(error?.message || "Failed to clone bot");
//     }
//   };

//   const handleTestBot = (bot) => {
//     setTestingBot(bot);
//   };

//   return (
//     <div className="min-h-screen bg-slate-50 font-sans" style={{ fontFamily: "'DM Sans', 'Segoe UI', sans-serif" }}>
//       <style>{`
//         @import url('https://fonts.googleapis.com/css2?family=DM+Sans:ital,opsz,wght@0,9..40,300;0,9..40,400;0,9..40,500;0,9..40,600;0,9..40,700;0,9..40,800&family=DM+Mono:wght@400;500&display=swap');
//         * { box-sizing: border-box; }
//         ::-webkit-scrollbar { width: 5px; height: 5px; }
//         ::-webkit-scrollbar-track { background: transparent; }
//         ::-webkit-scrollbar-thumb { background: #94a3b8; border-radius: 10px; }
//         ::-webkit-scrollbar-thumb:hover { background: #64748b; }
//         input[type=range]::-webkit-slider-thumb { appearance: none; width: 14px; height: 14px; border-radius: 50%; background: #2563eb; cursor: pointer; }
//         select option { background: #ffffff; color: #0f172a; }
//       `}</style>

//       {/* Sidebar */}
//       <div className="flex h-screen overflow-hidden">
//         {/* Main */}
//         <main className="flex-1 flex flex-col overflow-hidden">
//           {/* Topbar */}
//           <header className="h-14 border-b border-slate-200 px-6 flex items-center justify-between bg-slate-50/80 backdrop-blur-sm shrink-0">
//             <div>
//               <h1 className="text-base font-bold text-slate-900">Bot Management</h1>
//               <p className="text-xs text-slate-400">Manage AI voice bots for campaigns</p>
//             </div>
//           </header>

//           {/* Page Content */}
//           <div className="flex-1 overflow-y-auto">
//             {page === "list" && (
//               <BotListPage
//                 bots={bots}
//                 campaigns={campaigns}
//                 onCreateBot={handleCreateBot}
//                 onEditBot={handleEditBot}
//                 onCloneBot={handleCloneBot}
//                 onDeleteBot={handleDeleteBot}
//                 onTestBot={handleTestBot}
//               />
//             )}
//             {page === "form" && (
//               <BotForm
//                 bot={editingBot}
//                 campaigns={campaigns}
//                 onBack={handleBack}
//                 onSave={handleSave}
//                 onUploadDocuments={handleUploadDocuments}
//                 onDeleteDocuments={handleDeleteDocuments}
//               />
//             )}
//             {testingBot && (
//               <VoiceBotTestModal
//                 bot={testingBot}
//                 onClose={() => setTestingBot(null)}
//               />
//             )}
//           </div>
//         </main>
//       </div>
//     </div>
//   );
// }
import { useState, useEffect, useRef } from "react";
import toast from "react-hot-toast";
import { Room, createLocalAudioTrack, RoomEvent } from "livekit-client";
import { createBot, createVoiceTestSession, deleteBot, getBotUsage, getBots, getPromptTemplates, getToolCatalog, getVoiceCatalog, updateBot, uploadDocuments, removeDocuments, addBotWebsite, updateBotWebsite, syncBotWebsite, removeBotWebsite } from "../services/botService";
import { getAllCampaigns } from "../services/campaignService";
import { formatDate } from "../utils/formatters";
import WebsiteEmbedKeysPanel from "../features/chatbot/WebsiteEmbedKeysPanel";

const LLM_PROVIDERS = {
  Groq: ["openai/gpt-oss-20b", "openai/gpt-oss-120b"],
  OpenAI: ["gpt-4o", "gpt-4-turbo", "gpt-3.5-turbo"],
  Anthropic: ["claude-opus-4", "claude-sonnet-4", "claude-haiku-4"],
  Azure: ["gpt-4o-azure", "gpt-4-azure", "gpt-35-turbo"],
};

const FALLBACK_VOICE_CATALOG = {
  stt: {
    provider: "azure",
    enabled: true,
    language: "en-IN",
    label: "Azure Speech-to-Text",
  },
  voices: [
    { id: "ring_ai", label: "Ring AI", description: "Natural Indian English voice", language: "en-IN", tts_provider: "sarvam", tts_voice: "meera" },
    { id: "azure_aarti", label: "Aarti (Azure)", description: "Azure neural voice", language: "en-IN", tts_provider: "azure", tts_voice: "en-IN-AartiNeural" },
    { id: "azure_prabhat", label: "Prabhat (Azure)", description: "Azure neural voice", language: "en-IN", tts_provider: "azure", tts_voice: "en-IN-PrabhatNeural" },
  ],
};

const STT_PROVIDERS = {
  Azure: ["whisper", "azure-speech-v3", "azure-speech-v2"],
  Deepgram: ["nova-2", "nova", "enhanced", "base"],
  "Groq Whisper": ["whisper-large-v3", "whisper-large-v3-turbo"],
  AssemblyAI: ["best", "nano", "slam-1"],
};

const TTS_PROVIDERS = {
  "Azure TTS": ["en-US-JennyNeural", "en-US-GuyNeural", "en-US-AriaNeural", "en-GB-SoniaNeural"],
  ElevenLabs: ["Rachel", "Drew", "Clyde", "Paul", "Domi", "Dave"],
  PlayHT: ["en-US-ryan", "en-US-linda", "en-US-olivia"],
  Google: ["en-US-Wavenet-A", "en-US-Wavenet-B", "en-US-Neural2-A"],
};

const MOCK_TRANSCRIPT = [];

const LANGUAGES = ["en", "en-US", "en-GB", "es", "fr", "de", "hi", "ar", "zh", "ja"];

const DEFAULT_RUNTIME_PROMPT =
  "Live phone style: warm, respectful, and professional — conversational but not casual. " +
  "Prefer 1–2 short spoken sentences (max 3 when sharing essential facts). " +
  "Ask only one question per turn. Do not re-greet or re-ask details already given. " +
  "Infer intent through messy speech-to-text; never mention recognition errors. " +
  "Plain speech only (no markdown/bullets). Follow the business flow; never invent amounts, dates, or payment status. " +
  "Use transfer/end tools only when the flow truly requires them.";

const FALLBACK_TOOL_CATALOG = [
  {
    id: "transfer_call",
    tool_name: "transfer_call",
    label: "Transfer to Human Agent",
    description: "Transfer the caller to a human agent when they ask for a person or need escalation.",
    parameters_schema: { type: "object", properties: { reason: { type: "string" }, message: { type: "string" } } },
    handler_type: "builtin",
    handler_config: { handler: "transfer_call", target: "" },
  },
  {
    id: "end_call",
    tool_name: "end_call",
    label: "End Call",
    description: "End the phone call politely when the conversation is complete.",
    parameters_schema: { type: "object", properties: { message: { type: "string" } } },
    handler_type: "builtin",
    handler_config: { handler: "end_call" },
  },
  {
    id: "create_ticket",
    tool_name: "create_ticket",
    label: "Create Support Ticket",
    description: "Create a support ticket from the current call transcription.",
    parameters_schema: { type: "object", properties: { message: { type: "string" } } },
    handler_type: "builtin",
    handler_config: { handler: "create_ticket" },
  },
  {
    id: "speak",
    tool_name: "speak",
    label: "Speak Fixed Message",
    description: "Speak a configured message without ending the call.",
    parameters_schema: { type: "object", properties: { message: { type: "string" } } },
    handler_type: "builtin",
    handler_config: { handler: "speak" },
  },
];

const FALLBACK_VALIDATION_PRESETS = [
  { id: "transfer_confirm_yes", rule_name: "transfer_confirm_yes", label: 'Transfer when caller says "yes"', trigger_on: "user_input", rule_type: "affirmative", rule_config: {}, on_match: "tool", on_match_tool: "transfer_call", sort_order: 1 },
  { id: "transfer_confirm_no", rule_name: "transfer_confirm_no", label: 'Decline transfer when caller says "no"', trigger_on: "user_input", rule_type: "negative", rule_config: {}, on_match: "speak", on_match_message: "Okay. Let me know if I can help with anything else.", sort_order: 2 },
  { id: "out_of_scope_reply", rule_name: "out_of_scope_reply", label: "Replace out-of-scope LLM replies", trigger_on: "llm_output", rule_type: "out_of_scope", rule_config: {}, on_match: "speak", on_match_message: "I don't have information about that.", sort_order: 3 },
  { id: "transfer_offer_detected", rule_name: "transfer_offer_detected", label: "Detect transfer offer from bot", trigger_on: "llm_output", rule_type: "transfer_offer", rule_config: {}, on_match: "transfer_offer", sort_order: 4 },
  { id: "goodbye_detected", rule_name: "goodbye_detected", label: "End call on goodbye", trigger_on: "llm_output", rule_type: "goodbye", rule_config: {}, on_match: "end_call", sort_order: 5 },
];

const DEFAULT_ENABLED_TOOLS = ["transfer_call", "end_call"];
const DEFAULT_ENABLED_VALIDATIONS = ["transfer_confirm_yes", "transfer_confirm_no", "out_of_scope_reply", "transfer_offer_detected", "goodbye_detected"];

const catalogItemToTool = (item, enabled = true) => ({
  tool_name: item.tool_name,
  description: item.description || "",
  parameters_schema: item.parameters_schema || { type: "object", properties: {} },
  handler_type: item.handler_type || "builtin",
  handler_config: item.handler_config || { handler: item.tool_name },
  enabled,
});

const presetToValidation = (preset, enabled = true) => ({
  rule_name: preset.rule_name,
  trigger_on: preset.trigger_on,
  rule_type: preset.rule_type,
  rule_config: preset.rule_config || {},
  on_match: preset.on_match,
  on_match_message: preset.on_match_message || null,
  on_match_tool: preset.on_match_tool || null,
  sort_order: preset.sort_order || 0,
  enabled,
});

const buildDefaultTools = (catalog = FALLBACK_TOOL_CATALOG) =>
  catalog
    .filter((item) => DEFAULT_ENABLED_TOOLS.includes(item.tool_name))
    .map((item) => catalogItemToTool(item, true));

const buildDefaultValidations = (presets = FALLBACK_VALIDATION_PRESETS) =>
  presets
    .filter((item) => DEFAULT_ENABLED_VALIDATIONS.includes(item.id))
    .map((item) => presetToValidation(item, true));

const DEFAULT_BOT_CONFIG = {
  bot_name: "",
  campaign_id: "",
  language: "en",
  call_type: "inbound",
  status: "active",
  llm: { provider: "Groq", model: "openai/gpt-oss-20b", temperature: 0.7, max_tokens: 500 },
  stt: { provider: "Azure", model: "whisper", language: "en-US" },
  tts: { voice_id: "ring_ai", voice: "meera", speed: 1.0, pitch: 0 },
  prompt: {
    system_prompt:
      "You are a professional phone voice assistant for customer conversations.\n" +
      "Greet once at the start, then help the caller with your assigned business purpose.\n" +
      "Stay warm and respectful. Keep answers short. Ask one question at a time.\n" +
      "Use only facts from this prompt and call variables. Do not invent details.\n" +
      "If something is out of scope, say so briefly and offer to connect a human when appropriate.\n" +
      "Never ask for ATM PIN, CVV, OTP, or passwords.",
    runtime_prompt: DEFAULT_RUNTIME_PROMPT,
    strict_policy:
      "Stay within the business purpose. No invented facts, tickets, or payment confirmations. " +
      "No re-greet after opening. One question per turn. Speak in the configured language.",

    variables: {},
    dynamic_variables: [],
    max_response_length: 30,
    memory_size: 10,
  },
  voice_settings: {
    greeting: "Hello! How can I help you today?",
    out_of_scope_response: "I don't have information about that.",
    hangup_confirm_message: "Alright. Is there anything else I can help you with, or shall I end the call?",
    max_call_duration_seconds: 0,
    max_call_duration_message: "We've reached the maximum call time. Thank you for calling. Goodbye.",
    offer_human_on_out_of_scope: false,
    human_transfer_offer_message: "I may not have the details you need. Would you like me to transfer this call to a live agent?",
    transfer_announce_message: "Sure, I will transfer your call to a human agent now.",
    silence_timeout: 2,
    interrupt_sensitivity: "medium",
    response_delay: 0.3,
  },
  tools: buildDefaultTools(),
  validations: buildDefaultValidations(),
  rag: { documents: [] },
  websites: [],
  credits: {
    monthly_limit: 100,
    warning_threshold: 80,
    stop_on_exhausted: true,
    llm_credit_limit: 500000,
    llm_credit_used: 0,
    stt_credit_limit: 100,
    stt_credit_used: 0,
    tts_credit_limit: 100,
    tts_credit_used: 0,
  },
};

const toUiProvider = (value, fallback) => {
  const raw = String(value || "").trim().toLowerCase();
  if (!raw) return fallback;
  const map = {
    groq: "Groq",
    openai: "OpenAI",
    anthropic: "Anthropic",
    azure: "Azure",
    deepgram: "Deepgram",
    "groq whisper": "Groq Whisper",
    assemblyai: "AssemblyAI",
    "azure tts": "Azure TTS",
    elevenlabs: "ElevenLabs",
    playht: "PlayHT",
    google: "Google",
  };
  return map[raw] || fallback;
};

const toStoredProvider = (uiValue) => {
  const raw = String(uiValue || "").trim().toLowerCase();
  const map = {
    "groq whisper": "groq",
    "azure tts": "azure",
    elevenlabs: "elevenlabs",
  };
  return map[raw] || raw;
};

const mapRagDocuments = (documents = []) =>
  (documents || []).map((doc) => {
    if (typeof doc === "string") {
      return {
        id: `doc_${doc}`,
        name: doc,
        stored: doc,
        size: 0,
        type: doc.split(".").pop()?.toUpperCase() || "DOC",
        status: "indexed",
        uploadedAt: "",
      };
    }
    const displayName = doc?.original || doc?.name || doc?.stored || "document";
    return {
      id: doc?.id || `doc_${displayName}`,
      name: displayName,
      stored: doc?.stored || doc?.name || displayName,
      size: doc?.size ?? 0,
      type: doc?.type || displayName.split(".").pop()?.toUpperCase() || "DOC",
      status: doc?.status || "indexed",
      uploadedAt: doc?.uploadedAt || "",
      source: doc?.source || "",
    };
  });

const mapBotToConfig = (bot) => ({
  ...DEFAULT_BOT_CONFIG,
  bot_name: bot?.bot_name || "",
  campaign_id: bot?.campaign_id || "",
  status: bot?.status || "active",
  llm: {
    ...DEFAULT_BOT_CONFIG.llm,
    provider: toUiProvider(bot?.provider, DEFAULT_BOT_CONFIG.llm.provider),
    model: bot?.models?.llm || DEFAULT_BOT_CONFIG.llm.model,
    temperature: Number(bot?.temperature ?? DEFAULT_BOT_CONFIG.llm.temperature),
    max_tokens: Number(bot?.max_tokens ?? DEFAULT_BOT_CONFIG.llm.max_tokens),
  },
  stt: {
    ...DEFAULT_BOT_CONFIG.stt,
    provider: toUiProvider(bot?.models?.stt_provider, DEFAULT_BOT_CONFIG.stt.provider),
    model: bot?.models?.stt || DEFAULT_BOT_CONFIG.stt.model,
    language: bot?.models?.language || DEFAULT_BOT_CONFIG.stt.language,
  },
  tts: {
    ...DEFAULT_BOT_CONFIG.tts,
    voice_id:
      bot?.models?.voice_id
      || bot?.voice_settings?.voice_id
      || bot?.voice_settings?.voiceId
      || DEFAULT_BOT_CONFIG.tts.voice_id,
    voice: bot?.models?.voice || bot?.models?.tts || DEFAULT_BOT_CONFIG.tts.voice,
  },
  prompt: {
    ...DEFAULT_BOT_CONFIG.prompt,
    system_prompt: bot?.system_prompt || DEFAULT_BOT_CONFIG.prompt.system_prompt,
    runtime_prompt: bot?.runtime_prompt || DEFAULT_BOT_CONFIG.prompt.runtime_prompt,
    strict_policy: bot?.strict_policy || DEFAULT_BOT_CONFIG.prompt.strict_policy,
    variables:
      bot?.prompt_variables
      || bot?.voice_settings?.prompt_variables
      || bot?.voice_settings?.promptVariables
      || DEFAULT_BOT_CONFIG.prompt.variables,
    dynamic_variables: (() => {
      const raw =
        bot?.dynamic_variables
        || bot?.voice_settings?.dynamic_variables
        || bot?.voice_settings?.dynamicVariables
        || [];
      if (Array.isArray(raw) && raw.length) {
        return raw.map((v) => ({
          name: v.name || v.variable_name || "",
          display_name: v.display_name || v.displayName || v.name || "",
          description: v.description || "",
          required: !!(v.required ?? v.is_required),
          default_value: v.default_value || v.default || "",
        })).filter((v) => v.name);
      }
      // Migrate legacy flat prompt_variables map into optional definitions
      const legacy =
        bot?.prompt_variables
        || bot?.voice_settings?.prompt_variables
        || {};
      if (legacy && typeof legacy === "object" && !Array.isArray(legacy)) {
        return Object.keys(legacy).map((name) => ({
          name,
          display_name: name.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase()),
          description: "",
          required: false,
          default_value: typeof legacy[name] === "string" ? legacy[name] : "",
        }));
      }
      return [];
    })(),
  },
  tools: Array.isArray(bot?.tools) && bot.tools.length ? bot.tools : DEFAULT_BOT_CONFIG.tools,
  validations: Array.isArray(bot?.validations) && bot.validations.length ? bot.validations : DEFAULT_BOT_CONFIG.validations,
  voice_settings: {
    ...DEFAULT_BOT_CONFIG.voice_settings,
    greeting:
      bot?.voice_settings?.greeting_message
        ?? bot?.voice_settings?.greetingMessage
        ?? DEFAULT_BOT_CONFIG.voice_settings.greeting,
    out_of_scope_response:
      bot?.voice_settings?.out_of_scope_response
        ?? bot?.voice_settings?.outOfScopeResponse
        ?? DEFAULT_BOT_CONFIG.voice_settings.out_of_scope_response,
    hangup_confirm_message:
      bot?.voice_settings?.hangup_confirm_message
        ?? bot?.voice_settings?.hangupConfirmMessage
        ?? DEFAULT_BOT_CONFIG.voice_settings.hangup_confirm_message,
    max_call_duration_seconds: Number(
      bot?.voice_settings?.max_call_duration_seconds
        ?? bot?.voice_settings?.maxCallDurationSeconds
        ?? DEFAULT_BOT_CONFIG.voice_settings.max_call_duration_seconds
    ),
    max_call_duration_message:
      bot?.voice_settings?.max_call_duration_message
        ?? bot?.voice_settings?.maxCallDurationMessage
        ?? DEFAULT_BOT_CONFIG.voice_settings.max_call_duration_message,
    offer_human_on_out_of_scope: (() => {
      const raw =
        bot?.voice_settings?.offer_human_on_out_of_scope
        ?? bot?.voice_settings?.offerHumanOnOutOfScope;
      if (raw === undefined || raw === null) {
        return DEFAULT_BOT_CONFIG.voice_settings.offer_human_on_out_of_scope;
      }
      if (typeof raw === "boolean") return raw;
      return ["1", "true", "yes", "y", "on"].includes(String(raw).trim().toLowerCase());
    })(),
    human_transfer_offer_message:
      bot?.voice_settings?.human_transfer_offer_message
        ?? bot?.voice_settings?.humanTransferOfferMessage
        ?? DEFAULT_BOT_CONFIG.voice_settings.human_transfer_offer_message,
    transfer_announce_message:
      bot?.voice_settings?.transfer_announce_message
        ?? bot?.voice_settings?.transferAnnounceMessage
        ?? DEFAULT_BOT_CONFIG.voice_settings.transfer_announce_message,
    interrupt_sensitivity:
      bot?.voice_settings?.interrupt_sensitivity
        ?? bot?.voice_settings?.interruptSensitivity
        ?? DEFAULT_BOT_CONFIG.voice_settings.interrupt_sensitivity,
    silence_timeout: Number(
      bot?.voice_settings?.silence_timeout_seconds
        ?? bot?.voice_settings?.silenceTimeoutSeconds
        ?? DEFAULT_BOT_CONFIG.voice_settings.silence_timeout
    ),
    response_delay: Number(
      bot?.voice_settings?.response_delay_seconds
        ?? bot?.voice_settings?.responseDelaySeconds
        ?? DEFAULT_BOT_CONFIG.voice_settings.response_delay
    ),
  },
  credits: {
    ...DEFAULT_BOT_CONFIG.credits,
    ...(bot?.credits || {}),
  },
  rag: {
    documents: mapRagDocuments(bot?.rag_documents || []),
  },
  websites: Array.isArray(bot?.website_sources) ? bot.website_sources : [],
});

// ─── Icons ────────────────────────────────────────────────────────────────────
const Icon = ({ name, size = 16, className = "" }) => {
  const icons = {
    bot: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className={className}><rect x="3" y="11" width="18" height="10" rx="2"/><circle cx="12" cy="5" r="2"/><path d="M12 7v4"/><line x1="8" y1="16" x2="8" y2="16"/><line x1="16" y1="16" x2="16" y2="16"/></svg>,
    plus: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" className={className}><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>,
    search: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={className}><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>,
    edit: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={className}><path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"/><path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"/></svg>,
    copy: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={className}><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>,
    trash: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={className}><polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6"/><path d="M14 11v6"/><path d="M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"/></svg>,
    back: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={className}><line x1="19" y1="12" x2="5" y2="12"/><polyline points="12 19 5 12 12 5"/></svg>,
    save: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={className}><path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2z"/><polyline points="17 21 17 13 7 13 7 21"/><polyline points="7 3 7 8 15 8"/></svg>,
    upload: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={className}><polyline points="16 16 12 12 8 16"/><line x1="12" y1="12" x2="12" y2="21"/><path d="M20.39 18.39A5 5 0 0 0 18 9h-1.26A8 8 0 1 0 3 16.3"/></svg>,
    file: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={className}><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg>,
    send: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={className}><line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/></svg>,
    play: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className={className}><polygon points="8 5 19 12 8 19 8 5" /></svg>,
    zap: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={className}><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>,
    mic: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={className}><path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/><line x1="12" y1="19" x2="12" y2="23"/><line x1="8" y1="23" x2="16" y2="23"/></svg>,
    volume: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={className}><polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><path d="M19.07 4.93a10 10 0 0 1 0 14.14"/><path d="M15.54 8.46a5 5 0 0 1 0 7.07"/></svg>,
    cpu: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={className}><rect x="4" y="4" width="16" height="16" rx="2"/><rect x="9" y="9" width="6" height="6"/><line x1="9" y1="1" x2="9" y2="4"/><line x1="15" y1="1" x2="15" y2="4"/><line x1="9" y1="20" x2="9" y2="23"/><line x1="15" y1="20" x2="15" y2="23"/><line x1="20" y1="9" x2="23" y2="9"/><line x1="20" y1="14" x2="23" y2="14"/><line x1="1" y1="9" x2="4" y2="9"/><line x1="1" y1="14" x2="4" y2="14"/></svg>,
    credit: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={className}><rect x="1" y="4" width="22" height="16" rx="2"/><line x1="1" y1="10" x2="23" y2="10"/></svg>,
    check: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" className={className}><polyline points="20 6 9 17 4 12"/></svg>,
    x: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" className={className}><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>,
    filter: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={className}><polygon points="22 3 2 3 10 12.46 10 19 14 21 14 12.46 22 3"/></svg>,
    loader: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={`animate-spin ${className}`}><path d="M21 12a9 9 0 1 1-6.219-8.56"/></svg>,
    book: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={className}><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"/></svg>,
    settings: <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={className}><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.68 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.68a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.4 9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>,
  };
  return icons[name] || null;
};

// ─── Shared UI Primitives ─────────────────────────────────────────────────────
const Badge = ({ status }) => {
  const safeStatus = status || "indexed";
  const styles = {
    active: "bg-blue-50 text-blue-600 border border-blue-200",
    disabled: "bg-red-50 text-red-600 border border-red-200",
    indexing: "bg-blue-50 text-blue-600 border border-blue-200",
    indexed: "bg-blue-50 text-blue-600 border border-blue-200",
  };
  return (
    <span className={`inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-xs font-medium ${styles[safeStatus] || styles.disabled}`}>
      <span
        className={`w-1.5 h-1.5 rounded-full ${
          safeStatus === "active"
            ? "bg-blue-500"
            : safeStatus === "disabled"
              ? "bg-red-500"
              : safeStatus === "indexing"
                ? "bg-blue-500 animate-pulse"
                : "bg-blue-500"
        }`}
      />
      {safeStatus.charAt(0).toUpperCase() + safeStatus.slice(1)}
    </span>
  );
};

const Label = ({ children, required }) => (
  <label className="block text-xs font-semibold text-slate-600 uppercase tracking-wider mb-1.5">
    {children}{required && <span className="text-blue-600 ml-1">*</span>}
  </label>
);

const Input = ({ label, required, className = "", ...props }) => (
  <div>
    {label && <Label required={required}>{label}</Label>}
    <input
      className={`w-full bg-white border border-slate-300 rounded-lg px-3.5 py-2.5 text-sm text-slate-900 placeholder-slate-400 focus:outline-none focus:border-blue-500 focus:ring-1 focus:ring-blue-100 transition-all ${className}`}
      {...props}
    />
  </div>
);

const Select = ({ label, required, options = [], className = "", ...props }) => (
  <div>
    {label && <Label required={required}>{label}</Label>}
    <select
      className={`w-full bg-white border border-slate-300 rounded-lg px-3.5 py-2.5 text-sm text-slate-900 focus:outline-none focus:border-blue-500 focus:ring-1 focus:ring-blue-100 transition-all appearance-none cursor-pointer ${className}`}
      {...props}
    >
      {options.map(opt => (
        <option key={opt.value ?? opt} value={opt.value ?? opt} className="bg-white">{opt.label ?? opt}</option>
      ))}
    </select>
  </div>
);

const Textarea = ({ label, required, rows = 4, className = "", ...props }) => (
  <div>
    {label && <Label required={required}>{label}</Label>}
    <textarea
      rows={rows}
      className={`w-full bg-white border border-slate-300 rounded-lg px-3.5 py-2.5 text-sm text-slate-900 placeholder-slate-400 focus:outline-none focus:border-blue-500 focus:ring-1 focus:ring-blue-100 transition-all resize-none font-mono ${className}`}
      {...props}
    />
  </div>
);

const Toggle = ({ checked, onChange, label }) => (
  <label className="flex items-center gap-3 cursor-pointer select-none">
    <button
      type="button"
      aria-pressed={checked}
      onClick={() => onChange(!checked)}
      className={`relative h-6 w-11 rounded-full transition-colors duration-200 ${
        checked ? "bg-blue-600" : "bg-slate-300"
      }`}
    >
      <span
        className={`absolute left-0.5 top-0.5 h-5 w-5 rounded-full bg-white shadow-sm transition-transform duration-200 ${
          checked ? "translate-x-5" : "translate-x-0"
        }`}
      />
    </button>
    {label && <span className="text-sm text-slate-700">{label}</span>}
  </label>
);

const RangeInput = ({ label, min, max, step = 0.1, value, onChange, suffix = "" }) => (
  <div>
    {label && <Label>{label}</Label>}
    <div className="flex items-center gap-3">
      <input
        type="range" min={min} max={max} step={step} value={value}
        onChange={e => onChange(parseFloat(e.target.value))}
        className="flex-1 h-1.5 bg-slate-300 rounded-full appearance-none cursor-pointer accent-blue-600"
      />
      <span className="text-sm text-slate-700 w-14 text-right font-mono bg-slate-100 px-2 py-1 rounded">{value}{suffix}</span>
    </div>
  </div>
);

const Card = ({ children, className = "" }) => (
  <div className={`bg-white border border-slate-200 rounded-xl p-5 ${className}`}>{children}</div>
);

const SectionTitle = ({ icon, children }) => (
  <div className="flex items-center gap-2 mb-4">
    <span className="text-blue-600">{icon}</span>
    <h3 className="text-sm font-bold text-slate-800 uppercase tracking-wider">{children}</h3>
  </div>
);

// ─── Voice picker (TTS voice from tts_voices table) ───────────────────────────
const normalizeVoiceKey = (value) => String(value || "").trim().toLowerCase();

const findVoiceById = (voices, voiceId) => {
  const key = normalizeVoiceKey(voiceId);
  if (!key) return null;
  return voices.find(
    (v) =>
      normalizeVoiceKey(v.id) === key
      || normalizeVoiceKey(v.voice_id) === key
  ) || null;
};

const VoicePickerCard = ({ config, onChange, voiceCatalog = FALLBACK_VOICE_CATALOG }) => {
  const voices = voiceCatalog?.voices?.length ? voiceCatalog.voices : FALLBACK_VOICE_CATALOG.voices;
  const providerOptions = [...new Set(voices.map((v) => String(v.tts_provider || v.provider_name || "").toLowerCase()).filter(Boolean))];
  const selectedProvider = config.tts?.tts_provider || config.tts?.provider || providerOptions[0] || "sarvam";
  const filteredVoices = voices.filter((v) => {
    const p = String(v.tts_provider || v.provider_name || "").toLowerCase();
    return !selectedProvider || p === String(selectedProvider).toLowerCase();
  });
  const selected = findVoiceById(filteredVoices.length ? filteredVoices : voices, config.tts?.voice_id);

  const handleProviderChange = (provider) => {
    onChange({
      ...config,
      tts: {
        ...config.tts,
        tts_provider: provider,
        provider,
        voice_id: "",
        voice: "",
      },
    });
  };

  const handleVoiceChange = (voiceId) => {
    const pool = filteredVoices.length ? filteredVoices : voices;
    const voice = findVoiceById(pool, voiceId);
    onChange({
      ...config,
      tts: {
        ...config.tts,
        voice_id: voice?.id || voice?.voice_id || voiceId,
        voice: voice?.tts_voice || voice?.voice_name || config.tts?.voice,
        tts_provider: voice?.tts_provider || voice?.provider_name || selectedProvider,
        provider: voice?.tts_provider || voice?.provider_name || selectedProvider,
      },
      stt: {
        ...config.stt,
        language: voice?.language || config.stt?.language,
      },
    });
  };

  return (
    <Card>
      <SectionTitle icon={<Icon name="volume" size={15} />}>Bot Voice (TTS)</SectionTitle>
      <p className="mb-3 text-xs text-slate-500">
        Select TTS provider and voice for this bot.
      </p>
      <Select
        label="TTS Provider"
        value={selectedProvider}
        onChange={(e) => handleProviderChange(e.target.value)}
        options={providerOptions.map((p) => ({ value: p, label: p }))}
      />
      <Select
        label="Voice"
        value={selected?.id || selected?.voice_id || config.tts?.voice_id || ""}
        onChange={(e) => handleVoiceChange(e.target.value)}
        options={(filteredVoices.length ? filteredVoices : voices).map((v) => ({
          value: v.id || v.voice_id,
          label: v.label || v.renamed_voice || v.id,
        }))}
      />
      {selected && (
        <p className="mt-2 text-xs text-slate-500">
          Provider: <span className="font-mono">{selected.tts_provider || selected.provider_name}</span>
          {" · "}
          Engine voice: <span className="font-mono">{selected.tts_voice || selected.voice_name}</span>
          {" · "}
          Language: <span className="font-mono">{selected.language}</span>
        </p>
      )}
      {selected?.description && (
        <p className="mt-1 text-xs text-slate-400">{selected.description}</p>
      )}
    </Card>
  );
};

// ─── ModelSelector ────────────────────────────────────────────────────────────
const ModelSelector = ({ config, onChange, voiceCatalog = FALLBACK_VOICE_CATALOG }) => {
  const update = (section, key, value) => onChange({ ...config, [section]: { ...config[section], [key]: value } });
  const sttInfo = voiceCatalog?.stt || FALLBACK_VOICE_CATALOG.stt;

  return (
    <div className="space-y-6">
      {/* LLM */}
      <Card>
        <SectionTitle icon={<Icon name="cpu" size={15} />}>Large Language Model</SectionTitle>
        <div className="grid grid-cols-2 gap-4">
          <Select label="Provider" value={config.llm.provider}
            onChange={e => update("llm", "provider", e.target.value)}
            options={Object.keys(LLM_PROVIDERS)} />
          <Select label="Model" value={config.llm.model}
            onChange={e => update("llm", "model", e.target.value)}
            options={LLM_PROVIDERS[config.llm.provider] || []} />
          <div>
            <RangeInput label="Temperature" min={0} max={2} step={0.1} value={config.llm.temperature}
              onChange={v => update("llm", "temperature", v)} />
          </div>
          <Input label="Max Tokens" type="number" value={config.llm.max_tokens}
            onChange={e => update("llm", "max_tokens", parseInt(e.target.value))} />
        </div>
      </Card>

      {/* STT — server-controlled via config/voice_catalog.json */}
      <Card>
        <SectionTitle icon={<Icon name="mic" size={15} />}>Speech-to-Text</SectionTitle>
        <div className="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3 text-sm text-slate-700">
          <div className="font-semibold text-slate-800">{sttInfo.label || "Server STT"}</div>
          <div className="mt-1 text-slate-600">
            Provider: <span className="font-mono">{sttInfo.provider || "azure"}</span>
            {" · "}
            Language: <span className="font-mono">{sttInfo.language || "en-IN"}</span>
          </div>
          <p className="mt-2 text-xs text-slate-500">
            STT uses the server-wide voice catalog configuration.
          </p>
        </div>
      </Card>

      <VoicePickerCard config={config} onChange={onChange} voiceCatalog={voiceCatalog} />
    </div>
  );
};

// ─── PromptEditor ─────────────────────────────────────────────────────────────
const PromptEditor = ({ prompt, onChange, templates = [], config, onConfigChange, voiceCatalog }) => {
  const update = (key, value) => onChange({ ...prompt, [key]: value });
  const charCount = (prompt.system_prompt || "").length;

  const applyTemplate = (templateId) => {
    const template = templates.find((t) => t.id === templateId);
    if (!template) return;
    onChange({
      ...prompt,
      system_prompt: template.content || prompt.system_prompt,
      runtime_prompt: template.runtime_prompt || prompt.runtime_prompt || DEFAULT_RUNTIME_PROMPT,
      strict_policy: template.strict_policy || prompt.strict_policy || "",
    });
  };

  const updateVariable = (key, value) => {
    const variables = { ...(prompt.variables || {}) };
    if (!value) delete variables[key];
    else variables[key] = value;
    update("variables", variables);
  };

  const dynamicVariables = Array.isArray(prompt.dynamic_variables) ? prompt.dynamic_variables : [];

  const updateDynamicVariable = (index, field, value) => {
    const next = dynamicVariables.map((row, i) => (i === index ? { ...row, [field]: value } : row));
    update("dynamic_variables", next);
  };

  const addDynamicVariable = () => {
    update("dynamic_variables", [
      ...dynamicVariables,
      { name: "", display_name: "", description: "", required: false, default_value: "" },
    ]);
  };

  const removeDynamicVariable = (index) => {
    update("dynamic_variables", dynamicVariables.filter((_, i) => i !== index));
  };

  const variableEntries = Object.entries(prompt.variables || {});

  return (
    <div className="space-y-5">
      {config && onConfigChange && (
        <VoicePickerCard config={config} onChange={onConfigChange} voiceCatalog={voiceCatalog} />
      )}

      {templates.length > 0 && (
        <Card>
          <SectionTitle icon={<Icon name="book" size={15} />}>Start from Template</SectionTitle>
          <select
            defaultValue=""
            onChange={(e) => {
              if (e.target.value) applyTemplate(e.target.value);
              e.target.value = "";
            }}
            className="w-full bg-white border border-slate-300 rounded-lg px-3.5 py-2.5 text-sm text-slate-900 focus:outline-none focus:border-blue-500"
          >
            <option value="">Choose a prompt template...</option>
            {templates.map((t) => (
              <option key={t.id} value={t.id}>{t.name}</option>
            ))}
          </select>
        </Card>
      )}

      <Card>
        <SectionTitle icon={<Icon name="book" size={15} />}>Persona &amp; Business Flow</SectionTitle>
        <p className="mb-3 text-xs text-slate-500">
          Main instructions: who the bot is, what it can do, and call flow.
          Use placeholders like {"{{customer_name}}"} for Dynamic Variables.
        </p>
        <div className="relative">
          <Textarea rows={10} value={prompt.system_prompt} placeholder="You are a voice assistant for..."
            onChange={e => update("system_prompt", e.target.value)} />
          <span className="absolute bottom-3 right-3 text-xs text-slate-400">{charCount} chars</span>
        </div>
      </Card>

      <Card>
        <SectionTitle icon={<Icon name="volume" size={15} />}>Speaking Style (prompt)</SectionTitle>
        <p className="mb-3 text-xs text-slate-500">Instructions for how the bot should phrase replies — not the TTS voice. Pick the actual voice above.</p>
        <Textarea rows={4} value={prompt.runtime_prompt || ""} placeholder={DEFAULT_RUNTIME_PROMPT}
          onChange={e => update("runtime_prompt", e.target.value)} />
      </Card>

      <Card>
        <SectionTitle icon={<Icon name="settings" size={15} />}>Guardrails (optional)</SectionTitle>
        <p className="mb-3 text-xs text-slate-500">Override default strict policy. Leave blank to use server defaults.</p>
        <Textarea rows={4} value={prompt.strict_policy || ""} placeholder="STRICT POLICY: ..."
          onChange={e => update("strict_policy", e.target.value)} />
      </Card>

      <Card>
        <SectionTitle icon={<Icon name="zap" size={15} />}>Dynamic Variables</SectionTitle>
        <p className="mb-3 text-xs text-slate-500">
          Optional. Define any variables for this bot (name, display label, required).
          Reference them in the prompt as {"{{variable_name}}"}. Values are filled when starting a call.
        </p>
        <div className="space-y-3">
          {dynamicVariables.length === 0 && (
            <p className="text-xs text-slate-400">No variables yet. Add one if you want personalized prompts per call.</p>
          )}
          {dynamicVariables.map((row, index) => (
            <div key={index} className="rounded-lg border border-slate-200 bg-slate-50/80 p-3 space-y-2">
              <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                <div>
                  <Label>Variable Name</Label>
                  <input
                    value={row.name || ""}
                    onChange={(e) => {
                      const cleaned = e.target.value.replace(/[^a-zA-Z0-9_]/g, "_");
                      updateDynamicVariable(index, "name", cleaned);
                      if (!row.display_name) {
                        updateDynamicVariable(index, "display_name", cleaned.replace(/_/g, " "));
                      }
                    }}
                    placeholder="customer_name"
                    className="w-full bg-white border border-slate-300 rounded-lg px-3 py-2 text-sm font-mono"
                  />
                </div>
                <div>
                  <Label>Display Name</Label>
                  <input
                    value={row.display_name || ""}
                    onChange={(e) => updateDynamicVariable(index, "display_name", e.target.value)}
                    placeholder="Customer Name"
                    className="w-full bg-white border border-slate-300 rounded-lg px-3 py-2 text-sm"
                  />
                </div>
              </div>
              <div>
                <Label>Description (optional)</Label>
                <input
                  value={row.description || ""}
                  onChange={(e) => updateDynamicVariable(index, "description", e.target.value)}
                  placeholder="Shown when starting a call"
                  className="w-full bg-white border border-slate-300 rounded-lg px-3 py-2 text-sm"
                />
              </div>
              <div className="flex flex-wrap items-center gap-4">
                <label className="inline-flex items-center gap-2 text-sm text-slate-700">
                  <input
                    type="checkbox"
                    checked={!!row.required}
                    onChange={(e) => updateDynamicVariable(index, "required", e.target.checked)}
                  />
                  Required at call start
                </label>
                {row.name ? (
                  <code className="text-xs bg-white border border-slate-200 rounded px-2 py-1 text-blue-700">
                    {`{{${row.name}}}`}
                  </code>
                ) : null}
                <button
                  type="button"
                  onClick={() => removeDynamicVariable(index)}
                  className="ml-auto text-sm text-red-600 hover:text-red-700 font-medium"
                >
                  Remove
                </button>
              </div>
            </div>
          ))}
          <button
            type="button"
            onClick={addDynamicVariable}
            className="text-sm text-blue-600 hover:text-blue-700 font-medium"
          >
            + Add variable
          </button>
        </div>
      </Card>

      <Card>
        <SectionTitle icon={<Icon name="zap" size={15} />}>Static Prompt Defaults (legacy)</SectionTitle>
        <p className="mb-3 text-xs text-slate-500">
          Optional fixed defaults for {"{variable_name}"} style placeholders. Prefer Dynamic Variables for per-call values.
        </p>
        <div className="space-y-2">
          {variableEntries.map(([key, value]) => (
            <div key={key} className="grid grid-cols-2 gap-2">
              <input value={key} readOnly className="bg-slate-50 border border-slate-200 rounded-lg px-3 py-2 text-sm font-mono" />
              <input value={value} onChange={(e) => updateVariable(key, e.target.value)}
                className="bg-white border border-slate-300 rounded-lg px-3 py-2 text-sm" />
            </div>
          ))}
          <button
            type="button"
            onClick={() => {
              const name = window.prompt("Variable name (e.g. company_name)");
              if (!name) return;
              updateVariable(name.trim(), "");
            }}
            className="text-sm text-blue-600 hover:text-blue-700 font-medium"
          >
            + Add static default
          </button>
        </div>
      </Card>

      <div className="grid grid-cols-2 gap-4">
        <Card>
          <Label>Max Response Length (words)</Label>
          <input type="number" value={prompt.max_response_length}
            onChange={e => update("max_response_length", parseInt(e.target.value, 10) || 0)}
            className="w-full bg-white border border-slate-300 rounded-lg px-3.5 py-2.5 text-sm text-slate-900 focus:outline-none focus:border-blue-500 transition-all" />
        </Card>
        <Card>
          <Label>Conversation Memory Size (turns)</Label>
          <input type="number" value={prompt.memory_size}
            onChange={e => update("memory_size", parseInt(e.target.value, 10) || 0)}
            className="w-full bg-white border border-slate-300 rounded-lg px-3.5 py-2.5 text-sm text-slate-900 focus:outline-none focus:border-blue-500 transition-all" />
        </Card>
      </div>
    </div>
  );
};

// ─── ToolsPanel ───────────────────────────────────────────────────────────────
const ToolsPanel = ({ tools, onChange, catalog = FALLBACK_TOOL_CATALOG }) => {
  const isEnabled = (toolName) => (tools || []).some((t) => t.tool_name === toolName && t.enabled !== false);

  const getTool = (toolName) => (tools || []).find((t) => t.tool_name === toolName);

  const toggleTool = (catalogItem, enabled) => {
    const existing = getTool(catalogItem.tool_name);
    if (enabled) {
      if (existing) {
        onChange((tools || []).map((t) => (t.tool_name === catalogItem.tool_name ? { ...t, enabled: true } : t)));
      } else {
        onChange([...(tools || []), catalogItemToTool(catalogItem, true)]);
      }
      return;
    }
    onChange((tools || []).map((t) => (t.tool_name === catalogItem.tool_name ? { ...t, enabled: false } : t)));
  };

  const updateDescription = (toolName, description) => {
    onChange((tools || []).map((t) => (t.tool_name === toolName ? { ...t, description } : t)));
  };

  const updateHandlerConfig = (toolName, patch) => {
    onChange(
      (tools || []).map((t) => {
        if (t.tool_name !== toolName) return t;
        const prev = t.handler_config || { handler: toolName };
        return { ...t, handler_config: { ...prev, ...patch } };
      })
    );
  };

  return (
    <div className="space-y-4">
      <Card>
        <SectionTitle icon={<Icon name="zap" size={15} />}>Agent Actions</SectionTitle>
        <p className="mb-4 text-sm text-slate-500">Enable tools the LLM can call during a live call. Descriptions are sent to the model as function definitions.</p>
        <div className="space-y-3">
          {catalog.map((item) => {
            const enabled = isEnabled(item.tool_name);
            const configured = getTool(item.tool_name);
            const transferTarget =
              configured?.handler_config?.target ||
              configured?.handler_config?.transfer_to ||
              "";
            return (
              <div key={item.tool_name} className={`rounded-xl border p-4 transition-all ${enabled ? "border-blue-200 bg-blue-50/40" : "border-slate-200 bg-white"}`}>
                <label className="flex items-start gap-3 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={enabled}
                    onChange={(e) => toggleTool(item, e.target.checked)}
                    className="mt-1 h-4 w-4 rounded border-slate-300 text-blue-600"
                  />
                  <div className="flex-1">
                    <div className="font-semibold text-slate-800">{item.label || item.tool_name}</div>
                    <div className="text-xs text-slate-500 mt-0.5 font-mono">{item.tool_name}</div>
                  </div>
                </label>
                {enabled && (
                  <div className="mt-3 pl-7 space-y-3">
                    <div>
                      <Label>Description for LLM</Label>
                      <Textarea
                        rows={2}
                        value={configured?.description || item.description || ""}
                        onChange={(e) => updateDescription(item.tool_name, e.target.value)}
                      />
                    </div>
                    {item.tool_name === "transfer_call" && (
                      <div>
                        <Label>Transfer DID / SIP URI</Label>
                        <input
                          type="text"
                          value={transferTarget}
                          placeholder="e.g. 4065199668 or sip:4065199668@172.17.13.199:5060"
                          onChange={(e) =>
                            updateHandlerConfig(item.tool_name, {
                              handler: "transfer_call",
                              target: e.target.value,
                            })
                          }
                          className="w-full bg-white border border-slate-300 rounded-lg px-3.5 py-2.5 text-sm text-slate-900 focus:outline-none focus:border-blue-500 transition-all"
                        />
                        <p className="mt-1 text-xs text-slate-500">
                          Per-bot destination used in the transfer event. Falls back to VOICEBOT_TRANSFER_TARGET if empty.
                        </p>
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </Card>
    </div>
  );
};

// ─── RulesPanel ───────────────────────────────────────────────────────────────
const RulesPanel = ({ validations, onChange, presets = FALLBACK_VALIDATION_PRESETS }) => {
  const isEnabled = (ruleName) => (validations || []).some((v) => v.rule_name === ruleName && v.enabled !== false);

  const getRule = (ruleName) => (validations || []).find((v) => v.rule_name === ruleName);

  const toggleRule = (preset, enabled) => {
    const existing = getRule(preset.rule_name);
    if (enabled) {
      if (existing) {
        onChange((validations || []).map((v) => (v.rule_name === preset.rule_name ? { ...v, enabled: true } : v)));
      } else {
        onChange([...(validations || []), presetToValidation(preset, true)]);
      }
      return;
    }
    onChange((validations || []).map((v) => (v.rule_name === preset.rule_name ? { ...v, enabled: false } : v)));
  };

  const updateMessage = (ruleName, message) => {
    onChange((validations || []).map((v) => (v.rule_name === ruleName ? { ...v, on_match_message: message } : v)));
  };

  return (
    <div className="space-y-4">
      <Card>
        <SectionTitle icon={<Icon name="settings" size={15} />}>Conversation Rules</SectionTitle>
        <p className="mb-4 text-sm text-slate-500">Guardrails that run before or after the LLM on each turn — transfer confirmations, out-of-scope handling, goodbye detection.</p>
        <div className="space-y-3">
          {presets.map((preset) => {
            const enabled = isEnabled(preset.rule_name);
            const configured = getRule(preset.rule_name);
            return (
              <div key={preset.id} className={`rounded-xl border p-4 ${enabled ? "border-emerald-200 bg-emerald-50/40" : "border-slate-200 bg-white"}`}>
                <label className="flex items-start gap-3 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={enabled}
                    onChange={(e) => toggleRule(preset, e.target.checked)}
                    className="mt-1 h-4 w-4 rounded border-slate-300 text-emerald-600"
                  />
                  <div className="flex-1">
                    <div className="font-semibold text-slate-800">{preset.label}</div>
                    <div className="text-xs text-slate-500 mt-1">
                      When: <span className="font-mono">{preset.trigger_on}</span> · If: <span className="font-mono">{preset.rule_type}</span> · Then: <span className="font-mono">{preset.on_match}</span>
                    </div>
                  </div>
                </label>
                {enabled && preset.on_match === "speak" && (
                  <div className="mt-3 pl-7">
                    <Label>Replacement message</Label>
                    <Textarea
                      rows={2}
                      value={configured?.on_match_message || preset.on_match_message || ""}
                      onChange={(e) => updateMessage(preset.rule_name, e.target.value)}
                    />
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </Card>
    </div>
  );
};

const WEBSITE_REFRESH_OPTIONS = [
  { value: 6, label: "Every 6 hours" },
  { value: 12, label: "Every 12 hours" },
  { value: 24, label: "Every day" },
  { value: 72, label: "Every 3 days" },
  { value: 168, label: "Every 7 days" },
];

const websiteErrorText = (error) => error?.response?.data?.detail || error?.message || "Could not update the website";

const WebsiteSourcesPanel = ({ botId, websites, onUpdated }) => {
  const [url, setUrl] = useState("");
  const [hours, setHours] = useState(24);
  const [busyId, setBusyId] = useState("");

  const run = async (id, action) => {
    if (!botId) {
      toast.error("Save the bot before adding a website");
      return;
    }
    setBusyId(id);
    try {
      const updated = await action();
      if (updated) onUpdated(updated);
      return updated;
    } catch (error) {
      toast.error(typeof websiteErrorText(error) === "string" ? websiteErrorText(error) : "Could not update the website");
      return null;
    } finally {
      setBusyId("");
    }
  };

  const addWebsite = async () => {
    const updated = await run("add", () => addBotWebsite(botId, { url: url.trim(), refresh_hours: Number(hours) }));
    if (!updated) return;
    setUrl("");
    const added = [...(updated.website_sources || [])].reverse().find((item) => item.url);
    if (added?.status === "error") toast.error(added.error || "Could not read that website");
  };

  return (
    <Card>
      <SectionTitle icon={<Icon name="copy" size={15} />}>Website knowledge</SectionTitle>
      <p className="mb-4 text-sm text-slate-500">
        The bot reads this site into the same knowledge used by voice and chat. Set how often it should read the site again and replace changed pages.
      </p>
      <div className="grid gap-3 md:grid-cols-[1fr_180px_auto]">
        <Input label="Website URL" value={url} placeholder="https://example.com" onChange={(e) => setUrl(e.target.value)} />
        <Select
          label="Refresh"
          value={String(hours)}
          onChange={(e) => setHours(Number(e.target.value))}
          options={WEBSITE_REFRESH_OPTIONS.map((option) => ({ value: String(option.value), label: option.label }))}
        />
        <div className="flex items-end">
          <button
            type="button"
            disabled={busyId === "add" || !url.trim()}
            onClick={addWebsite}
            className="h-[42px] rounded-lg bg-slate-900 px-4 text-sm font-medium text-white disabled:opacity-50"
          >
            {busyId === "add" ? "Reading..." : "Add website"}
          </button>
        </div>
      </div>
      {(websites || []).length > 0 && (
        <div className="mt-4 space-y-2">
          {websites.map((site) => (
            <div key={site.id} className="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0">
                  <p className="truncate text-sm font-medium text-slate-800">{site.url}</p>
                  <p className="mt-1 text-xs text-slate-500">
                    {site.page_count || 0} pages · {site.status || "pending"}
                    {site.last_synced_at ? ` · last read ${new Date(site.last_synced_at).toLocaleString()}` : ""}
                    {site.next_sync_at ? ` · next ${new Date(site.next_sync_at).toLocaleString()}` : ""}
                  </p>
                  {site.error && <p className="mt-1 text-xs text-rose-600">{site.error}</p>}
                  {site.warning && <p className="mt-1 text-xs text-amber-700">{site.warning}</p>}
                </div>
                <div className="flex items-center gap-2">
                  <select
                    value={String(site.refresh_hours || 24)}
                    onChange={(e) => run(site.id, () => updateBotWebsite(botId, site.id, { refresh_hours: Number(e.target.value) }))}
                    className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-xs text-slate-700"
                  >
                    {WEBSITE_REFRESH_OPTIONS.map((option) => (
                      <option key={option.value} value={option.value}>{option.label}</option>
                    ))}
                  </select>
                  <button
                    type="button"
                    disabled={busyId === site.id}
                    onClick={() => run(site.id, () => syncBotWebsite(botId, site.id))}
                    className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700"
                  >
                    {busyId === site.id ? "Reading..." : "Refresh now"}
                  </button>
                  <button
                    type="button"
                    onClick={() => run(`del-${site.id}`, () => removeBotWebsite(botId, site.id))}
                    className="p-1.5 text-slate-500 hover:text-rose-600"
                  >
                    <Icon name="trash" size={14} />
                  </button>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}
    </Card>
  );
};

// ─── RAGUploader ──────────────────────────────────────────────────────────────
const RAGUploader = ({ rag, onChange, onUploadDocuments, onDeleteDocument }) => {
  const [dragging, setDragging] = useState(false);
  const [uploading, setUploading] = useState(false);
  const fileRef = useRef();

  const addDocs = async (files) => {
    const list = Array.from(files || []);
    if (!list.length) return;

    if (!onUploadDocuments) {
      const newDocs = list.map((f) => ({
        id: `doc_${Date.now()}_${Math.random().toString(36).slice(2)}`,
        name: f.name,
        size: f.size,
        type: f.name.split(".").pop().toUpperCase(),
        status: "indexing",
        uploadedAt: new Date().toISOString().split("T")[0],
      }));
      const updated = { ...rag, documents: [...rag.documents, ...newDocs] };
      onChange(updated);
      // Simulate indexing after 2s
      setTimeout(() => {
        onChange({
          ...updated,
          documents: updated.documents.map((d) =>
            newDocs.find((n) => n.id === d.id) ? { ...d, status: "indexed" } : d
          ),
        });
      }, 2000);
      return;
    }

    setUploading(true);
    try {
      const updated = await onUploadDocuments(list);
      if (updated?.rag_documents) {
        onChange({ ...rag, documents: mapRagDocuments(updated.rag_documents) });
      }
    } finally {
      setUploading(false);
    }
  };

  const deleteDoc = async (doc) => {
    if (!onDeleteDocument) {
      onChange({ ...rag, documents: rag.documents.filter(d => d.id !== doc.id) });
      return;
    }
    await onDeleteDocument(doc);
  };

  return (
    <div className="space-y-5">
      <div
        onDragOver={e => { e.preventDefault(); setDragging(true); }}
        onDragLeave={() => setDragging(false)}
        onDrop={e => { e.preventDefault(); setDragging(false); addDocs(e.dataTransfer.files); }}
        onClick={() => !uploading && fileRef.current?.click()}
        className={`border-2 border-dashed rounded-xl p-10 text-center cursor-pointer transition-all ${dragging ? "border-blue-500 bg-blue-50" : "border-slate-300 hover:border-slate-300 hover:bg-slate-100"}`}
      >
        <input ref={fileRef} type="file" multiple accept=".pdf,.docx,.txt" className="hidden"
          onChange={e => { addDocs(e.target.files); e.target.value = ""; }} disabled={uploading} />
        <Icon name="upload" size={32} className="mx-auto mb-3 text-slate-500" />
        <p className="text-sm text-slate-600 font-medium">{uploading ? "Uploading documents..." : "Drop files here or click to upload"}</p>
        <p className="text-xs text-slate-400 mt-1">Supported formats: PDF, DOCX, and TXT. Images are not supported.</p>
      </div>

      {rag.documents.filter((doc) => doc.source !== "website").length > 0 && (
        <Card>
          <SectionTitle icon={<Icon name="file" size={15} />}>Uploaded Documents ({rag.documents.filter((doc) => doc.source !== "website").length})</SectionTitle>
          <div className="space-y-2">
            {rag.documents.filter((doc) => doc.source !== "website").map(doc => (
              <div key={doc.id} className="flex items-center gap-3 bg-slate-100 rounded-lg px-4 py-3 group">
                <div className="w-8 h-8 bg-slate-300 rounded-lg flex items-center justify-center text-xs font-bold text-slate-700">{doc.type}</div>
                <div className="flex-1 min-w-0">
                  <p className="text-sm text-slate-800 truncate font-medium">{doc.name}</p>
                  <p className="text-xs text-slate-500">{(doc.size / 1024).toFixed(1)} KB · {doc.uploadedAt}</p>
                </div>
                <Badge status={doc.status} />
                <button onClick={() => deleteDoc(doc)} className="p-1.5 text-slate-500 hover:text-blue-600 transition-all">
                  <Icon name="trash" size={14} />
                </button>
              </div>
            ))}
          </div>
        </Card>
      )}
    </div>
  );
};

// ─── VoiceSettings ────────────────────────────────────────────────────────────
const VoiceSettingsPanel = ({ settings, onChange }) => {
  const update = (key, value) => onChange({ ...settings, [key]: value });
  return (
    <div className="space-y-5">
      <Card>
        <SectionTitle icon={<Icon name="volume" size={15} />}>Greeting & Behavior</SectionTitle>
        <div className="space-y-4">
          <Input label="Greeting Message" value={settings.greeting} onChange={e => update("greeting", e.target.value)}
            placeholder="Hello! How can I help you today?" />
          <Textarea label="Out-of-Scope Response" rows={2} value={settings.out_of_scope_response || ""}
            onChange={e => update("out_of_scope_response", e.target.value)}
            placeholder="I don't have information about that." />
          <Textarea label="Hangup Confirm Message" rows={2} value={settings.hangup_confirm_message || ""}
            onChange={e => update("hangup_confirm_message", e.target.value)}
            placeholder="Alright. Is there anything else I can help you with, or shall I end the call?" />
          <Select label="Interrupt Sensitivity" value={settings.interrupt_sensitivity}
            onChange={e => update("interrupt_sensitivity", e.target.value)}
            options={["low", "medium", "high"]} />
        </div>
      </Card>
      <Card>
        <SectionTitle icon={<Icon name="zap" size={15} />}>Call Limits & Live Agent</SectionTitle>
        <div className="space-y-4">
          <div>
            <Label>Max Call Duration (seconds)</Label>
            <input
              type="number"
              min={0}
              step={30}
              value={Number(settings.max_call_duration_seconds ?? 0)}
              onChange={e => update("max_call_duration_seconds", Math.max(0, parseInt(e.target.value || "0", 10)))}
              className="w-full bg-white border border-slate-300 rounded-lg px-3.5 py-2.5 text-sm text-slate-900 focus:outline-none focus:border-blue-500 transition-all"
            />
            <p className="text-xs text-slate-500 mt-1">0 = no limit. When reached, bot says disconnect message and hangs up.</p>
          </div>
          <Textarea label="Max Duration Disconnect Message" rows={2} value={settings.max_call_duration_message || ""}
            onChange={e => update("max_call_duration_message", e.target.value)} />
          <Toggle
            checked={!!settings.offer_human_on_out_of_scope}
            onChange={v => update("offer_human_on_out_of_scope", v)}
            label="Offer live-agent transfer when bot cannot answer"
          />
          <Textarea label="Live Agent Transfer Offer Message" rows={2} value={settings.human_transfer_offer_message || ""}
            onChange={e => update("human_transfer_offer_message", e.target.value)} />
          <Textarea label="Transfer Announce Message" rows={2} value={settings.transfer_announce_message || ""}
            onChange={e => update("transfer_announce_message", e.target.value)} />
          <p className="text-xs text-slate-500">Enable Transfer Call tool + DID under Tools for yes → live agent.</p>
        </div>
      </Card>
      <div className="grid grid-cols-2 gap-4">
        <Card>
          <RangeInput label="Silence Timeout (seconds)" min={0.5} max={10} step={0.5} value={settings.silence_timeout}
            onChange={v => update("silence_timeout", v)} suffix="s" />
        </Card>
        <Card>
          <RangeInput label="Response Delay (seconds)" min={0} max={3} step={0.1} value={settings.response_delay}
            onChange={v => update("response_delay", v)} suffix="s" />
        </Card>
      </div>
    </div>
  );
};

// ─── CreditsPanel ─────────────────────────────────────────────────────────────
const CreditsPanel = ({ credits, onChange }) => {
  const update = (key, value) => onChange({ ...credits, [key]: value });
  const getUsageColor = (percent) => {
    if (percent >= 80) return "bg-red-500";
    if (percent > 60) return "bg-yellow-500";
    return "bg-blue-600";
  };

  const usageData = [
    { label: "LLM Tokens Used", value: Number(credits.llm_credit_used || 0), max: Number(credits.llm_credit_limit || 0), unit: "tokens" },
    { label: "STT Minutes", value: Number(credits.stt_credit_used || 0), max: Number(credits.stt_credit_limit || 0), unit: "min" },
    { label: "TTS Minutes", value: Number(credits.tts_credit_used || 0), max: Number(credits.tts_credit_limit || 0), unit: "min" },
  ];

  return (
    <div className="space-y-5">
      <div className="grid grid-cols-2 gap-4">
        <Card>
          <Label>Monthly Credit Limit (USD)</Label>
          <input type="number" value={credits.monthly_limit}
            onChange={e => update("monthly_limit", parseInt(e.target.value))}
            className="w-full bg-white border border-slate-300 rounded-lg px-3.5 py-2.5 text-sm text-slate-900 focus:outline-none focus:border-blue-500 transition-all" />
        </Card>
        <Card>
          <Label>Warning Threshold (%)</Label>
          <RangeInput min={10} max={95} step={5} value={credits.warning_threshold}
            onChange={v => update("warning_threshold", v)} suffix="%" />
        </Card>
      </div>
      <Card>
        <Toggle checked={credits.stop_on_exhausted} onChange={v => update("stop_on_exhausted", v)}
          label="Stop bot when credits are exhausted" />
      </Card>
      <Card>
        <SectionTitle icon={<Icon name="zap" size={15} />}>Current Usage</SectionTitle>
        <div className="space-y-4">
          {usageData.map(item => {
            const percent = item.max > 0 ? Math.min((item.value / item.max) * 100, 100) : 0;
            return (
              <div key={item.label}>
                <div className="flex justify-between items-center mb-1.5">
                  <span className="text-sm text-slate-600">{item.label}</span>
                  <span className="text-xs text-slate-600 font-mono">{item.value.toLocaleString()} / {item.max.toLocaleString()} {item.unit}</span>
                </div>
                <div className="h-2 bg-slate-100 rounded-full overflow-hidden">
                  <div className={`h-full ${getUsageColor(percent)} rounded-full transition-all`} style={{ width: `${percent}%` }} />
                </div>
              </div>
            );
          })}
        </div>
      </Card>
    </div>
  );
};

// ─── BotTester ────────────────────────────────────────────────────────────────
const BotTester = ({ botName }) => {
  const [messages, setMessages] = useState(MOCK_TRANSCRIPT);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [stats, setStats] = useState({ latency: 0, tokens: 0 });
  const bottomRef = useRef();

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  const sendMessage = async () => {
    if (!input.trim()) return;
    const userMsg = { role: "user", text: input };
    setMessages(m => [...m, userMsg]);
    setInput("");
    setLoading(true);
    await new Promise(r => setTimeout(r, 1200 + Math.random() * 800));
    const latency = Math.floor(800 + Math.random() * 600);
    const tokens = Math.floor(40 + Math.random() * 120);
    setStats({ latency, tokens });
    setMessages(m => [...m, { role: "bot", text: "Thank you for your message. I'm processing your request and will provide the best assistance possible for your query." }]);
    setLoading(false);
  };

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <span className="w-2 h-2 bg-blue-500 rounded-full animate-pulse" />
          <span className="text-sm text-slate-600">Testing: <span className="text-slate-800 font-medium">{botName || "Bot"}</span></span>
        </div>
        {stats.latency > 0 && (
          <div className="flex items-center gap-4 text-xs text-slate-500">
            <span className="flex items-center gap-1"><Icon name="zap" size={11} className="text-blue-600" />{stats.latency}ms</span>
            <span className="flex items-center gap-1"><Icon name="cpu" size={11} className="text-blue-600" />{stats.tokens} tokens</span>
          </div>
        )}
      </div>

      <Card>
        <div className="h-80 overflow-y-auto space-y-3 mb-4 pr-1" style={{ scrollbarWidth: "thin" }}>
          {messages.map((msg, i) => (
            <div key={i} className={`flex ${msg.role === "user" ? "justify-end" : "justify-start"}`}>
              <div className={`max-w-[80%] rounded-2xl px-4 py-2.5 text-sm ${
                msg.role === "user"
                  ? "bg-blue-100 text-blue-900 rounded-br-sm border border-blue-200"
                  : "bg-slate-100 text-slate-800 rounded-bl-sm border border-slate-300"
              }`}>
                {msg.text}
              </div>
            </div>
          ))}
          {loading && (
            <div className="flex justify-start">
              <div className="bg-slate-100 border border-slate-300 rounded-2xl rounded-bl-sm px-4 py-3 flex items-center gap-1.5">
                {[0, 0.15, 0.3].map((d, i) => (
                  <span key={i} className="w-1.5 h-1.5 bg-blue-500 rounded-full animate-bounce" style={{ animationDelay: `${d}s` }} />
                ))}
              </div>
            </div>
          )}
          <div ref={bottomRef} />
        </div>
        <div className="flex gap-2">
          <input value={input} onChange={e => setInput(e.target.value)}
            onKeyDown={e => e.key === "Enter" && sendMessage()}
            placeholder="Type a test message..."
            className="flex-1 bg-white border border-slate-300 rounded-lg px-3.5 py-2.5 text-sm text-slate-900 placeholder-slate-400 focus:outline-none focus:border-blue-500 transition-all" />
          <button onClick={sendMessage} disabled={loading || !input.trim()}
            className="px-4 py-2.5 bg-blue-600 hover:bg-blue-700 disabled:opacity-40 rounded-lg text-slate-900 font-semibold text-sm flex items-center gap-2 transition-all">
            <Icon name="send" size={14} />
            Send
          </button>
        </div>
      </Card>
    </div>
  );
};

const VoiceBotTestModal = ({ bot, onClose }) => {
  const [session, setSession] = useState(null);
  const [sessionError, setSessionError] = useState("");
  const [loadingSession, setLoadingSession] = useState(true);
  const [connecting, setConnecting] = useState(false);
  const [connected, setConnected] = useState(false);
  const [micEnabled, setMicEnabled] = useState(true);
  const [manualWsUrl, setManualWsUrl] = useState("");
  const [manualToken, setManualToken] = useState("");
  const [useManualSession, setUseManualSession] = useState(false);
  const roomRef = useRef(null);
  const localTrackRef = useRef(null);
  const audioElRef = useRef(null);

  const botId = bot?.bot_id || bot?.id;
  const isSecureContext =
    typeof window !== "undefined" &&
    (window.isSecureContext || window.location.hostname === "localhost" || window.location.hostname === "127.0.0.1");
  const canUseMic =
    typeof window !== "undefined" &&
    typeof navigator !== "undefined" &&
    !!navigator.mediaDevices &&
    typeof navigator.mediaDevices.getUserMedia === "function";

  const loadSession = async () => {
    if (!botId) {
      setSessionError("Bot ID is missing.");
      setLoadingSession(false);
      return;
    }
    setLoadingSession(true);
    setSessionError("");
    try {
      const data = await createVoiceTestSession(botId);
      setSession(data);
      if (data?.ws_url) setManualWsUrl(data.ws_url);
      if (data?.token) setManualToken(data.token);
    } catch (e) {
      const message = e?.message || "Failed to create voice test session";
      setSession(null);
      setSessionError(message);
      setUseManualSession(true);
      toast.error(message);
    } finally {
      setLoadingSession(false);
    }
  };

  useEffect(() => {
    let cancelled = false;
    (async () => {
      if (cancelled) return;
      await loadSession();
    })();
    return () => { cancelled = true; };
  }, [botId]);

  const activeSession =
    useManualSession && manualWsUrl.trim() && manualToken.trim()
      ? { ws_url: manualWsUrl.trim(), token: manualToken.trim(), room_name: session?.room_name }
      : session;

  const connectBlockedReason = loadingSession
    ? "Creating session..."
    : !activeSession?.token
      ? sessionError || "No session token — retry or paste from Postman below."
      : !isSecureContext
        ? "Mic needs HTTPS or localhost (see note below). Connect may still work for audio playback."
        : !canUseMic
          ? "Browser mic API unavailable — allow permissions or use Chrome."
          : "";

  const canConnect = Boolean(activeSession?.token) && !loadingSession && !connecting;

  const cleanup = async () => {
    try {
      if (localTrackRef.current) {
        try { localTrackRef.current.stop(); } catch {}
        localTrackRef.current = null;
      }
      if (roomRef.current) {
        try { roomRef.current.disconnect(); } catch {}
        roomRef.current = null;
      }
    } finally {
      setConnected(false);
      setConnecting(false);
      setMicEnabled(true);
    }
  };

  useEffect(() => () => { cleanup(); }, []);

  const handleConnect = async () => {
    if (!activeSession?.ws_url || !activeSession?.token || connecting || connected) return;
    setConnecting(true);
    try {
      const room = new Room({ autoSubscribe: true });
      await room.connect(activeSession.ws_url, activeSession.token);
      roomRef.current = room;

	      room.on(RoomEvent.TrackSubscribed, (track) => {
	        try {
	          if (track?.kind === "audio" && audioElRef.current) {
	            track.attach(audioElRef.current);
	            const el = audioElRef.current;
	            if (el && typeof el.play === "function") {
	              Promise.resolve(el.play()).catch(() => {});
	            }
	          }
	        } catch {}
	      });

      room.on(RoomEvent.Disconnected, () => {
        cleanup();
      });

      if (canUseMic && isSecureContext) {
        const localTrack = await createLocalAudioTrack({
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        });
        localTrackRef.current = localTrack;
        await room.localParticipant.publishTrack(localTrack);
      } else {
        toast.error(
          "Joined room but mic is blocked on HTTP IP. Use http://localhost:5173 (SSH tunnel) to speak."
        );
      }

      setConnected(true);
    } catch (e) {
      toast.error(e?.message || "Failed to connect to voice test room");
      await cleanup();
    } finally {
      setConnecting(false);
    }
  };

  const handleDisconnect = async () => {
    await cleanup();
  };

  const setMic = async (enabled) => {
    setMicEnabled(enabled);
    const track = localTrackRef.current;
    if (!track) return;
    try {
      if (enabled && track.unmute) await track.unmute();
      else if (!enabled && track.mute) await track.mute();
      else if (track.setMuted) track.setMuted(!enabled);
      else if (track.mediaStreamTrack) track.mediaStreamTrack.enabled = enabled;
    } catch {}
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center">
      <div className="absolute inset-0 bg-slate-900/40 backdrop-blur-sm" onClick={() => { cleanup(); onClose(); }} />
      <div className="relative w-full max-w-3xl rounded-2xl border border-slate-200 bg-white p-5 shadow-2xl">
        <div className="mb-4 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="relative flex h-10 w-10 items-center justify-center">
              <span className={`absolute inline-flex h-10 w-10 rounded-full ${connected ? "bg-blue-300/60 animate-ping" : "bg-slate-200"}`} />
              <span className={`relative inline-flex h-8 w-8 rounded-full ${connected ? "bg-blue-600" : "bg-slate-300"}`} />
            </div>
            <div>
              <h3 className="text-base font-bold text-slate-900">Voicebot Testing</h3>
              <p className="text-xs text-slate-500">{bot?.bot_name || "Bot"} • Speak using your mic</p>
            </div>
          </div>
          <button onClick={async () => { await cleanup(); onClose(); }} className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm text-slate-600 hover:bg-slate-100">
            Close
          </button>
        </div>

        <Card className="mb-4">
          <div className="flex items-center justify-between gap-3 flex-wrap">
            <div className="text-sm text-slate-700">
              {loadingSession ? "Preparing voice test session..." : activeSession?.room_name || session?.room_name ? (
                <span>Room: <span className="font-mono text-slate-900">{activeSession?.room_name || session?.room_name}</span></span>
              ) : sessionError ? (
                <span className="text-red-600">{sessionError}</span>
              ) : "Session unavailable"}
            </div>
            <div className="flex items-center gap-2">
              {!connected ? (
                <>
                  <button
                    type="button"
                    onClick={loadSession}
                    disabled={loadingSession}
                    className="px-3 py-2.5 rounded-lg text-sm font-semibold border border-slate-300 text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                  >
                    Retry
                  </button>
                  <button
                    onClick={handleConnect}
                    disabled={!canConnect}
                    title={connectBlockedReason}
                    className="px-4 py-2.5 bg-blue-600 hover:bg-blue-700 disabled:opacity-50 rounded-lg text-white font-semibold text-sm flex items-center gap-2 transition-all"
                  >
                    {connecting ? "Connecting..." : "Connect"}
                  </button>
                </>
              ) : (
                <>
                  <button
                    onClick={() => setMic(!micEnabled)}
                    className={`px-3 py-2.5 rounded-lg text-sm font-semibold border transition-all flex items-center gap-2 ${
                      micEnabled ? "bg-white border-slate-300 text-slate-700 hover:bg-slate-50" : "bg-blue-50 border-blue-200 text-blue-700 hover:bg-blue-100"
                    }`}
                  >
                    <Icon name="mic" size={14} />
                    {micEnabled ? "Mute Mic" : "Unmute Mic"}
                  </button>
                  <button
                    onClick={handleDisconnect}
                    className="px-3 py-2.5 rounded-lg text-sm font-semibold border border-slate-300 text-slate-700 hover:bg-slate-50 transition-all"
                  >
                    Disconnect
                  </button>
                </>
              )}
            </div>
          </div>

          {session?.configs && (
            <div className="mt-3 grid grid-cols-3 gap-3 text-xs text-slate-600">
              <div className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2">
                <div className="font-semibold text-slate-700">LLM</div>
                <div className="font-mono">{session.configs.llm?.provider || "-"} / {session.configs.llm?.model || "-"}</div>
              </div>
              <div className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2">
                <div className="font-semibold text-slate-700">STT</div>
                <div className="font-mono">{session.configs.stt?.provider || "-"} / {session.configs.stt?.model || "-"}</div>
              </div>
              <div className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2">
                <div className="font-semibold text-slate-700">TTS</div>
                <div className="font-mono">{session.configs.tts?.provider || "-"} / {session.configs.tts?.voice || "-"}</div>
              </div>
            </div>
          )}

          {connectBlockedReason && !connected && (
            <div className="mt-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
              {connectBlockedReason}
              {!isSecureContext && (
                <div className="mt-1 text-amber-800">
                  Tip: from your laptop run{" "}
                  <code className="font-mono">ssh -L 5173:localhost:5173 user@localhost</code>
                  {" "}then open <strong>http://localhost:5173</strong>
                </div>
              )}
            </div>
          )}

          <div className="mt-3 rounded-lg border border-slate-200 bg-white px-3 py-3 space-y-2">
            <label className="flex items-center gap-2 text-xs font-semibold text-slate-700">
              <input
                type="checkbox"
                checked={useManualSession}
                onChange={(e) => setUseManualSession(e.target.checked)}
              />
              Paste session from Postman (ws_url + token)
            </label>
            {useManualSession && (
              <>
                <input
                  type="text"
                  value={manualWsUrl}
                  onChange={(e) => setManualWsUrl(e.target.value)}
                  placeholder="ws://localhost:7880"
                  className="w-full rounded-lg border border-slate-200 px-3 py-2 text-xs font-mono"
                />
                <textarea
                  value={manualToken}
                  onChange={(e) => setManualToken(e.target.value)}
                  placeholder="Paste token from Postman response"
                  rows={3}
                  className="w-full rounded-lg border border-slate-200 px-3 py-2 text-xs font-mono"
                />
              </>
            )}
          </div>
        </Card>

        <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
          <div className="flex items-start justify-between gap-4 flex-wrap">
            <div className="text-sm text-slate-700">
              <div className="font-semibold text-slate-800 mb-1">How to test</div>
              <div className="text-slate-600">1. Click Connect</div>
              <div className="text-slate-600">2. Speak normally into your microphone</div>
              <div className="text-slate-600">3. You will hear the bot response in this modal</div>
            </div>
            <div className="min-w-[240px]">
              <audio ref={audioElRef} autoPlay playsInline className="w-full" />
              <div className="mt-2 text-xs text-slate-500">
                {!isSecureContext
                  ? "Mic is blocked on http://IP — use http://localhost:5173 (SSH tunnel) or HTTPS."
                  : !canUseMic
                    ? "Allow microphone permission in your browser."
                    : "If you cannot hear audio, check browser autoplay and mic permissions."}
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};

// ─── BotForm ──────────────────────────────────────────────────────────────────
const TABS = [
  { id: "basic", label: "Basic Settings", icon: "settings" },
  { id: "models", label: "AI Models", icon: "cpu" },
  { id: "prompt", label: "Prompt Builder", icon: "book" },
  { id: "tools", label: "Tools", icon: "zap" },
  { id: "rules", label: "Rules", icon: "settings" },
  { id: "rag", label: "RAG Documents", icon: "file" },
  { id: "voice", label: "Voice Settings", icon: "volume" },
  { id: "credits", label: "Credits", icon: "credit" },
  { id: "website", label: "Website Key", icon: "copy" },
];

const BotForm = ({ bot, campaigns, onBack, onSave, onUploadDocuments, onDeleteDocuments }) => {
  const [activeTab, setActiveTab] = useState("basic");
  const [config, setConfig] = useState(bot ? mapBotToConfig(bot) : { ...DEFAULT_BOT_CONFIG });
  const [toolCatalog, setToolCatalog] = useState(FALLBACK_TOOL_CATALOG);
  const [validationPresets, setValidationPresets] = useState(FALLBACK_VALIDATION_PRESETS);
  const [promptTemplates, setPromptTemplates] = useState([]);
  const [voiceCatalog, setVoiceCatalog] = useState(FALLBACK_VOICE_CATALOG);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    const loadBuilderData = async () => {
      try {
        const [catalogData, templates, voices] = await Promise.all([
          getToolCatalog(),
          getPromptTemplates("voice"),
          getVoiceCatalog(),
        ]);
        if (catalogData?.tools?.length) setToolCatalog(catalogData.tools);
        if (catalogData?.validationPresets?.length) setValidationPresets(catalogData.validationPresets);
        if (templates?.length) setPromptTemplates(templates);
        if (voices?.voices?.length) {
          setVoiceCatalog({ stt: voices.stt || FALLBACK_VOICE_CATALOG.stt, voices: voices.voices });
        }
      } catch {
        // Fallback constants are already loaded
      }
    };
    loadBuilderData();
  }, []);
  const hasCreditExceeded = (creditConfig) => {
    const checks = [
      [creditConfig?.llm_credit_used, creditConfig?.llm_credit_limit],
      [creditConfig?.stt_credit_used, creditConfig?.stt_credit_limit],
      [creditConfig?.tts_credit_used, creditConfig?.tts_credit_limit],
    ];
    return checks.some(([used, limit]) => Number(limit || 0) > 0 && (Number(used || 0) / Number(limit || 1)) * 100 >= 100);
  };

  const creditExceeded = hasCreditExceeded(config.credits);

  const handleSave = async () => {
    setSaving(true);
    await new Promise(r => setTimeout(r, 900));
    setSaving(false);
    setSaved(true);
    const payloadConfig = creditExceeded ? { ...config, status: "active" } : config;
    onSave(payloadConfig, voiceCatalog);
    setTimeout(() => setSaved(false), 2000);
  };

  const update = (key, value) => setConfig(c => ({ ...c, [key]: value }));

  const handleUploadDocuments = async (files) => {
    const botId = bot?.bot_id || bot?.id;
    if (!botId) {
      toast.error("Save the bot before uploading documents");
      return null;
    }
    if (!onUploadDocuments) return null;
    const updated = await onUploadDocuments(botId, files);
    if (updated?.rag_documents) {
      setConfig((prev) => ({
        ...prev,
        rag: { ...prev.rag, documents: mapRagDocuments(updated.rag_documents) },
      }));
    }
    return updated;
  };

  const applyKnowledgeBot = (updated) => {
    if (!updated) return;
    setConfig((prev) => ({
      ...prev,
      websites: updated.website_sources || [],
      rag: {
        ...prev.rag,
        documents: updated.rag_documents ? mapRagDocuments(updated.rag_documents) : prev.rag.documents,
      },
    }));
  };

  const handleDeleteDocument = async (doc) => {
    const botId = bot?.bot_id || bot?.id;
    if (!botId) {
      toast.error("Save the bot before removing documents");
      return null;
    }
    if (!onDeleteDocuments) return null;
    const storedName = doc?.stored || doc?.name;
    if (!storedName) return null;
    const updated = await onDeleteDocuments(botId, [storedName]);
    if (updated?.rag_documents) {
      setConfig((prev) => ({
        ...prev,
        rag: { ...prev.rag, documents: mapRagDocuments(updated.rag_documents) },
      }));
    }
    return updated;
  };

  const handleStatusToggle = (isEnabled) => {
    if (!isEnabled && creditExceeded) {
      toast.error("Limit exceeded ,Please contact convox team");
      setConfig((prev) => ({ ...prev, status: "active" }));
      return;
    }
    update("status", isEnabled ? "active" : "disabled");
  };

  useEffect(() => {
    const botId = bot?.bot_id || bot?.id;
    if (!botId) return undefined;

    let cancelled = false;
    const syncUsage = async () => {
      try {
        const usage = await getBotUsage(botId);
        if (!usage || cancelled) return;
        setConfig((prev) => ({
          ...prev,
          credits: {
            ...prev.credits,
            llm_credit_used: usage.llm?.used ?? prev.credits.llm_credit_used,
            llm_credit_limit: usage.llm?.limit ?? prev.credits.llm_credit_limit,
            stt_credit_used: usage.stt?.used ?? prev.credits.stt_credit_used,
            stt_credit_limit: usage.stt?.limit ?? prev.credits.stt_credit_limit,
            tts_credit_used: usage.tts?.used ?? prev.credits.tts_credit_used,
            tts_credit_limit: usage.tts?.limit ?? prev.credits.tts_credit_limit,
          },
        }));
      } catch {
        // Keep current values; polling failures should not block editing.
      }
    };

    syncUsage();
    const intervalId = setInterval(syncUsage, 10000);
    return () => {
      cancelled = true;
      clearInterval(intervalId);
    };
  }, [bot?.bot_id, bot?.id]);

  return (
    <div className="h-full flex flex-col">
      {/* Header */}
      <div className="flex items-center justify-between px-6 py-4 border-b border-slate-200 shrink-0">
        <div className="flex items-center gap-3">
          <button onClick={onBack} className="p-2 text-slate-500 hover:text-slate-800 hover:bg-slate-100 rounded-lg transition-all">
            <Icon name="back" size={18} />
          </button>
          <div>
            <h2 className="text-lg font-bold text-slate-900">{bot ? `${bot.bot_name}` : "Create New Bot"}</h2>
            {/* <p className="text-xs text-slate-500 mt-0.5">{bot ? `Name: ${bot.bot_name || bot.id}` : "Configure your AI voice bot"}</p> */}
          </div>
        </div>
        <div className="flex items-center gap-3">
          <button onClick={onBack} className="px-4 py-2 text-sm text-slate-600 hover:text-slate-800 border border-slate-300 rounded-lg transition-all">Cancel</button>
          <button onClick={handleSave} disabled={saving}
            className="px-5 py-2 bg-blue-600 hover:bg-blue-700 disabled:opacity-70 text-white font-semibold text-sm rounded-lg flex items-center gap-2 transition-all shadow-lg shadow-blue-200">
            {saving ? <Icon name="loader" size={15} /> : saved ? <Icon name="check" size={15} /> : <Icon name="save" size={15} />}
            {saving ? "Saving..." : saved ? "Saved!" : "Save Bot"}
          </button>
        </div>
      </div>

      {/* Tabs */}
      <div className="flex gap-1 px-6 pt-4 pb-0 border-b border-slate-200 overflow-x-auto shrink-0">
        {TABS.map(tab => (
          <button key={tab.id} onClick={() => setActiveTab(tab.id)}
            className={`flex items-center gap-2 px-4 py-2.5 text-sm font-medium rounded-t-lg transition-all whitespace-nowrap border-b-2 -mb-px ${
              activeTab === tab.id
                ? "text-blue-600 border-blue-500 bg-blue-50"
                : "text-slate-500 border-transparent hover:text-slate-700 hover:bg-slate-100"
            }`}>
            <Icon name={tab.icon} size={13} />
            {tab.label}
          </button>
        ))}
      </div>

      {/* Tab Content */}
      <div className="flex-1 overflow-y-auto p-6">
        {activeTab === "basic" && (
          <div className="max-w-8xl space-y-4">
            <Card>
              <SectionTitle icon={<Icon name="bot" size={15} />}>Bot Identity</SectionTitle>
              <div className="space-y-4">
                <Input label="Bot Name" required value={config.bot_name} onChange={e => update("bot_name", e.target.value)} placeholder="e.g. Health Insurance Bot" />
                <Select label="Campaign" required value={config.campaign_id} onChange={e => update("campaign_id", e.target.value)}
                  options={[{ value: "", label: "Select campaign..." }, ...(campaigns || []).map(c => ({ value: c.campaign_id, label: c.campaign_name || c.name || c.campaign_id }))]} />
                <div className="grid grid-cols-2 gap-4">
                  <Select label="Language" value={config.language} onChange={e => update("language", e.target.value)} options={LANGUAGES} />
                  <Select label="Call Type" value={config.call_type} onChange={e => update("call_type", e.target.value)}
                    options={[{ value: "inbound", label: "Inbound" }, { value: "outbound", label: "Outbound" }]} />
                </div>
                <div className="flex items-center justify-between bg-slate-100 rounded-lg px-4 py-3">
                  <div>
                    <p className="text-sm font-medium text-slate-700">Bot Status</p>
                    <p className="text-xs text-slate-500 mt-0.5">Enable or disable this bot</p>
                  </div>
                  <Toggle checked={creditExceeded || config.status === "active"} onChange={handleStatusToggle} />
                </div>
              </div>
            </Card>
          </div>
        )}
        {activeTab === "models" && (
          <ModelSelector config={config} onChange={setConfig} voiceCatalog={voiceCatalog} />
        )}
        {activeTab === "prompt" && (
          <PromptEditor
            prompt={config.prompt}
            onChange={v => update("prompt", v)}
            templates={promptTemplates}
            config={config}
            onConfigChange={setConfig}
            voiceCatalog={voiceCatalog}
          />
        )}
        {activeTab === "tools" && (
          <ToolsPanel
            tools={config.tools}
            catalog={toolCatalog}
            onChange={(next) => setConfig((c) => ({ ...c, tools: typeof next === "function" ? next(c.tools) : next }))}
          />
        )}
        {activeTab === "rules" && (
          <RulesPanel
            validations={config.validations}
            presets={validationPresets}
            onChange={(next) => setConfig((c) => ({ ...c, validations: typeof next === "function" ? next(c.validations) : next }))}
          />
        )}
        {activeTab === "rag" && (
          <div className="space-y-5">
            <WebsiteSourcesPanel
              botId={bot?.bot_id || bot?.id}
              websites={config.websites || []}
              onUpdated={applyKnowledgeBot}
            />
            <RAGUploader
              rag={config.rag}
              onChange={v => update("rag", v)}
              onUploadDocuments={handleUploadDocuments}
              onDeleteDocument={handleDeleteDocument}
            />
          </div>
        )}
        {activeTab === "voice" && <VoiceSettingsPanel settings={config.voice_settings} onChange={v => update("voice_settings", v)} />}
        {activeTab === "credits" && <CreditsPanel credits={config.credits} onChange={v => update("credits", v)} />}
        {activeTab === "website" && <WebsiteEmbedKeysPanel bot={bot} />}
      </div>
    </div>
  );
};

// ─── BotTable ─────────────────────────────────────────────────────────────────
const BotTable = ({ bots, campaignsById, onEdit, onClone, onDelete, onTest }) => {
  const findProviderByModel = (providerMap, modelName) => {
    if (!modelName) return "-";
    const match = Object.entries(providerMap).find(([, models]) => (models || []).includes(modelName));
    return match?.[0] || "-";
  };

  const getLlmInfo = (bot) => {
    const model = bot.models?.llm || "-";
    const provider = bot.provider || findProviderByModel(LLM_PROVIDERS, model);
    return { provider, model };
  };

  const getSttInfo = (bot) => {
    const provider = bot.models?.stt_provider || FALLBACK_VOICE_CATALOG.stt.provider || "-";
    const language = bot.models?.language || FALLBACK_VOICE_CATALOG.stt.language || "-";
    return { provider, model: language };
  };

  const getTtsInfo = (bot) => {
    const voiceId = bot.models?.voice_id || bot.voice_settings?.voice_id;
    const catalogVoice = FALLBACK_VOICE_CATALOG.voices.find((v) => v.id === voiceId);
    const label = catalogVoice?.label || bot.models?.voice || bot.models?.tts || "-";
    return { provider: label, model: voiceId || "-" };
  };

  if (!bots.length) {
    return (
      <div className="py-20 text-center">
        <Icon name="bot" size={40} className="mx-auto mb-4 text-slate-400" />
        <p className="text-slate-500 font-medium">No bots found</p>
        <p className="text-slate-400 text-sm mt-1">Try adjusting your search or create a new bot</p>
      </div>
    );
  }

  return (
    <div className="overflow-x-auto">
      <table className="w-full text-[11px]">
        <thead>
          <tr className="border-b border-slate-200">
            {["Bot Name", "Campaign", "LLM", "STT", "TTS", "Status", "Created", "Testing", "Actions"].map(h => (
              <th key={h} className="px-3 py-2 text-left text-[10px] font-semibold text-slate-500 uppercase tracking-wider">{h}</th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-200">
          {bots.map(bot => (
            <tr key={bot.bot_id || bot.id} className="text-[11px] leading-snug hover:bg-slate-100 group transition-colors">
              <td className="px-3 py-1">
                <div className="flex items-center gap-2.5">
                  <div className="w-8 h-8 bg-gradient-to-br from-blue-500/20 to-blue-500/20 border border-slate-300 rounded-lg flex items-center justify-center shrink-0">
                    <Icon name="bot" size={14} className="text-blue-600" />
                  </div>
                  <span className="font-medium text-slate-800">{bot.bot_name || "Unnamed Bot"}</span>
                </div>
              </td>
              <td className="px-3 py-1 text-slate-600">{campaignsById[bot.campaign_id] || bot.campaign_id || "-"}</td>
              <td className="px-3 py-1">
                <div className="text-[11px]">
                  <div className="font-semibold text-slate-700">{getLlmInfo(bot).provider}</div>
                  <div className="text-slate-500">{getLlmInfo(bot).model}</div>
                </div>
              </td>
              <td className="px-3 py-1">
                <div className="text-[11px]">
                  <div className="font-semibold text-slate-700">{getSttInfo(bot).provider}</div>
                  <div className="text-slate-500">{getSttInfo(bot).model}</div>
                </div>
              </td>
              <td className="px-3 py-1">
                <div className="text-[11px]">
                  <div className="font-semibold text-slate-700">{getTtsInfo(bot).provider}</div>
                  <div className="text-slate-500">{getTtsInfo(bot).model}</div>
                </div>
              </td>
              <td className="px-3 py-1"><Badge status={bot.status} /></td>
              <td className="px-3 py-1 text-slate-500 font-mono text-[11px]">{bot.created_at ? formatDate(bot.created_at, 'yyyy-MM-dd') : "-"}</td>
              <td className="px-3 py-1">
                <button
                  type="button"
                  onClick={() => onTest(bot)}
                  className="inline-flex items-center justify-center rounded-lg border border-blue-200 bg-blue-50 p-1.5 text-blue-600 transition hover:bg-blue-100 hover:text-blue-700"
                  title="Test Bot"
                >
                  <Icon name="play" size={14} />
                </button>
              </td>
              <td className="px-3 py-1">
                <div className="flex items-center gap-1 transition-opacity">
                  <button onClick={() => onEdit(bot)} className="p-1.5 text-slate-500 hover:text-blue-600 hover:bg-blue-50 rounded-lg transition-all" title="Edit">
                    <Icon name="edit" size={14} />
                  </button>
                  <button onClick={() => onClone(bot)} className="p-1.5 text-slate-500 hover:text-slate-800 hover:bg-slate-200 rounded-lg transition-all" title="Clone">
                    <Icon name="copy" size={14} />
                  </button>
                  <button onClick={() => onDelete(bot)} className="p-1.5 text-slate-500 hover:text-blue-600 hover:bg-blue-50 rounded-lg transition-all" title="Delete">
                    <Icon name="trash" size={14} />
                  </button>
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
};

// ─── Delete Dialog ────────────────────────────────────────────────────────────
const DeleteDialog = ({ onConfirm, onCancel }) => (
  <div className="fixed inset-0 z-50 flex items-center justify-center">
    <div className="absolute inset-0 bg-slate-900/40 backdrop-blur-sm" onClick={onCancel} />
    <div className="relative bg-white border border-slate-200 rounded-xl p-6 w-80 shadow-2xl">
      <div className="w-12 h-12 bg-blue-50 border border-blue-200 rounded-xl flex items-center justify-center mb-4 mx-auto">
        <Icon name="trash" size={20} className="text-blue-600" />
      </div>
      <h3 className="text-base font-bold text-slate-900 text-center mb-1">Delete Bot</h3>
      <p className="text-sm text-slate-500 text-center mb-5">This action cannot be undone. The bot will be permanently removed.</p>
      <div className="flex gap-3">
        <button onClick={onCancel} className="flex-1 px-4 py-2.5 border border-slate-300 text-slate-600 hover:text-slate-800 rounded-lg text-sm transition-all">Cancel</button>
        <button onClick={onConfirm} className="flex-1 px-4 py-2.5 border border-red-200 bg-red-100 text-red-700 hover:bg-red-300 rounded-lg text-sm font-semibold transition-all">Delete</button>
      </div>
    </div>
  </div>
);

// ─── Bot List Page ────────────────────────────────────────────────────────────
const BotListPage = ({ bots, campaigns, onCreateBot, onEditBot, onCloneBot, onDeleteBot, onTestBot }) => {
  const [search, setSearch] = useState("");
  const [filterCampaign, setFilterCampaign] = useState("");
  const [filterProvider, setFilterProvider] = useState("");
  const [deleteBot, setDeleteBot] = useState(null);

  const campaignsById = (campaigns || []).reduce((acc, camp) => {
    acc[camp.campaign_id] = camp.campaign_name || camp.name || camp.campaign_id;
    return acc;
  }, {});

  const providers = [...new Set(bots.map(b => b.models?.llm || b.llm?.provider).filter(Boolean))];

  const filtered = bots.filter(b => {
    const matchSearch = (b.bot_name || "").toLowerCase().includes(search.toLowerCase());
    const matchCampaign =
      !filterCampaign || String(b.campaign_id ?? "") === String(filterCampaign);
    const matchProvider = !filterProvider || (b.models?.llm || b.llm?.provider) === filterProvider;
    return matchSearch && matchCampaign && matchProvider;
  });

  const handleDelete = async () => {
    if (!deleteBot) return;
    await onDeleteBot(deleteBot);
    setDeleteBot(null);
  };

  return (
    <div className="p-6 space-y-5">
      {/* Stats */}
      <div className="grid grid-cols-4 gap-4">
        {[
          { label: "Total Bots", value: bots.length, color: "text-blue-600" },
          { label: "Active", value: bots.filter(b => b.status === "active").length, color: "text-blue-600" },
          { label: "Disabled", value: bots.filter(b => b.status === "disabled").length, color: "text-slate-600" },
          { label: "Campaigns", value: new Set(bots.map(b => b.campaign_id)).size, color: "text-blue-600" },
        ].map(s => (
          <div key={s.label} className="bg-white border border-slate-200 rounded-xl p-4">
            <p className="text-xs text-slate-500 uppercase tracking-wider font-semibold">{s.label}</p>
            <p className={`text-2xl font-bold mt-1 ${s.color}`}>{s.value}</p>
          </div>
        ))}
      </div>

      {/* Filters + Create */}
      <div className="flex items-center gap-3 flex-wrap">
        <div className="relative flex-1 min-w-56">
          <Icon name="search" size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" />
          <input value={search} onChange={e => setSearch(e.target.value)} placeholder="Search bots..."
            className="w-full bg-white border border-slate-200 rounded-lg pl-9 pr-4 py-1.5 text-xs text-slate-800 placeholder-slate-400 focus:outline-none focus:border-blue-500 transition-all" />
        </div>
        <div className="relative">
          <Icon name="filter" size={13} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" />
          <select value={filterCampaign} onChange={e => setFilterCampaign(e.target.value)}
            className="bg-white border border-slate-200 rounded-lg pl-8 pr-8 py-1.5 text-xs text-slate-600 focus:outline-none focus:border-blue-500 transition-all appearance-none cursor-pointer">
            <option value="">All Campaigns</option>
            {(campaigns || []).map(c => (
              <option key={c.campaign_id} value={c.campaign_id}>
                {c.campaign_name || c.name || c.campaign_id}
              </option>
            ))}
          </select>
        </div>
        <div className="relative">
          <select value={filterProvider} onChange={e => setFilterProvider(e.target.value)}
            className="bg-white border border-slate-200 rounded-lg px-3 py-1.5 text-xs text-slate-600 focus:outline-none focus:border-blue-500 transition-all appearance-none cursor-pointer">
            <option value="">All LLM Providers</option>
            {providers.map(p => <option key={p} value={p}>{p}</option>)}
          </select>
        </div>
        <button onClick={onCreateBot}
          className="app-btn-primary ml-auto flex items-center gap-2 font-semibold">
          <Icon name="plus" size={15} />
          Create Bot
        </button>
      </div>

      {/* Table */}
      <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
        <BotTable
          bots={filtered}
          campaignsById={campaignsById}
          onEdit={onEditBot}
          onClone={onCloneBot}
          onDelete={setDeleteBot}
          onTest={onTestBot}
        />
      </div>

      {deleteBot && <DeleteDialog onConfirm={handleDelete} onCancel={() => setDeleteBot(null)} />}
    </div>
  );
};

const resolveVoiceSelection = (config, catalog = FALLBACK_VOICE_CATALOG) => {
  const voices = catalog?.voices?.length ? catalog.voices : FALLBACK_VOICE_CATALOG.voices;
  const voiceId = config?.tts?.voice_id;
  const match = findVoiceById(voices, voiceId);
  if (match) return match;
  if (!voiceId) return voices[0] || null;
  return null;
};

// ─── Root App ─────────────────────────────────────────────────────────────────
export default function BotManagementApp() {
  const [page, setPage] = useState("list"); // "list" | "form"
  const [editingBot, setEditingBot] = useState(null);
  const [testingBot, setTestingBot] = useState(null);
  const [bots, setBots] = useState([]);
  const [campaigns, setCampaigns] = useState([]);

  const handleCreateBot = () => { setEditingBot(null); setPage("form"); };
  const handleEditBot = (bot) => { setEditingBot(bot); setPage("form"); };
  const handleBack = () => { setEditingBot(null); setPage("list"); };

  useEffect(() => {
    const loadData = async () => {
      try {
        const [botsData, campaignsData] = await Promise.all([getBots(), getAllCampaigns()]);
        setBots(botsData || []);
        setCampaigns(campaignsData?.campaigns || campaignsData?.active_campaigns || []);
      } catch {
        toast.error("Failed to load bot management data");
      }
    };
    loadData();
  }, []);

  const toPayload = (config, catalog = FALLBACK_VOICE_CATALOG) => {
    const selectedVoice = resolveVoiceSelection(config, catalog);
    const voiceId = config?.tts?.voice_id || selectedVoice?.id || selectedVoice?.voice_id;
    const ttsProvider =
      selectedVoice?.tts_provider
      || selectedVoice?.provider_name
      || config?.tts?.tts_provider
      || "azure";
    const ttsVoice =
      selectedVoice?.tts_voice
      || selectedVoice?.voice_name
      || config?.tts?.voice;
    const sarvamEnabled = String(ttsProvider).toLowerCase() === "sarvam";
    return {
    bot_name: config.bot_name || `bot-${Date.now()}`,
    // Empty campaign is allowed; never send "" (API rejects int('')).
    campaign_id: config.campaign_id ? Number(config.campaign_id) || config.campaign_id : null,
    status: config.status || "draft",
    provider: (config.llm?.provider || "openai").toLowerCase(),
    models: {
      llm_provider: toStoredProvider(config.llm?.provider),
      llm: config.llm?.model,
      voice_id: voiceId,
      tts_provider: ttsProvider,
      tts: ttsVoice,
      voice: ttsVoice,
      language: selectedVoice?.language || config.stt?.language,
      sarvam_enabled: sarvamEnabled ? "Y" : "N",
    },
    voice_settings: {
      greeting_message: config.voice_settings?.greeting,
      out_of_scope_response: config.voice_settings?.out_of_scope_response,
      hangup_confirm_message: config.voice_settings?.hangup_confirm_message || "",
      max_call_duration_seconds: Number(config.voice_settings?.max_call_duration_seconds ?? 0),
      max_call_duration_message: config.voice_settings?.max_call_duration_message || "",
      offer_human_on_out_of_scope: !!config.voice_settings?.offer_human_on_out_of_scope,
      human_transfer_offer_message: config.voice_settings?.human_transfer_offer_message || "",
      transfer_announce_message: config.voice_settings?.transfer_announce_message || "",
      interrupt_sensitivity: config.voice_settings?.interrupt_sensitivity,
      silence_timeout_seconds: Number(config.voice_settings?.silence_timeout ?? 0),
      response_delay_seconds: Number(config.voice_settings?.response_delay ?? 0),
      prompt_variables: config.prompt?.variables || {},
      dynamic_variables: (config.prompt?.dynamic_variables || [])
        .filter((v) => v && String(v.name || "").trim())
        .map((v) => ({
          name: String(v.name).trim(),
          display_name: String(v.display_name || v.name || "").trim(),
          description: String(v.description || "").trim(),
          required: !!v.required,
          ...(v.default_value ? { default_value: String(v.default_value) } : {}),
        })),
      voice_id: voiceId,
      sarvam_enabled: sarvamEnabled ? "Y" : "N",
      voice: ttsVoice,
      language: selectedVoice?.language || config.stt?.language,
    },
    system_prompt: config.prompt?.system_prompt,
    runtime_prompt: config.prompt?.runtime_prompt || "",
    strict_policy: config.prompt?.strict_policy || "",
    prompt_variables: config.prompt?.variables || {},
    dynamic_variables: (config.prompt?.dynamic_variables || [])
      .filter((v) => v && String(v.name || "").trim())
      .map((v) => ({
        name: String(v.name).trim(),
        display_name: String(v.display_name || v.name || "").trim(),
        description: String(v.description || "").trim(),
        required: !!v.required,
        ...(v.default_value ? { default_value: String(v.default_value) } : {}),
      })),
    tools: (config.tools || []).filter((t) => t.enabled !== false),
    validations: (config.validations || []).filter((v) => v.enabled !== false),
    temperature: Number(config.llm?.temperature ?? 0.7),
    max_tokens: Number(config.llm?.max_tokens ?? 500),
    rag_documents: (config.rag?.documents || []).map((doc) => {
      if (typeof doc === "string") return doc;
      return doc.stored || doc.name || doc.original || doc;
    }),
    credits: {
      llm_credit_limit: Number(config.credits?.llm_credit_limit || 0),
      llm_credit_used: Number(config.credits?.llm_credit_used || 0),
      stt_credit_limit: Number(config.credits?.stt_credit_limit || 0),
      stt_credit_used: Number(config.credits?.stt_credit_used || 0),
      tts_credit_limit: Number(config.credits?.tts_credit_limit || 0),
      tts_credit_used: Number(config.credits?.tts_credit_used || 0),
    },
  };
  };

  const handleSave = async (config, voiceCatalog = FALLBACK_VOICE_CATALOG) => {
    try {
      const payload = toPayload(config, voiceCatalog);
      if (editingBot?.bot_id) {
        const updated = await updateBot(editingBot.bot_id, payload);
        setBots((prev) => prev.map((b) => (b.bot_id === editingBot.bot_id ? { ...b, ...updated } : b)));
        toast.success("Bot updated");
      } else {
        const result = await createBot(payload);
        const bot = result?.bot;
        if (!bot?.bot_id) {
          throw new Error("Backend did not return saved bot data");
        }
        setBots((prev) => [bot, ...prev]);
        toast.success("Bot created");
      }
      setEditingBot(null);
      setPage("list");
    } catch (error) {
      toast.error(error?.message || "Failed to save bot");
    }
  };

  const handleUploadDocuments = async (botId, files) => {
    if (!botId) {
      toast.error("Save the bot before uploading documents");
      return null;
    }
    try {
      const updated = await uploadDocuments(botId, files);
      if (updated) {
        setBots((prev) => prev.map((b) => (b.bot_id === updated.bot_id ? { ...b, ...updated } : b)));
        setEditingBot((prev) => (prev && (prev.bot_id === updated.bot_id) ? { ...prev, ...updated } : prev));
        toast.success("Documents uploaded");
      }
      return updated;
    } catch (error) {
      toast.error(error?.message || "Upload failed");
      return null;
    }
  };

  const handleDeleteDocuments = async (botId, documents) => {
    if (!botId) {
      toast.error("Save the bot before removing documents");
      return null;
    }
    try {
      const updated = await removeDocuments(botId, documents);
      if (updated) {
        setBots((prev) => prev.map((b) => (b.bot_id === updated.bot_id ? { ...b, ...updated } : b)));
        setEditingBot((prev) => (prev && (prev.bot_id === updated.bot_id) ? { ...prev, ...updated } : prev));
        toast.success("Document removed");
      }
      return updated;
    } catch (error) {
      toast.error(error?.message || "Remove failed");
      return null;
    }
  };

  const handleDeleteBot = async (bot) => {
    try {
      const botId = bot?.bot_id || bot?.id;
      if (!botId) return;
      await deleteBot(botId);
      setBots((prev) => prev.filter((b) => (b.bot_id || b.id) !== botId));
      toast.success("Bot deleted");
    } catch (error) {
      toast.error(error?.message || "Failed to delete bot");
    }
  };

  const handleCloneBot = async (bot) => {
    try {
      const clonePayload = {
        bot_name: `${bot.bot_name || "Bot"} (Copy)`,
        campaign_id: bot.campaign_id || "",
        status: bot.status || "draft",
        provider: bot.provider || "openai",
        models: bot.models || {},
        voice_settings: bot.voice_settings || {},
        system_prompt: bot.system_prompt || DEFAULT_BOT_CONFIG.prompt.system_prompt,
        runtime_prompt: bot.runtime_prompt || DEFAULT_BOT_CONFIG.prompt.runtime_prompt,
        strict_policy: bot.strict_policy || "",
        prompt_variables:
          bot.prompt_variables
          || bot.voice_settings?.prompt_variables
          || bot.voice_settings?.promptVariables
          || {},
        tools: bot.tools || DEFAULT_BOT_CONFIG.tools,
        validations: bot.validations || DEFAULT_BOT_CONFIG.validations,
        temperature: Number(bot.temperature ?? DEFAULT_BOT_CONFIG.llm.temperature),
        max_tokens: Number(bot.max_tokens ?? DEFAULT_BOT_CONFIG.llm.max_tokens),
        rag_documents: bot.rag_documents || [],
        credits: {
          llm_credit_limit: Number(bot.credits?.llm_credit_limit ?? DEFAULT_BOT_CONFIG.credits.llm_credit_limit),
          llm_credit_used: Number(bot.credits?.llm_credit_used ?? DEFAULT_BOT_CONFIG.credits.llm_credit_used),
          stt_credit_limit: Number(bot.credits?.stt_credit_limit ?? DEFAULT_BOT_CONFIG.credits.stt_credit_limit),
          stt_credit_used: Number(bot.credits?.stt_credit_used ?? DEFAULT_BOT_CONFIG.credits.stt_credit_used),
          tts_credit_limit: Number(bot.credits?.tts_credit_limit ?? DEFAULT_BOT_CONFIG.credits.tts_credit_limit),
          tts_credit_used: Number(bot.credits?.tts_credit_used ?? DEFAULT_BOT_CONFIG.credits.tts_credit_used),
        },
      };
      const result = await createBot(clonePayload);
      const cloned = result?.bot;
      if (!cloned?.bot_id) {
        throw new Error("Backend did not return cloned bot data");
      }
      setBots((prev) => [cloned, ...prev]);
      toast.success("Bot cloned");
    } catch (error) {
      toast.error(error?.message || "Failed to clone bot");
    }
  };

  const handleTestBot = (bot) => {
    setTestingBot(bot);
  };

  return (
    <div className="min-h-screen bg-slate-50 font-sans" style={{ fontFamily: "'DM Sans', 'Segoe UI', sans-serif" }}>
      <style>{`
        @import url('https://fonts.googleapis.com/css2?family=DM+Sans:ital,opsz,wght@0,9..40,300;0,9..40,400;0,9..40,500;0,9..40,600;0,9..40,700;0,9..40,800&family=DM+Mono:wght@400;500&display=swap');
        * { box-sizing: border-box; }
        ::-webkit-scrollbar { width: 5px; height: 5px; }
        ::-webkit-scrollbar-track { background: transparent; }
        ::-webkit-scrollbar-thumb { background: #94a3b8; border-radius: 10px; }
        ::-webkit-scrollbar-thumb:hover { background: #64748b; }
        input[type=range]::-webkit-slider-thumb { appearance: none; width: 14px; height: 14px; border-radius: 50%; background: #2563eb; cursor: pointer; }
        select option { background: #ffffff; color: #0f172a; }
      `}</style>

      {/* Sidebar */}
      <div className="flex h-screen overflow-hidden">
        {/* Main */}
        <main className="flex-1 flex flex-col overflow-hidden">
          {/* Topbar */}
          <header className="h-14 border-b border-slate-200 px-6 flex items-center justify-between bg-slate-50/80 backdrop-blur-sm shrink-0">
            <div>
              <h1 className="text-base font-bold text-slate-900">Bot Management</h1>
              <p className="text-xs text-slate-400">Manage AI voice bots for campaigns</p>
            </div>
          </header>

          {/* Page Content */}
          <div className="flex-1 overflow-y-auto">
            {page === "list" && (
              <BotListPage
                bots={bots}
                campaigns={campaigns}
                onCreateBot={handleCreateBot}
                onEditBot={handleEditBot}
                onCloneBot={handleCloneBot}
                onDeleteBot={handleDeleteBot}
                onTestBot={handleTestBot}
              />
            )}
            {page === "form" && (
              <BotForm
                bot={editingBot}
                campaigns={campaigns}
                onBack={handleBack}
                onSave={handleSave}
                onUploadDocuments={handleUploadDocuments}
                onDeleteDocuments={handleDeleteDocuments}
              />
            )}
            {testingBot && (
              <VoiceBotTestModal
                bot={testingBot}
                onClose={() => setTestingBot(null)}
              />
            )}
          </div>
        </main>
      </div>
    </div>
  );
}
