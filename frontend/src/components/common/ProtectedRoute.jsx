import { Outlet } from 'react-router-dom';

const ProtectedRoute = () => {
  // Login disabled: allow access to all routes.
  return <Outlet />;
};

export default ProtectedRoute;
