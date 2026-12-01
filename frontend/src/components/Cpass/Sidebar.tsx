import { useMediaQuery, Box, Drawer, useTheme } from '@mui/material';
import SidebarItems, { MenuItemType } from './SidebarItems';
import Logo from '../../shared/logo/Logo';
import { useSelector, useDispatch } from 'src/store/Store';
import { hoverSidebar, toggleMobileSidebar } from 'src/store/customizer/CustomizerSlice';
import Scrollbar from 'src/components/custom-scroll/Scrollbar';
import { Profile } from './SidebarProfile/Profile';
import { AppState } from 'src/store/Store';
import dtelLogo from '/favicon_io/android-chrome-192x192.png'

interface SidebarProps {
  logo?: string;
  features?: MenuItemType[]
}

const Sidebar = ({ logo, features }: SidebarProps) => {
  const lgUp = useMediaQuery((theme: any) => theme.breakpoints.up('lg'));
  const customizer = useSelector((state: AppState) => state.customizer);
  const dispatch = useDispatch();
  const theme = useTheme();
  const toggleWidth =
    customizer.isCollapse && !customizer.isSidebarHover
      ? customizer.MiniSidebarWidth
      : customizer.SidebarWidth;

  const onHoverEnter = () => {
    if (customizer.isCollapse) {
      dispatch(hoverSidebar(true));
    }
  };

  const onHoverLeave = () => {
    dispatch(hoverSidebar(false));
  };

  const renderImagePreview = () => {
    if (!logo) return null;
    if (typeof logo !== 'string') {
      return URL.createObjectURL(logo);
    }

    const base64Patterns = {
      jpeg: /^\/9j\//, // JPEG
      png: /^iVBORw0KGgo/, // PNG
      gif: /^R0lGOD/, // GIF
      webp: /^UklGR/, // WEBP
      svg: /^PHN2Zy/, // SVG (starts with <svg> in base64)
    };

    for (const [type, pattern] of Object.entries(base64Patterns)) {
      if (pattern.test(logo)) {
        return `data:image/${type};base64,${logo}`;
      }
    }
    if (logo.startsWith('http') || logo.startsWith('/')) {
      return logo;
    }
    return null;
  };

  if (lgUp) {
    return (
      <Box
        sx={{
          width: toggleWidth,
          flexShrink: 0,
          ...(customizer.isCollapse && {
            position: 'absolute',
          }),
        }}
      >
        {/* ------------------------------------------- */}
        {/* Sidebar for desktop */}
        {/* ------------------------------------------- */}
        <Drawer
          anchor="left"
          open
          onMouseEnter={onHoverEnter}
          onMouseLeave={onHoverLeave}
          variant="permanent"
          PaperProps={{
            sx: {
              transition: theme.transitions.create('width', {
                duration: theme.transitions.duration.shortest,
              }),
              width: toggleWidth,
              boxSizing: 'border-box',
            },
          }}
        >
          {/* ------------------------------------------- */}
          {/* Sidebar Box */}
          {/* ------------------------------------------- */}
          <Box
            sx={{
              height: '100%',
            }}
          >
            {/* ------------------------------------------- */}
            {/* Logo */}
            {/* ------------------------------------------- */}
            <Box
              display="flex"
              flexDirection={'column'}
              justifyContent="center"
              gap={1}
              alignItems="center"
              pt={1.5}
              pb={1.5}
            >
              {/* <ProductMenuLauncher onProductClick={(product) => handleRedirect(product.url)} /> */}
              {!customizer.isCollapse || customizer.isSidebarHover ? (
                // <Box display={'flex'} justifyContent="center" alignItems="center" width="100%">
                <img
                  src={renderImagePreview() || dtelLogo}
                  alt="logo"
                  height={'42px'}
                  style={{ display: 'block' }}
                />
              ) : (
                <img
                  src={renderImagePreview() || dtelLogo}
                  alt="Convox Auth"
                  style={{
                    display: 'inline',
                    height: '42px',
                    borderRadius: '5px',
                    fontFamily: "'Poppins', sans-serif",
                    fontWeight: '500',
                  }}
                />
              )}
            </Box>
            <Scrollbar sx={{ height: 'calc(100% - 190px)' }}>
              {/* ------------------------------------------- */}
              {/* Sidebar Items */}
              {/* ------------------------------------------- */}
              <SidebarItems features={features} />
            </Scrollbar>
          </Box>
        </Drawer >
      </Box >
    );
  }

  return (
    <Drawer
      anchor="left"
      open={customizer.isMobileSidebar}
      onClose={() => dispatch(toggleMobileSidebar())}
      variant="temporary"
      PaperProps={{
        sx: {
          width: customizer.SidebarWidth,

          // backgroundColor:
          //   customizer.activeMode === 'dark'
          //     ? customizer.darkBackground900
          //     : customizer.activeSidebarBg,
          // color: customizer.activeSidebarBg === '#ffffff' ? '' : 'white',
          border: '0 !important',
          boxShadow: (theme) => theme.shadows[8],
        },
      }}
    >
      {/* ------------------------------------------- */}
      {/* Logo */}
      {/* ------------------------------------------- */}
      <Box
        display="flex"
        flexDirection={'column'}
        justifyContent="center"
        gap={1}
        alignItems="center"
        pt={1.5}
        pb={1.5}
      >
        {/* <ProductMenuLauncher onProductClick={(product) => handleRedirect(product.url)} /> */}
        {!customizer.isCollapse || customizer.isSidebarHover ? (
          // <Box display={'flex'} justifyContent="center" alignItems="center" width="100%">
          <img
            src={renderImagePreview() || dtelLogo}
            alt="logo"
            height={'42px'}
            style={{ display: 'block' }}
          />
        ) : (
          <img
            src={renderImagePreview() || dtelLogo}
            alt="Convox Auth"
            style={{
              display: 'inline',
              height: '42px',
              borderRadius: '5px',
              fontFamily: "'Poppins', sans-serif",
              fontWeight: '500',
            }}
          />
        )}
      </Box>
      {/* ------------------------------------------- */}
      {/* Sidebar For Mobile */}
      {/* ------------------------------------------- */}
      <SidebarItems features={features} />
    </Drawer>
  );
};

export default Sidebar;
