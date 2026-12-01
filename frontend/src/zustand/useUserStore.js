import { create } from 'zustand';
import { persist } from 'zustand/middleware';

export const useUserStore = create(
  persist(
    (set) => ({
      user_name: null,
      user_role: null,
      user_mail: null,
      tenant_id: null,
      group_id: null,

      setUser: ({ user_name, user_role, user_mail, tenant_id, group_id }) =>
        set({
          user_name,
          user_role,
          user_mail,
          tenant_id,
          group_id: group_id ?? null,
        }),

      clearUser: () =>
        set({
          user_name: null,
          user_role: null,
          user_mail: null,
          tenant_id: null,
          group_id: null,
        }),
    }),
    { name: 'org-storage' }
  )
);
