


import { useEffect, useState } from 'react';
import { NavLink, useLocation } from 'react-router-dom';
import Cookies from 'js-cookie';
import { authApi } from '../../axios/useAuthAxiosInstance';
import LoadingSpinner from './LoadingSpinner';

const isFeatureEnabled = (feature) =>
  feature?.enabled === 1 || feature?.enabled === true || feature?.enabled === '1';

const isPermissionAllowed = (data, status) => {
  if (data?.has_permission === true || data?.allowed === true) return true;
  if (data?.has_permission === false || data?.allowed === false) return false;
  return status === 200 || status === 201;
};

const SidebarItems = ({ navigation, collapsed }) => {
  const location = useLocation();

  const isCallsActive =
    location.pathname.startsWith('/single-call') ||
    location.pathname.startsWith('/bulk-calls');

  const isVendorCallActive = location.pathname.startsWith('/vendor-call');

  const [enabledFeatures, setEnabledFeatures] = useState(new Set());
  const [loading, setLoading] = useState(true);
  const [filterMode, setFilterMode] = useState('filter'); // filter | all

  useEffect(() => {
    const fetchFeatures = async () => {
      const moduleId = Cookies.get('module_id');

      if (!moduleId) {
        setFilterMode('all');
        setLoading(false);
        return;
      }

      try {
        // Step 1: Fetch initial token-based features to get role_id and feature mappings
        const baseRes = await authApi.post(
          '/user_mgmt/modules_and_features/token_based_features',
          { module_id: String(moduleId) }
        );

        const roleId = baseRes?.data?.user_details?.role_id;
        const tenantId = baseRes?.data?.tenant_id;
        const features = baseRes?.data?.features || [];

        // Fallback if roleId is missing: just use enabled flag
        if (!roleId) {
          console.warn("role_id not found in response, falling back to enabled flag.");
          const fallbackSet = new Set(
            features.filter((f) => f.enabled === 1).map((f) => String(f.feature_name || '').toLowerCase())
          );
          setEnabledFeatures(fallbackSet);
          setFilterMode('filter');
          return;
        }

        // Step 2 & 3: For each navigation item, verify permission based on corresponding feature_id
        const permissionPromises = navigation.map(async (item) => {
          const matchedFeature = features.find(
            (f) => String(f.feature_name || '').toLowerCase() === String(item.name || '').toLowerCase()
          );

          if (!matchedFeature) {
            return { name: item.name, allowed: item.alwaysShow === true };
          }

          const enabled = isFeatureEnabled(matchedFeature);

          try {
            const permRes = await authApi.post(
              '/user_mgmt/roles/check-permission', 
              {
                role_id: roleId,
                tenant_id: tenantId,
                module_id: moduleId,
                feature_id: String(matchedFeature.feature_id),
                action: 'view'
              }
            );

            const isAllowed = isPermissionAllowed(permRes?.data, permRes?.status);
            return { name: item.name, allowed: isAllowed || enabled };
          } catch (error) {
            return { name: item.name, allowed: enabled };
          }
        });

        const results = await Promise.all(permissionPromises);
        
        // Filter out all allowed items to be displayed in the sidebar
        const finalizedFeatures = new Set(
          results.filter(res => res.allowed).map(res => String(res.name).toLowerCase())
        );

        setEnabledFeatures(finalizedFeatures);
        setFilterMode('filter');
      } catch (err) {
        console.error('Failed to load features:', err);
        setFilterMode('all');
      } finally {
        setLoading(false);
      }
    };

    fetchFeatures();
  }, []);

  if (loading) {
    return <LoadingSpinner className="py-4" />;
  }

  const visibleNavigation =
    filterMode === 'filter'
      ? navigation.filter((item) =>
          item.alwaysShow === true
          || enabledFeatures.has(String(item.name || '').toLowerCase())
        )
      : navigation;

  return (
    <>
      {visibleNavigation.map((item) => (
        <NavLink
          key={item.name}
          to={item.href}
          className={({ isActive }) => {
            const active =
              item.name === 'Calls'
                ? isCallsActive
                : item.name === 'Vendor Call'
                  ? isVendorCallActive
                  : isActive;

            return `group/nav flex items-center h-9 rounded-md px-2 text-[13px] font-medium transition-colors
            ${
              active
                ? 'bg-sky-50 text-sky-700'
                : 'text-slate-600 hover:bg-slate-50 hover:text-slate-900'
            }
            ${collapsed ? 'md:justify-center' : ''}`;
          }}
        >
          {({ isActive }) => {
            const active =
              item.name === 'Calls'
                ? isCallsActive
                : item.name === 'Vendor Call'
                  ? isVendorCallActive
                  : isActive;

            return (
              <div
                className={`flex items-center w-full ${
                  collapsed
                    ? 'justify-center md:group-hover:justify-start'
                    : ''
                }`}
              >
                {/* ✅ ICON */}
                <div
                  className={`flex items-center justify-center shrink-0 ${
                    collapsed ? 'w-7 h-7' : 'w-8 h-8'
                  }`}
                >
                  <item.icon
                    className={`${
                      collapsed ? 'h-[18px] w-[18px]' : 'h-5 w-5'
                    } ${
                      active
                        ? 'text-sky-600'
                        : 'text-slate-400 group-hover/nav:text-slate-600'
                    }`}
                  />
                </div>

                {/* ✅ TEXT */}
                <span
                  className={`ml-2.5 whitespace-nowrap leading-none transition-all duration-200
                  ${
                    collapsed
                      ? 'opacity-0 max-w-0 overflow-hidden md:group-hover:opacity-100 md:group-hover:max-w-[200px]'
                      : 'opacity-100'
                  }`}
                >
                  {item.name}
                </span>
              </div>
            );
          }}
        </NavLink>
      ))}
    </>
  );
};

export default SidebarItems;