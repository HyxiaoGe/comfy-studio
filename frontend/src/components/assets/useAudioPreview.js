// 试听播放：同一时间只播放一段音频
import { useEffect, useRef, useState } from 'react';

export function useAudioPreview() {
  const audioRef = useRef(null);
  const [playingKey, setPlayingKey] = useState('');
  useEffect(
    () => () => {
      if (audioRef.current) audioRef.current.pause();
    },
    []
  );
  const toggle = (key, url) => {
    if (!url) return;
    if (playingKey === key && audioRef.current) {
      audioRef.current.pause();
      setPlayingKey('');
      return;
    }
    if (audioRef.current) audioRef.current.pause();
    const a = new Audio(url);
    audioRef.current = a;
    a.onended = () => setPlayingKey('');
    a.onerror = () => setPlayingKey('');
    a.play()
      .then(() => setPlayingKey(key))
      .catch(() => setPlayingKey(''));
  };
  return { playingKey, toggle };
}
