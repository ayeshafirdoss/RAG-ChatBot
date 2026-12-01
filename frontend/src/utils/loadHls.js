let hlsPromise = null;

export const loadHls = () => {
  if (window.Hls) {
    return Promise.resolve(window.Hls);
  }
  if (!hlsPromise) {
    hlsPromise = import('../assets/hls.min.js').then(() => window.Hls);
  }
  return hlsPromise;
};
