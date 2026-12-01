import React from 'react';

const StatIcon = ({ name, className }) => {
  const common = `h-6 w-6 ${className || ''}`.trim();
  switch (name) {
    case 'phone':
      return (
        <svg className={common} viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <path
            d="M6.6 10.8c1.4 2.7 3.9 5.2 6.6 6.6l2.2-2.2c.3-.3.7-.4 1.1-.3 1.2.4 2.5.6 3.8.6.6 0 1 .4 1 1V20c0 .6-.4 1-1 1C10.8 21 3 13.2 3 3c0-.6.4-1 1-1h3.1c.6 0 1 .4 1 1 0 1.3.2 2.6.6 3.8.1.4 0 .8-.3 1.1L6.6 10.8Z"
            fill="currentColor"
          />
        </svg>
      );
    case 'queue':
      return (
        <svg className={common} viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <path d="M7 6h14v2H7V6Zm0 5h14v2H7v-2Zm0 5h14v2H7v-2Z" fill="currentColor" />
          <path d="M3 6h2v2H3V6Zm0 5h2v2H3v-2Zm0 5h2v2H3v-2Z" fill="currentColor" opacity="0.9" />
        </svg>
      );
    case 'dial':
      return (
        <svg className={common} viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <path
            d="M12 2a10 10 0 1 0 10 10A10.01 10.01 0 0 0 12 2Zm0 2a8 8 0 0 1 7.75 6H4.25A8 8 0 0 1 12 4Zm0 16a8 8 0 0 1-7.75-6h15.5A8 8 0 0 1 12 20Z"
            fill="currentColor"
            opacity="0.9"
          />
          <path
            d="M12 7a1 1 0 0 1 1 1v3.2l2.1 1.2a1 1 0 1 1-1 1.74l-2.6-1.5A1 1 0 0 1 11 12V8a1 1 0 0 1 1-1Z"
            fill="currentColor"
          />
        </svg>
      );
    case 'rec':
      return (
        <svg className={common} viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <path
            d="M12 21a9 9 0 1 0-9-9 9 9 0 0 0 9 9Z"
            fill="currentColor"
            opacity="0.25"
          />
          <path d="M12 16a4 4 0 1 0-4-4 4 4 0 0 0 4 4Z" fill="currentColor" />
        </svg>
      );
    case 'list':
      return (
        <svg className={common} viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <path d="M4 7h3v3H4V7Zm0 7h3v3H4v-3Zm5-7h11v3H9V7Zm0 7h11v3H9v-3Z" fill="currentColor" />
        </svg>
      );
    case 'users':
      return (
        <svg className={common} viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <path d="M16 11a3 3 0 1 0-3-3 3 3 0 0 0 3 3ZM8 11a3 3 0 1 0-3-3 3 3 0 0 0 3 3Zm0 2c-2.67 0-8 1.34-8 4v1h8v-1c0-1.1.45-2.1 1.17-2.83A9.77 9.77 0 0 0 8 13Zm8 0c-.29 0-.62.02-.97.05A4.5 4.5 0 0 1 18 18v1h6v-1c0-2.66-5.33-4-8-4Z" fill="currentColor" />
        </svg>
      );
    case 'bolt':
      return (
        <svg className={common} viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <path d="M13 2 3 14h7l-1 8 10-12h-7l1-8Z" fill="currentColor" />
        </svg>
      );
    default:
      return <span className={common} aria-hidden="true">•</span>;
  }
};

export default StatIcon;
