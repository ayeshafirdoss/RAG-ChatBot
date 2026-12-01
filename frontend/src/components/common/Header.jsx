import { AppBar, Box, IconButton, Stack, Toolbar, useMediaQuery } from '@mui/material';
import MenuIcon from '@mui/icons-material/Menu';
import { IconMoon, IconSun } from '@tabler/icons-react';
// import Notifications from './Notifications';
import ProfileMenu from './ProfileMenu';
import Navigation from './Navigation';
import ProductMenuLauncher from './ProductMenuLauncher';
import { useThemeMode } from '../../context/ThemeContext';
import { useTimezone } from '../../context/TimezoneContext';
import headerLogo from '../../assets/android-chrome-192x192.png';
import Cookies from 'js-cookie';

const buildProductRedirectUrl = (productUrl, refreshToken, moduleId) => {
  const url = new URL(productUrl, window.location.origin);
  url.searchParams.set('ref', refreshToken);
  url.searchParams.set('module_id', String(moduleId));
  return url.toString();
};

const Header = ({ sidebarOpen = false, onToggleSidebar }) => {
  const { mode, toggleMode } = useThemeMode();
  const { countryCode, countries, setCountryCode } = useTimezone();
  const lgUp = useMediaQuery((theme) => theme.breakpoints.up('lg'));

  return (
    <AppBar
      position="fixed"
      color="default"
      sx={(theme) => ({
        boxShadow: 'none',
        background: theme.palette.background.paper,
        borderBottom: `1px solid ${theme.palette.divider}`,
        zIndex: 1200,
      })}
    >
      <Toolbar sx={{ minHeight: 56, px: { xs: 1.5, sm: 2 } }}>
        <Box display="flex" alignItems="center" gap={1}>
          <IconButton
            size="small"
            color="inherit"
            aria-label={sidebarOpen ? 'Close sidebar' : 'Open sidebar'}
            onClick={onToggleSidebar}
          >
            <MenuIcon fontSize="small" />
          </IconButton>
          <img src={headerLogo} alt="ConVox logo" style={{ height: 28 }} />
        </Box>

        {lgUp ? <Navigation /> : null}

        <Box flexGrow={1} />

        <Stack spacing={0.5} direction="row" alignItems="center">
          <select
            value={countryCode}
            onChange={(e) => setCountryCode(e.target.value)}
            aria-label="Display timezone country"
            title="Times are stored in UTC and shown in the selected country timezone"
            style={{
              height: 32,
              maxWidth: 196,
              fontSize: 12,
              borderRadius: 6,
              border: '1px solid #e2e8f0',
              background: 'transparent',
              color: 'inherit',
              padding: '0 8px',
            }}
          >
            {countries.map((item) => (
              <option key={item.code} value={item.code}>
                {item.code} · {item.country} ({item.offset})
              </option>
            ))}
          </select>
          <IconButton
            size="small"
            color="inherit"
            onClick={toggleMode}
          >
            {mode === 'light' ? (
              <IconMoon size="20" stroke="1.5" />
            ) : (
              <IconSun size="20" stroke="1.5" />
            )}
          </IconButton>
          {/* <Notifications /> */}
          <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'center', width: 40, height: 40 }}>
            <ProductMenuLauncher
              onProductClick={(product) => {
                const refreshToken = Cookies.get('user_refresh_token');
                const accessToken = Cookies.get('user_access_token');
                const cookieOptions = { path: '/', sameSite: 'Lax' };

                if (!refreshToken) {
                  // TODO: Backend integration pending. Set VITE_AUTH_UI_BASE_URL to enable redirect.
                  window.location.href = `${import.meta.env.VITE_AUTH_UI_BASE_URL}/org/login`;
                  return;
                }

                Cookies.set('module_id', String(product.id), cookieOptions);
                if (accessToken) {
                  Cookies.set('user_access_token', accessToken, cookieOptions);
                }
                Cookies.set('user_refresh_token', refreshToken, cookieOptions);

                window.location.href = buildProductRedirectUrl(
                  product.url,
                  refreshToken,
                  product.id
                );
              }}
            />
          </Box>
          <ProfileMenu />
        </Stack>
      </Toolbar>
    </AppBar>
  );
};

export default Header;
