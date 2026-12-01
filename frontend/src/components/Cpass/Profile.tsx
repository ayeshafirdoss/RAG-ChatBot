// eslint-disable-next-line @typescript-eslint/ban-ts-comment
// @ts-ignore
import React, { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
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

import { IconMail, IconRefresh, IconRobot, IconPhone } from '@tabler/icons-react';

import ProfileImg from 'src/assets/images/profile/user-1.jpg';
import Cookies from 'js-cookie';
import { useUserStore } from 'src/zustand/useUserStore';
import { authApi } from 'src/axios/useAuthAxiosInstance';
import { useDefaultAxiosInstance } from 'src/axios/useDefaultAxiosInstance';

const Profile = () => {
  const [anchorEl2, setAnchorEl2] = useState(null);

  const axiosInstance = useDefaultAxiosInstance();

  const { user_mail, user_name, user_role } = useUserStore();

  const handleClick2 = (event: any) => {
    setAnchorEl2(event.currentTarget);
  };
  const handleClose2 = () => {
    setAnchorEl2(null);
  };

  const handleLogout = async () => {
    const refreshToken = Cookies.get('user_refresh_token')
    try {
      await axiosInstance.post('/user_mgmt/organizations/org-logout', null, {
        'headers': {
          'Authorization': `Bearer ${refreshToken}`
        }
      })
    } catch (e) {
      console.error(e)
    }
    Cookies.remove('user_access_token');
    Cookies.remove('user_refresh_token');


    window.location.href = `${import.meta.env.VITE_AUTH_UI_BASE_URL}/org/login`; // redirect to login
  }

  return (
    <Box>
      <IconButton
        size="large"
        aria-label="show 11 new notifications"
        color="inherit"
        aria-controls="msgs-menu"
        aria-haspopup="true"
        sx={{
          ...(typeof anchorEl2 === 'object' && {
            color: 'primary.main',
          }),
        }}
        onClick={handleClick2}
      >
        <Avatar
          src={ProfileImg}
          alt={ProfileImg}
          sx={{
            width: 35,
            height: 35,
          }}
        />
      </IconButton>
      {/* ------------------------------------------- */}
      {/* Message Dropdown */}
      {/* ------------------------------------------- */}
      <Menu
        id="msgs-menu"
        anchorEl={anchorEl2}
        keepMounted
        open={Boolean(anchorEl2)}
        onClose={handleClose2}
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
          <Avatar src={ProfileImg} alt={ProfileImg} sx={{ width: 95, height: 95 }} />
          <Box>
            <Typography variant="subtitle2" color="textPrimary" fontWeight={600}>
              {user_name}
            </Typography>
            <Typography variant="subtitle2" color="textSecondary">
              {user_role}
            </Typography>
            {user_mail && <Typography
              variant="subtitle2"
              color="textSecondary"
              display="flex"
              alignItems="center"
              gap={1}
            >
              <IconMail width={15} height={15} />
              {user_mail}
            </Typography>}
          </Box>
        </Stack>
        <Divider />
        <Box mt={2}>
          <Button variant="outlined" color="primary" onClick={handleLogout} fullWidth>
            Logout
          </Button>
        </Box>
      </Menu>
    </Box>
  );
};

export default Profile;
