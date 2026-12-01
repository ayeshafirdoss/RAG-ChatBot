import { createContext, useContext, useState } from 'react';

const CallContext = createContext(null);

export const CallProvider = ({ children }) => {
  const [activeCalls, setActiveCalls] = useState([]);
  const [callHistory, setCallHistory] = useState([]);

  const addCall = (call) => {
    setActiveCalls((prev) => [...prev, call]);
  };

  const updateCall = (callId, updates) => {
    setActiveCalls((prev) =>
      prev.map((call) => (call.call_id === callId ? { ...call, ...updates } : call))
    );
    setCallHistory((prev) =>
      prev.map((call) => (call.call_id === callId ? { ...call, ...updates } : call))
    );
  };

  const removeCall = (callId) => {
    setActiveCalls((prev) => prev.filter((call) => call.call_id !== callId));
  };

  const addToHistory = (call) => {
    setCallHistory((prev) => [call, ...prev]);
  };

  const value = {
    activeCalls,
    callHistory,
    addCall,
    updateCall,
    removeCall,
    addToHistory,
  };

  return <CallContext.Provider value={value}>{children}</CallContext.Provider>;
};

export const useCall = () => {
  const context = useContext(CallContext);
  if (!context) {
    throw new Error('useCall must be used within CallProvider');
  }
  return context;
};
