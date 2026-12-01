import { useEffect, useState } from 'react';
import {
  Box,
  Popover,
  CircularProgress,
  Typography,
  Tooltip,
} from '@mui/material';
import AppsIcon from '@mui/icons-material/Apps';
import { motion } from 'framer-motion';
import Cookies from 'js-cookie';
import { authApi } from '../../axios/useAuthAxiosInstance';
// import { authApi } from '../../axios/authApi';
import defaultAppIcon from '../../assets/android-chrome-192x192.png';

const ProductMenuLauncher = ({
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
  const [anchorEl, setAnchorEl] = useState(null);
  const [products, setProducts] = useState(initialProducts);
  const [loading, setLoading] = useState(false);
  const [hasFetched, setHasFetched] = useState(false);
  const [isOrg, setIsOrg] = useState(false);

  const open = Boolean(anchorEl);
  const handleOpen = (event) => setAnchorEl(event.currentTarget);
  const handleClose = () => setAnchorEl(null);

  const fetchProducts = async () => {
    try {
      setLoading(true);

      // TODO: Backend integration pending. This call requires auth service to be wired.
      const response = await authApi.post('/user_mgmt/user-products');

      const { available = [], unavailable = [], user_details } = response.data;

      const formattedProducts = [
        ...available.map((product) => ({
          id: product.module_id,
          name: product.module_name,
          url: product.module_url,
          icon: product.module_icon,
          isAvailable: true,
        })),
        ...unavailable.map((product) => ({
          id: product.module_id,
          name: product.module_name,
          url: null,
          icon: product.module_icon,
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
      // TODO: Backend integration pending. Product list will load once auth API is available.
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
      <Box
        sx={{
          display: 'grid',
          gridTemplateColumns: 'repeat(3, 1fr)',
          gap: '12px',
        }}
      >
        {products.map((product) => {
          const moduleId = Cookies.get('module_id');
          if (String(product?.id) === String(moduleId)) return null;
          const isSelected = highlightSelected && selectedId === product.id;
          const disabled = !product.isAvailable;

          return (
            <Box
              key={product.id}
              onClick={() => {
                if (disabled) return;
                onProductClick(product);
                handleClose();
              }}
              sx={{ pointerEvents: disabled ? 'none' : 'auto' }}
            >
              <motion.div
                whileHover={disabled ? {} : { scale: 1.05 }}
                style={{
                  width: '100%',
                  display: 'flex',
                  flexDirection: 'column',
                  alignItems: 'center',
                  justifyContent: 'center',
                  cursor: disabled ? 'not-allowed' : 'pointer',
                  padding: '10px',
                  borderRadius: '12px',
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
                  minHeight: 100,
                  boxShadow: isSelected ? '0 0 6px rgba(33,150,243,0.4)' : 'none',
                  transition: 'all 0.25s ease-in-out',
                }}
              >
                <Box
                  sx={{
                    width: 44,
                    height: 44,
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    mb: 0.75,
                  }}
                >
                  <Box
                    component="img"
                    src={product.icon || defaultAppIcon}
                    alt={product.name}
                    sx={{
                      width: 34,
                      height: 34,
                      objectFit: 'contain',
                    }}
                  />
                </Box>

                <Tooltip title={product.name} placement="top">
                  <Typography
                    variant="caption"
                    textAlign="center"
                    sx={{
                      width: '100%',
                      maxWidth: 88,
                      whiteSpace: 'normal',
                      wordBreak: 'break-word',
                      lineHeight: 1.15,
                      minHeight: 30,
                      fontSize: '0.78rem',
                      color: disabled ? '#777' : isSelected ? '#1976d2' : 'inherit',
                      fontWeight: isSelected ? 600 : 400,
                    }}
                  >
                    {product.name}
                  </Typography>
                </Tooltip>
              </motion.div>
            </Box>
          );
        })}
      </Box>
    );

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
        onKeyDown={(event) => {
          if (event.key === 'Enter' || event.key === ' ') handleOpen(event);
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
                window.location.href = `${import.meta.env.VITE_AUTH_UI_BASE_URL}/org/`;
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
