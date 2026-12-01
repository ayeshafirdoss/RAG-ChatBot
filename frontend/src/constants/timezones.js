export const COUNTRY_TIMEZONES = [
  { country: 'India', code: 'IN', timeZone: 'Asia/Kolkata', offset: 'UTC+05:30' },
  { country: 'United Arab Emirates', code: 'AE', timeZone: 'Asia/Dubai', offset: 'UTC+04:00' },
  { country: 'Saudi Arabia', code: 'SA', timeZone: 'Asia/Riyadh', offset: 'UTC+03:00' },
  { country: 'Qatar', code: 'QA', timeZone: 'Asia/Qatar', offset: 'UTC+03:00' },
  { country: 'Singapore', code: 'SG', timeZone: 'Asia/Singapore', offset: 'UTC+08:00' },
  { country: 'United Kingdom', code: 'GB', timeZone: 'Europe/London', offset: 'UTC+00:00 / +01:00' },
  { country: 'United States', code: 'US', timeZone: 'America/New_York', offset: 'UTC-05:00 / -04:00' },
  { country: 'Canada', code: 'CA', timeZone: 'America/Toronto', offset: 'UTC-05:00 / -04:00' },
  { country: 'Australia', code: 'AU', timeZone: 'Australia/Sydney', offset: 'UTC+10:00 / +11:00' },
  { country: 'Germany', code: 'DE', timeZone: 'Europe/Berlin', offset: 'UTC+01:00 / +02:00' },
  { country: 'France', code: 'FR', timeZone: 'Europe/Paris', offset: 'UTC+01:00 / +02:00' },
  { country: 'Japan', code: 'JP', timeZone: 'Asia/Tokyo', offset: 'UTC+09:00' },
  { country: 'South Korea', code: 'KR', timeZone: 'Asia/Seoul', offset: 'UTC+09:00' },
  { country: 'China', code: 'CN', timeZone: 'Asia/Shanghai', offset: 'UTC+08:00' },
  { country: 'Philippines', code: 'PH', timeZone: 'Asia/Manila', offset: 'UTC+08:00' },
  { country: 'Malaysia', code: 'MY', timeZone: 'Asia/Kuala_Lumpur', offset: 'UTC+08:00' },
  { country: 'Indonesia', code: 'ID', timeZone: 'Asia/Jakarta', offset: 'UTC+07:00' },
  { country: 'Thailand', code: 'TH', timeZone: 'Asia/Bangkok', offset: 'UTC+07:00' },
  { country: 'Bangladesh', code: 'BD', timeZone: 'Asia/Dhaka', offset: 'UTC+06:00' },
  { country: 'Pakistan', code: 'PK', timeZone: 'Asia/Karachi', offset: 'UTC+05:00' },
  { country: 'Sri Lanka', code: 'LK', timeZone: 'Asia/Colombo', offset: 'UTC+05:30' },
  { country: 'Nepal', code: 'NP', timeZone: 'Asia/Kathmandu', offset: 'UTC+05:45' },
  { country: 'South Africa', code: 'ZA', timeZone: 'Africa/Johannesburg', offset: 'UTC+02:00' },
  { country: 'Nigeria', code: 'NG', timeZone: 'Africa/Lagos', offset: 'UTC+01:00' },
  { country: 'Kenya', code: 'KE', timeZone: 'Africa/Nairobi', offset: 'UTC+03:00' },
  { country: 'Brazil', code: 'BR', timeZone: 'America/Sao_Paulo', offset: 'UTC-03:00' },
  { country: 'New Zealand', code: 'NZ', timeZone: 'Pacific/Auckland', offset: 'UTC+12:00 / +13:00' },
];

const TZ_ALIASES = {
  'Asia/Calcutta': 'IN',
  'Asia/Kolkata': 'IN',
};

export const TIMEZONE_STORAGE_KEY = 'ui-timezone-country';

export const getCountryByCode = (code) =>
  COUNTRY_TIMEZONES.find((item) => item.code === code) || COUNTRY_TIMEZONES[0];

export const detectCountryCode = () => {
  if (typeof Intl === 'undefined') return 'IN';
  try {
    const tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
    const alias = TZ_ALIASES[tz];
    if (alias) return alias;
    const match = COUNTRY_TIMEZONES.find((item) => item.timeZone === tz);
    if (match) return match.code;
  } catch {
    // fall through to India
  }
  return 'IN';
};
