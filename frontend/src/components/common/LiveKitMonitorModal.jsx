import { useEffect, useRef, useState } from 'react';
import { Room, RoomEvent } from 'livekit-client';

// Host comes from backend (config/servers.yaml → livekit.host via monitor API).
// If that host is loopback but the UI is opened on the server hostname/IP, rewrite
// so the browser can reach LiveKit without editing this file per install.
const normalizeWsUrl = (url) => {
  if (!url) return url;
  try {
    const parsed = new URL(url);
    if (parsed.hostname === '127.0.0.1' || parsed.hostname === 'localhost') {
      const host = window.location.hostname;
      if (host) {
        parsed.hostname = host;
      }
    }
    if (window.location.protocol === 'https:' && parsed.protocol === 'ws:') {
      parsed.protocol = 'wss:';
    }
    return parsed.toString();
  } catch {
    return url;
  }
};

const LiveKitMonitorModal = ({
  open,
  title = 'Live Monitor',
  roomName,
  wsUrl,
  token,
  onClose,
}) => {
  const roomRef = useRef(null);
  const containerRef = useRef(null);
  const attachedTracksRef = useRef([]);
  const [status, setStatus] = useState('idle');
  const [error, setError] = useState('');

  useEffect(() => {
    if (!open) {
      setStatus('idle');
      return () => {};
    }
    if (!wsUrl || !token) {
      setStatus('error');
      setError('Missing monitor configuration');
      return () => {};
    }

    setStatus('connecting');
    setError('');

    let normalizedUrl = normalizeWsUrl(wsUrl);
    if (!normalizedUrl.endsWith('/rtc')) {
      normalizedUrl = normalizedUrl.replace(/\/$/, '');
    }

    const room = new Room();
    roomRef.current = room;

    const attachTrack = (track, publication, participant) => {
      if (!track || track.kind !== 'audio') return;

      const alreadyAttached = attachedTracksRef.current.some(
        (entry) => entry.track.sid === track.sid
      );
      if (alreadyAttached) return;

      const element = track.attach();
      element.autoplay = true;
      element.controls = true;

      if (containerRef.current) {
        containerRef.current.appendChild(element);
      }

      attachedTracksRef.current.push({ track, element });
    };

    const detachTrack = (track) => {
      const idx = attachedTracksRef.current.findIndex((entry) => entry.track === track);
      if (idx === -1) return;
      const [entry] = attachedTracksRef.current.splice(idx, 1);
      if (entry.element) {
        track.detach(entry.element);
        entry.element.remove();
      } else {
        track.detach();
      }
    };

    const detachAll = () => {
      attachedTracksRef.current.forEach((entry) => {
        if (entry.element) {
          entry.track.detach(entry.element);
          entry.element.remove();
        } else {
          entry.track.detach();
        }
      });
      attachedTracksRef.current = [];
    };

    const handleTrackSubscribed = (track, publication, participant) => {
      attachTrack(track, publication, participant);
    };

    const handleTrackUnsubscribed = (track) => detachTrack(track);

    room.on(RoomEvent.TrackSubscribed, handleTrackSubscribed);
    room.on(RoomEvent.TrackUnsubscribed, handleTrackUnsubscribed);

    const attachExisting = () => {
      room.participants.forEach((participant) => {
        participant.audioTracks.forEach((publication) => {
          if (publication.track) {
            attachTrack(publication.track);
          }
        });
      });
    };

    room
      .connect(normalizedUrl, token, { autoSubscribe: true })
      .then(() => {
        setStatus('connected');
        if (room.localParticipant) {
          room.localParticipant.setMicrophoneEnabled(false);
        }
        attachExisting();
      })
      .catch((connectError) => {
        setStatus('error');
        setError(connectError?.message || 'Failed to connect to LiveKit');
      });

    return () => {
      room.off(RoomEvent.TrackSubscribed, handleTrackSubscribed);
      room.off(RoomEvent.TrackUnsubscribed, handleTrackUnsubscribed);
      detachAll();
      roomRef.current = null;
      room.disconnect().catch(() => {});
      setStatus('idle');
    };
  }, [open, token, wsUrl]);

  if (!open) return null;

  const statusMessages = {
    idle: 'Ready to connect',
    connecting: 'Connecting to LiveKit…',
    connected: 'Listening to the live call',
    error: 'Unable to connect',
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center px-4">
      <div
        className="absolute inset-0 bg-black/40"
        aria-hidden="true"
        onClick={() => onClose?.()}
      />
      <div className="relative w-full max-w-2xl rounded-2xl bg-white shadow-xl ring-1 ring-black/5">
        <div className="flex items-center justify-between border-b border-gray-100 px-5 py-4">
          <div>
            <div className="text-sm font-semibold text-gray-900">{title}</div>
            <div className="mt-0.5 text-xs text-gray-500">
              Room: <span className="font-mono">{roomName || '—'}</span>
            </div>
          </div>
          <button
            type="button"
            onClick={() => onClose?.()}
            className="text-gray-500 hover:text-gray-800"
          >
            Close
          </button>
        </div>
        <div className="px-5 py-4">
          <div className="flex flex-col gap-3">
            <div className="text-sm text-gray-600">{statusMessages[status] || 'Connecting…'}</div>
            <div
              ref={containerRef}
              className="rounded-2xl border border-gray-200 bg-gray-50 p-3"
            />
          </div>
        </div>
      </div>
    </div>
  );
};

export default LiveKitMonitorModal;
