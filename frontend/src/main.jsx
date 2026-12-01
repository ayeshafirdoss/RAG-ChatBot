import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Toaster } from 'react-hot-toast';
import './index.css';
import App from './App.jsx';
import { AuthProvider } from './context/AuthContext';
import { CallProvider } from './context/CallContext';
import { ThemeModeProvider } from './context/ThemeContext';
import { TimezoneProvider } from './context/TimezoneContext';

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      refetchOnWindowFocus: false,
      retry: 1,
    },
  },
});

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <ThemeModeProvider>
        <TimezoneProvider>
          <AuthProvider>
            <CallProvider>
              <App />
              <Toaster position="top-right" />
            </CallProvider>
          </AuthProvider>
        </TimezoneProvider>
      </ThemeModeProvider>
    </QueryClientProvider>
  </StrictMode>
);
