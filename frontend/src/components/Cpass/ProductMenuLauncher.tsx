import React, { useEffect, useState } from 'react';
import {
    Box,
    Popover,
    CircularProgress,
    Typography,
    Grid,
    Tooltip,
} from '@mui/material';
import AppsIcon from '@mui/icons-material/Apps';
import { motion } from 'framer-motion';
import { authApi } from 'src/axios/useAuthAxiosInstance';
import Cookies from 'js-cookie';

export interface Product {
    id: number;
    name: string;
    url?: string | null;
    icon?: string | null;
    isAvailable: boolean;
}

interface ProductMenuLauncherProps {
    onProductClick: (product: Product) => void;
    icon?: React.ReactNode;
    size?: 'small' | 'medium' | 'large';
    iconBackgroundColor?: string;
    iconColor?: string;
    inline?: boolean;
    initialProducts?: Product[];
    selectedId?: string | number;
    highlightSelected?: boolean;
}

const ProductMenuLauncher: React.FC<ProductMenuLauncherProps> = ({
    onProductClick,
    icon,
    size = 'medium',
    iconColor = 'skyblue',
    iconBackgroundColor = '#fff',
    inline = false,
    initialProducts = [],
    selectedId,
    highlightSelected = true,
}) => {
    const [anchorEl, setAnchorEl] = useState<null | HTMLElement>(null);
    const [products, setProducts] = useState<Product[]>(initialProducts);
    const [loading, setLoading] = useState(false);
    const [hasFetched, setHasFetched] = useState(false);
    const [isOrg, setIsOrg] = useState(false);

    const open = Boolean(anchorEl);
    const handleOpen = (event: React.MouseEvent<HTMLElement>) =>
        setAnchorEl(event.currentTarget);
    const handleClose = () => setAnchorEl(null);

    const fetchProducts = async () => {
        try {
            setLoading(true);

            const response = await authApi.post('/user_mgmt/user-products');

            const { available = [], unavailable = [], user_details } = response.data;

            const formattedProducts: Product[] = [
                ...available.map((p: any) => ({
                    id: p.module_id,
                    name: p.module_name,
                    url: p.module_url,
                    icon: p.module_icon,
                    isAvailable: true,
                })),
                ...unavailable.map((p: any) => ({
                    id: p.module_id,
                    name: p.module_name,
                    url: null,
                    icon: p.module_icon,
                    isAvailable: false,
                })),
            ];

            setProducts(formattedProducts);
            setIsOrg(user_details?.is_org === 1);
        } catch (error) {
            console.error('Error fetching products:', error);
        } finally {
            setLoading(false);
        }
    };

    useEffect(() => {
        if ((open || inline) && !hasFetched) {
            fetchProducts();
            setHasFetched(true);
        }
    }, [open, inline, hasFetched]);

    const renderProductGrid = () =>
        loading ? (
            <Box display="flex" justifyContent="center" alignItems="center" height={200}>
                <CircularProgress />
            </Box>
        ) : (
            <Grid container spacing={1.5}>
                {products.map((product) => {
                    const module_id = Cookies.get('module_id')
                    if (String(product?.id) === String(module_id)) return
                    const isSelected = highlightSelected && selectedId === product.id;
                    const disabled = !product.isAvailable;

                    return (
                        <Grid
                            key={product.id}
                            item
                            xs={4}
                            onClick={() => {
                                if (disabled) return;
                                onProductClick(product);
                                handleClose();
                            }}
                            style={{ pointerEvents: disabled ? 'none' : 'auto' }}
                        >
                            <motion.div
                                whileHover={disabled ? {} : { scale: 1.05 }}
                                style={{
                                    display: 'flex',
                                    flexDirection: 'column',
                                    alignItems: 'center',
                                    justifyContent: 'center',
                                    cursor: disabled ? 'not-allowed' : 'pointer',
                                    padding: '6px',
                                    borderRadius: '10px',
                                    backgroundColor: disabled
                                        ? '#eeeeee'
                                        : isSelected
                                            ? '#e3f2fd'
                                            : '#f9f9f9',
                                    border: disabled
                                        ? '1px dashed #bbb'
                                        : isSelected
                                            ? '2px solid #2196f3'
                                            : '1px solid #eee',
                                    opacity: disabled ? 0.45 : 1,
                                    minHeight: 80,
                                    boxShadow: isSelected ? '0 0 6px rgba(33,150,243,0.4)' : 'none',
                                    transition: 'all 0.25s ease-in-out',
                                }}
                            >
                                <Box
                                    component="img"
                                    src={product.icon || '/favicon_io/android-chrome-512x512.png'}
                                    alt={product.name}
                                    sx={{
                                        width: 24,
                                        height: 26,
                                        mb: 1,
                                        objectFit: 'contain',
                                    }}
                                />

                                <Tooltip title={product.name} placement="top">
                                    <Typography
                                        variant="caption"
                                        textAlign="center"
                                        sx={{
                                            width: '100%',
                                            maxWidth: 80,
                                            whiteSpace: 'nowrap',
                                            overflow: 'hidden',
                                            textOverflow: 'ellipsis',
                                            fontSize: '0.7rem',
                                            color: disabled ? '#777' : isSelected ? '#1976d2' : 'inherit',
                                            fontWeight: isSelected ? 600 : 400,
                                        }}
                                    >
                                        {product.name}
                                    </Typography>
                                </Tooltip>
                            </motion.div>
                        </Grid>
                    );
                })}
            </Grid>
        );

    /** INLINE MODE */
    if (inline) {
        return (
            <Box
                sx={{
                    width: '100%',
                    maxHeight: 500,
                    overflowY: 'auto',
                    p: 1,
                    borderRadius: 3,
                    boxShadow: 2,
                    backgroundColor: '#fff',
                }}
            >
                {isOrg && (
                    <Box
                        sx={{
                            p: 1.2,
                            mb: 1.5,
                            borderRadius: 2,
                            background: '#e8f4ff',
                            cursor: 'pointer',
                            display: 'flex',
                            alignItems: 'center',
                            justifyContent: 'center',
                            border: '1px solid #90caf9',
                            fontWeight: 600,
                        }}
                        onClick={() => {
                            window.location.href = `${import.meta.env.VITE_AUTH_UI_BASE_URL}/org/login`;
                        }}
                    >
                        Switch to Organization Panel
                    </Box>
                )}

                {renderProductGrid()}
            </Box>
        );
    }

    /** POPOVER MODE */
    return (
        <>
            <motion.div
                whileTap={{ scale: 0.9 }}
                whileHover={{ scale: 1 }}
                style={{
                    display: 'flex',
                    justifyContent: 'center',
                    alignItems: 'center',
                    backgroundColor: iconBackgroundColor,
                    cursor: 'pointer',
                    width: '100%',
                    height: 50,
                    userSelect: 'none',
                }}
                onClick={handleOpen}
                tabIndex={0}
                role="button"
                aria-label="Open product menu"
                onKeyDown={(e: any) => {
                    if (e.key === 'Enter' || e.key === ' ') handleOpen(e as any);
                }}
            >
                {icon || <AppsIcon fontSize={size} sx={{ color: iconColor }} />}
            </motion.div>

            <Popover
                open={open}
                anchorEl={anchorEl}
                onClose={handleClose}
                anchorOrigin={{ vertical: 'bottom', horizontal: 'left' }}
                transformOrigin={{ vertical: 'top', horizontal: 'left' }}
                PaperProps={{
                    sx: {
                        width: 380,
                        maxHeight: 500,
                        overflowY: 'auto',
                        p: 1,
                        borderRadius: 3,
                        boxShadow: 4,
                    },
                }}
            >
                {isOrg && (
                    <motion.div
                        whileHover={{ scale: 1.03 }}
                        whileTap={{ scale: 0.97 }}
                        style={{ width: '100%' }}
                    >
                        <Box
                            sx={{
                                p: 1.2,
                                mb: 1.5,
                                borderRadius: 2,
                                background: '#e8f4ff',
                                cursor: 'pointer',
                                display: 'flex',
                                alignItems: 'center',
                                justifyContent: 'center',
                                border: '1px solid #90caf9',
                                fontWeight: 600,
                                transition: 'all 0.25s ease-in-out',
                                boxShadow: '0px 2px 4px rgba(0,0,0,0.08)',

                                '&:hover': {
                                    background: '#d9ecff',
                                    boxShadow: '0px 4px 10px rgba(0,0,0,0.15)',
                                },

                                '&:active': {
                                    background: '#cce4ff',
                                    boxShadow: '0px 2px 5px rgba(0,0,0,0.12)',
                                },
                            }}
                            onClick={() => {
                                window.location.href = `${import.meta.env.VITE_AUTH_UI_BASE_URL}org/`;
                            }}
                        >
                            Switch to Organization Panel
                        </Box>
                    </motion.div>
                )}

                {renderProductGrid()}
            </Popover>
        </>
    );
};

export default ProductMenuLauncher;
