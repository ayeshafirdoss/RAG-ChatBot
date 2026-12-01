import { useEffect, useState } from 'react';
import {
  Box,
  Menu,
  Avatar,
  Typography,
  Divider,
  Button,
  IconButton,
  Stack,
} from '@mui/material';
import { IconMail } from '@tabler/icons-react';
import Cookies from 'js-cookie';
import api from '../../services/api';
import { useUserStore } from '../../zustand/useUserStore';
import { useDefaultAxiosInstance } from '../../axios/useDefaultAxiosInstance';
import profileImg from '../../assets/user-1.jpg';

const ProfileMenu = () => {
  const [anchorEl, setAnchorEl] = useState(null);
  const axiosInstance = useDefaultAxiosInstance();
  const { user_mail, user_name, user_role } = useUserStore();

  useEffect(() => {
    const accessToken = Cookies.get('user_access_token');
    if (!accessToken) {
      window.location.href = `${import.meta.env.VITE_AUTH_UI_BASE_URL}/org/login`;
    }
  }, []);

  const handleClick = (event) => {
    setAnchorEl(event.currentTarget);
  };

  const handleClose = () => {
    setAnchorEl(null);
  };

  const handleLogout = async () => {
    try {
      try {
        await api.post('/api/v1/auth/logout');
      } catch (err) {
        console.error('Backend logout cleanup failed', err);
      }
      // Let interceptor attach access token automatically
      // await axiosInstance.post('/user_mgmt/organizations/org-logout');
      const refreshToken = Cookies.get('user_refresh_token')
      Cookies.remove('user_refresh_token');
      Cookies.remove('user_access_token');
      const response = await axiosInstance.post('/user_mgmt/organizations/org-logout', null, {
        'headers': {
          'Authorization': `Bearer ${refreshToken}`
        }
      });
      if (response.status === 200) {
        window.location.href = `${import.meta.env.VITE_AUTH_UI_BASE_URL}/org/login`
      } else {
        alert('Logout failed: ' + response.statusText);
      }
      } catch (error) {
      console.error('Logout failed:', error);
    }
  };

  return (
    <Box>
      <IconButton
        size="large"
        aria-label="user profile"
        color="inherit"
        aria-controls="profile-menu"
        aria-haspopup="true"
        sx={{
          ...(Boolean(anchorEl) && {
            color: 'primary.main',
          }),
        }}
        onClick={handleClick}
      >
        <Avatar
          src={profileImg}
          alt="User profile"
          sx={{ width: 35, height: 35 }}
        />
      </IconButton>

      <Menu
        id="profile-menu"
        anchorEl={anchorEl}
        keepMounted
        open={Boolean(anchorEl)}
        onClose={handleClose}
        anchorOrigin={{ horizontal: 'right', vertical: 'bottom' }}
        transformOrigin={{ horizontal: 'right', vertical: 'top' }}
        sx={{
          '& .MuiMenu-paper': {
            width: '360px',
            p: 4,
          },
        }}
      >
        <Typography variant="h5">User Profile</Typography>

        <Stack direction="row" py={3} spacing={2} alignItems="center">
          <Avatar
            src={profileImg}
            alt="User profile"
            sx={{ width: 95, height: 95 }}
          />
          <Box>
            <Typography variant="subtitle2" color="textPrimary" fontWeight={600}>
              {user_name || 'User'}
            </Typography>

            <Typography variant="subtitle2" color="textSecondary">
              {user_role || 'Role'}
            </Typography>

            {user_mail && (
              <Typography
                variant="subtitle2"
                color="textSecondary"
                display="flex"
                alignItems="center"
                gap={1}
              >
                <IconMail width={15} height={15} />
                {user_mail}
              </Typography>
            )}
          </Box>
        </Stack>

        <Divider />

        <Box mt={2}>
          <Button
            variant="outlined"
            color="primary"
            onClick={handleLogout}
            fullWidth
          >
            Logout
          </Button>
        </Box>
      </Menu>
    </Box>
  );
};

export default ProfileMenu;
