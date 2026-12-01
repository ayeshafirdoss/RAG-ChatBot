import axios from 'axios';
import Cookies from 'js-cookie';
import { useMemo } from 'react';

export const useDefaultAxiosInstance = () => {
    const instance = useMemo(() => {
        const axiosInstance = axios.create({
            baseURL: import.meta.env.VITE_AUTH_API_BASE_URL, // ✅ Correct way in Vite
            headers: {
                'Content-Type': 'application/json',
            },
        });

        return axiosInstance;
    }, []);

    return instance;
};
