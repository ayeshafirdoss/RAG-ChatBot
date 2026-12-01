import { create } from 'zustand';
import { persist } from 'zustand/middleware';

type OrgState = {
    user_name: string | null;
    user_role: string | null;
    user_mail: string | null;
    tenant_id: string | null;

    group_id: number | null;
    setUser: (params: {
        user_name: string;
        user_role: string;
        user_mail: string;
        tenant_id: string;
        org_phone?: string;
        org_phone_code?: string;
        group_id?: number;
    }) => void;
    clearUser: () => void;
};

export const useUserStore = create<OrgState>()(
    persist(
        (set) => ({
            user_name: null,
            user_role: null,
            user_mail: null,
            tenant_id: null,
            group_id: null,

            setUser: ({
                user_name,
                user_role,
                user_mail,
                tenant_id,

                group_id,
            }) =>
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
        {
            name: 'org-storage',
        },
    ),
);
