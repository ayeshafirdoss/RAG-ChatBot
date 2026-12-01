import { Box } from '@mui/material';

const Scrollbar = ({ children, sx, ...other }) => {
  return (
    <Box sx={{ overflowY: 'auto', ...sx }} {...other}>
      {children}
    </Box>
  );
};

export default Scrollbar;
