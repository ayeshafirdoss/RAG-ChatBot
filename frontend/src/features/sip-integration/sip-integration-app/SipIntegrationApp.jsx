import { Routes, Route, Navigate, useParams } from 'react-router-dom';
import ProtectedRoute from '../../../components/common/ProtectedRoute';
import SipIntegrationShell from './SipIntegrationShell.jsx';
import SipIntegrationPage from '../pages/SipIntegrationPage.jsx';
import SipOperationsDashboardPage from '../pages/SipOperationsDashboardPage.jsx';
import SipCustomersPage from '../pages/SipCustomersPage.jsx';
import SipCustomerViewPage from '../pages/SipCustomerViewPage.jsx';
import SipCustomerEditPage from '../pages/SipCustomerEditPage.jsx';
import SipLiveCallsPage from '../pages/SipLiveCallsPage.jsx';
import ComingSoon from '../shared/ComingSoon.jsx';

function SipCustomerViewRoute() {
  const { customerId } = useParams();
  return <SipCustomerViewPage customerId={customerId} />;
}

function SipCustomerEditRoute() {
  const { customerId } = useParams();
  return <SipCustomerEditPage customerId={customerId} />;
}

export default function SipIntegrationApp() {
  return (
    <SipIntegrationShell>
      <Routes>
        <Route path="/" element={<Navigate to="/sip" replace />} />
        <Route path="/sip-dashboard" element={<Navigate to="/sip" replace />} />
        <Route path="/sip/dashboard" element={<Navigate to="/sip" replace />} />
        <Route path="/login" element={<Navigate to="/sip" replace />} />

        <Route element={<ProtectedRoute />}>
          <Route path="/sip" element={<SipOperationsDashboardPage />} />
          <Route path="/sip/integration" element={<SipIntegrationPage />} />
          <Route path="/sip/customers" element={<SipCustomersPage />} />
          <Route path="/sip/customers/:customerId" element={<SipCustomerViewRoute />} />
          <Route path="/sip/customers/:customerId/edit" element={<SipCustomerEditRoute />} />
          <Route path="/sip/live-calls" element={<SipLiveCallsPage />} />
          <Route path="/sip/reports" element={<ComingSoon title="Reports" />} />
          <Route path="/sip/settings" element={<ComingSoon title="Settings" />} />
          <Route path="*" element={<Navigate to="/sip" replace />} />
        </Route>
      </Routes>
    </SipIntegrationShell>
  );
}
