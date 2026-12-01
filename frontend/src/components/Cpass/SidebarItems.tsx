// eslint-disable-next-line @typescript-eslint/ban-ts-comment
// @ts-ignore
import React, { useEffect, useState } from 'react';
import Menuitems from './MenuItems';
import { useLocation } from 'react-router';
import { Box, List, useMediaQuery } from '@mui/material';
import { useSelector, useDispatch } from 'src/store/Store';
import { toggleMobileSidebar } from 'src/store/customizer/CustomizerSlice';
import NavItem from './NavItem';
import NavCollapse from './NavCollapse';
import NavGroup from './NavGroup/NavGroup';
import { AppState } from 'src/store/Store';
import { authApi } from 'src/axios/useAuthAxiosInstance';
import { useUserStore } from 'src/zustand/useUserStore';
import Cookies from 'js-cookie';
import Spinner from 'src/views/spinner/Spinner';

export type MenuItemType = {
  id: string;
  title: string;
  icon: string;
  href?: string;
}

interface SidebarItemsProps {
  features?: MenuItemType[]
}

const SidebarItems = ({ features }: SidebarItemsProps) => {
  const { pathname } = useLocation();
  const pathDirect = pathname;
  const pathWithoutLastPart = pathname.slice(0, pathname.lastIndexOf('/'));
  const customizer = useSelector((state: AppState) => state.customizer);
  const serviceState = useSelector((state: AppState) => state.serviceReducer);
  const lgUp = useMediaQuery((theme: any) => theme.breakpoints.up('lg'));
  const hideMenu: any = lgUp ? customizer.isCollapse && !customizer.isSidebarHover : '';

  const dispatch = useDispatch();


  if (!features) {
    return <Spinner />
  }

  console.log(pathDirect, hideMenu, features)

  return (
    <Box sx={{ px: 1 }}>
      <List sx={{ pt: 0 }} className="sidebarNav">
        {features.map((item) => {
          return (
            <NavItem item={item} key={item.id} pathDirect={pathDirect} hideMenu={hideMenu}
              onClick={() => dispatch(toggleMobileSidebar())} />
          );

        })}
      </List>
    </Box>
  );
};
export default SidebarItems;

