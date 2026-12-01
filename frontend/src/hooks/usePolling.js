import { useEffect, useRef } from 'react';

/**
 * Custom hook for polling data at intervals
 * @param {Function} fetchFunction - Function to call for fetching data
 * @param {number} interval - Polling interval in milliseconds
 * @param {boolean} enabled - Whether polling is enabled
 * @param {Array} dependencies - Dependencies array for useEffect
 */
export const usePolling = (fetchFunction, interval, enabled = true, dependencies = []) => {
  const savedCallback = useRef();

  useEffect(() => {
    savedCallback.current = fetchFunction;
  }, [fetchFunction]);

  useEffect(() => {
    if (!enabled) return;

    const tick = () => {
      savedCallback.current();
    };

    // Call immediately
    tick();

    // Set up interval
    const id = setInterval(tick, interval);

    return () => clearInterval(id);
  }, [interval, enabled, ...dependencies]);
};
