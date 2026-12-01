import { createContext, useContext, useEffect, useMemo, useState } from 'react';
import {
  COUNTRY_TIMEZONES,
  TIMEZONE_STORAGE_KEY,
  detectCountryCode,
  getCountryByCode,
} from '../constants/timezones';

const TimezoneContext = createContext(null);

let selectedTimeZone = getCountryByCode(detectCountryCode()).timeZone;

const readStoredCountryCode = () => {
  if (typeof window === 'undefined') return detectCountryCode();
  try {
    const saved = localStorage.getItem(TIMEZONE_STORAGE_KEY);
    if (saved && COUNTRY_TIMEZONES.some((item) => item.code === saved)) {
      return saved;
    }
  } catch {
    // ignore storage errors
  }
  return detectCountryCode();
};

selectedTimeZone = getCountryByCode(readStoredCountryCode()).timeZone;

export const getSelectedTimeZone = () => selectedTimeZone;

export const TimezoneProvider = ({ children }) => {
  const [countryCode, setCountryCode] = useState(readStoredCountryCode);

  const country = useMemo(() => getCountryByCode(countryCode), [countryCode]);
  selectedTimeZone = country.timeZone;

  useEffect(() => {
    try {
      localStorage.setItem(TIMEZONE_STORAGE_KEY, country.code);
    } catch {
      // ignore storage errors
    }
  }, [country]);

  const value = useMemo(
    () => ({
      countryCode: country.code,
      timeZone: country.timeZone,
      offset: country.offset,
      country,
      countries: COUNTRY_TIMEZONES,
      setCountryCode,
    }),
    [country]
  );

  return <TimezoneContext.Provider value={value}>{children}</TimezoneContext.Provider>;
};

export const useTimezone = () => {
  const context = useContext(TimezoneContext);
  if (!context) {
    throw new Error('useTimezone must be used within TimezoneProvider');
  }
  return context;
};
