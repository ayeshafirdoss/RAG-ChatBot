import { useCallback, useEffect, useRef, useState } from 'react';

const CHECK_INTERVAL_MS = 80;
const SPEECH_THRESHOLD = 0.018;
const SILENCE_DURATION_MS = 1400;
const MIN_RECORDING_MS = 700;

/**
 * Continuously listens via microphone and records when speech is detected.
 * Stops recording after a period of silence and calls onAudioReady with the blob.
 */
export function useAutoVoiceRecorder({ enabled, paused, onAudioReady, preGrantedStream = null }) {
  const [status, setStatus] = useState('idle'); // idle | listening | recording | error
  const streamRef = useRef(null);
  const audioContextRef = useRef(null);
  const analyserRef = useRef(null);
  const mediaRecorderRef = useRef(null);
  const chunksRef = useRef([]);
  const checkTimerRef = useRef(null);
  const recordingStartedAtRef = useRef(null);
  const silenceStartedAtRef = useRef(null);
  const onAudioReadyRef = useRef(onAudioReady);
  const pausedRef = useRef(paused);
  const enabledRef = useRef(enabled);

  useEffect(() => {
    onAudioReadyRef.current = onAudioReady;
  }, [onAudioReady]);

  useEffect(() => {
    pausedRef.current = paused;
  }, [paused]);

  useEffect(() => {
    enabledRef.current = enabled;
  }, [enabled]);

  const getRms = () => {
    const analyser = analyserRef.current;
    if (!analyser) return 0;
    const data = new Uint8Array(analyser.fftSize);
    analyser.getByteTimeDomainData(data);
    let sum = 0;
    for (let i = 0; i < data.length; i += 1) {
      const sample = (data[i] - 128) / 128;
      sum += sample * sample;
    }
    return Math.sqrt(sum / data.length);
  };

  const stopHardware = useCallback(() => {
    if (checkTimerRef.current) {
      clearInterval(checkTimerRef.current);
      checkTimerRef.current = null;
    }
    const recorder = mediaRecorderRef.current;
    if (recorder && recorder.state !== 'inactive') {
      recorder.onstop = null;
      recorder.stop();
    }
    mediaRecorderRef.current = null;
    streamRef.current?.getTracks().forEach((track) => track.stop());
    streamRef.current = null;
    if (audioContextRef.current?.state !== 'closed') {
      audioContextRef.current?.close().catch(() => {});
    }
    audioContextRef.current = null;
    analyserRef.current = null;
    recordingStartedAtRef.current = null;
    silenceStartedAtRef.current = null;
    chunksRef.current = [];
  }, []);

  const cleanupStream = useCallback(() => {
    stopHardware();
    setStatus('idle');
  }, [stopHardware]);

  const startSegmentRecording = () => {
    const stream = streamRef.current;
    if (!stream || mediaRecorderRef.current?.state === 'recording') return;

    const recorder = new MediaRecorder(stream);
    chunksRef.current = [];
    recorder.ondataavailable = (e) => {
      if (e.data?.size > 0) chunksRef.current.push(e.data);
    };
    recorder.onstop = () => {
      const duration = Date.now() - (recordingStartedAtRef.current || Date.now());
      const blob = new Blob(chunksRef.current, { type: 'audio/webm' });
      chunksRef.current = [];
      recordingStartedAtRef.current = null;
      silenceStartedAtRef.current = null;
      mediaRecorderRef.current = null;

      if (blob.size > 0 && duration >= MIN_RECORDING_MS) {
        onAudioReadyRef.current?.(blob);
      } else if (enabledRef.current && !pausedRef.current) {
        setStatus('listening');
      }
    };

    mediaRecorderRef.current = recorder;
    recordingStartedAtRef.current = Date.now();
    silenceStartedAtRef.current = null;
    recorder.start();
    setStatus('recording');
  };

  const checkAudioLevel = () => {
    if (!enabledRef.current || pausedRef.current || !streamRef.current) return;

    const rms = getRms();
    const isSpeech = rms >= SPEECH_THRESHOLD;
    const recorder = mediaRecorderRef.current;

    if (!recorder || recorder.state === 'inactive') {
      if (isSpeech) {
        startSegmentRecording();
      } else {
        setStatus('listening');
      }
      return;
    }

    if (recorder.state === 'recording') {
      if (isSpeech) {
        silenceStartedAtRef.current = null;
        return;
      }

      const now = Date.now();
      if (!silenceStartedAtRef.current) {
        silenceStartedAtRef.current = now;
      } else if (now - silenceStartedAtRef.current >= SILENCE_DURATION_MS) {
        recorder.stop();
      }
    }
  };

  useEffect(() => {
    if (!enabled) return undefined;

    let cancelled = false;

    const attachStream = async (stream) => {
      if (cancelled) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }

      const audioContext = new AudioContext();
      await audioContext.resume();
      const source = audioContext.createMediaStreamSource(stream);
      const analyser = audioContext.createAnalyser();
      analyser.fftSize = 2048;
      source.connect(analyser);

      streamRef.current = stream;
      audioContextRef.current = audioContext;
      analyserRef.current = analyser;
      setStatus('listening');

      checkTimerRef.current = setInterval(checkAudioLevel, CHECK_INTERVAL_MS);
    };

    const start = async () => {
      if (!navigator.mediaDevices?.getUserMedia) {
        setStatus('error');
        return;
      }
      try {
        const stream = preGrantedStream || await navigator.mediaDevices.getUserMedia({ audio: true });
        await attachStream(stream);
      } catch {
        setStatus('error');
      }
    };

    start();

    return () => {
      cancelled = true;
      stopHardware();
    };
    // checkAudioLevel is intentionally stable — it reads live values from refs.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enabled, stopHardware, preGrantedStream]);

  useEffect(() => {
    if (paused && mediaRecorderRef.current?.state === 'recording') {
      mediaRecorderRef.current.stop();
    }
  }, [paused]);

  return { status, cleanup: cleanupStream };
}
