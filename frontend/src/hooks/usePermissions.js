import { useState, useEffect } from 'react';
import Cookies from 'js-cookie';
import { authApi } from '../axios/useAuthAxiosInstance';

const isPermissionAllowed = (data, status) => {
  if (data?.has_permission === true || data?.allowed === true) return true;
  if (data?.has_permission === false || data?.allowed === false) return false;
  return status === 200 || status === 201;
};

const isFeatureEnabled = (feature) =>
  feature?.enabled === 1 || feature?.enabled === true || feature?.enabled === '1';

const normalizeFeatureRef = (featureRef) => {
  if (featureRef && typeof featureRef === 'object') {
    return {
      featureId: featureRef.featureId != null ? String(featureRef.featureId) : null,
      featureName: featureRef.featureName ? String(featureRef.featureName) : null,
      allowIfUnregistered: featureRef.allowIfUnregistered === true,
    };
  }
  if (typeof featureRef === 'number' || /^\d+$/.test(String(featureRef || ''))) {
    return { featureId: String(featureRef), featureName: null, allowIfUnregistered: false };
  }
  if (typeof featureRef === 'string' && featureRef.trim()) {
    return { featureId: null, featureName: featureRef.trim(), allowIfUnregistered: false };
  }
  return { featureId: null, featureName: null, allowIfUnregistered: false };
};

/**
 * @param {number|string|{ featureId?: number|string, featureName?: string, allowIfUnregistered?: boolean }} featureRef
 */
const usePermissions = (featureRef) => {
  const { featureId, featureName, allowIfUnregistered } = normalizeFeatureRef(featureRef);

  const [permissions, setPermissions] = useState({
    canView: false,
    canCreate: false,
    canEdit: false,
    canDelete: false,
    loading: true,
  });

  useEffect(() => {
    let isMounted = true;

    const fetchPermissions = async () => {
      const moduleId = Cookies.get('module_id');

      // Same as sidebar: no module cookie → cannot filter, allow the page
      if (!moduleId) {
        if (isMounted) {
          setPermissions({
            canView: true,
            canCreate: true,
            canEdit: true,
            canDelete: true,
            loading: false,
          });
        }
        return;
      }

      if (!featureId && !featureName) {
        if (isMounted) {
          setPermissions((prev) => ({ ...prev, loading: false }));
        }
        return;
      }

      try {
        const baseRes = await authApi.post(
          '/user_mgmt/modules_and_features/token_based_features',
          { module_id: String(moduleId) }
        );

        const roleId = baseRes?.data?.user_details?.role_id;
        const tenantId = baseRes?.data?.tenant_id;
        const features = baseRes?.data?.features || [];

        const matchedByName = featureName
          ? features.find(
              (f) =>
                String(f.feature_name || '').toLowerCase() ===
                String(featureName).toLowerCase()
            )
          : null;
        const matchedById = featureId
          ? features.find((f) => String(f.feature_id) === String(featureId))
          : null;
        const matchedFeature = matchedByName || matchedById || null;
        const resolvedFeatureId = matchedFeature
          ? String(matchedFeature.feature_id)
          : featureId;

        if (!matchedFeature && allowIfUnregistered) {
          if (isMounted) {
            setPermissions({
              canView: true,
              canCreate: true,
              canEdit: true,
              canDelete: true,
              loading: false,
            });
          }
          return;
        }

        if (!resolvedFeatureId) {
          if (isMounted) {
            setPermissions((prev) => ({ ...prev, loading: false }));
          }
          return;
        }

        if (!roleId || !tenantId) {
          const enabled = isFeatureEnabled(matchedFeature);
          if (isMounted) {
            setPermissions({
              canView: Boolean(enabled),
              canCreate: Boolean(enabled),
              canEdit: Boolean(enabled),
              canDelete: Boolean(enabled),
              loading: false,
            });
          }
          return;
        }

        const actions = ['view', 'create', 'edit', 'delete'];
        const results = await Promise.all(
          actions.map(async (action) => {
            try {
              const res = await authApi.post('/user_mgmt/roles/check-permission', {
                role_id: roleId,
                tenant_id: tenantId,
                module_id: String(moduleId),
                feature_id: String(resolvedFeatureId),
                action,
              });
              return {
                action,
                allowed: isPermissionAllowed(res?.data, res?.status),
              };
            } catch {
              return { action, allowed: false };
            }
          })
        );

        if (isMounted) {
          let canView = results.find((r) => r.action === 'view')?.allowed || false;
          // Feature missing from role matrix (403) but listed as enabled for this module
          if (!canView && isFeatureEnabled(matchedFeature)) {
            canView = true;
          }
          const canCreate = results.find((r) => r.action === 'create')?.allowed || false;
          const canEdit = results.find((r) => r.action === 'edit')?.allowed || false;
          const canDelete = results.find((r) => r.action === 'delete')?.allowed || false;

          setPermissions({
            canView,
            canCreate: canView && canCreate,
            canEdit: canView && canEdit,
            canDelete: canView && canDelete,
            loading: false,
          });
        }
      } catch (err) {
        console.error('Permission error:', err);
        if (isMounted) {
          setPermissions({
            canView: allowIfUnregistered,
            canCreate: allowIfUnregistered,
            canEdit: allowIfUnregistered,
            canDelete: allowIfUnregistered,
            loading: false,
          });
        }
      }
    };

    fetchPermissions();
    return () => {
      isMounted = false;
    };
  }, [featureId, featureName, allowIfUnregistered]);

  return permissions;
};

export default usePermissions;
