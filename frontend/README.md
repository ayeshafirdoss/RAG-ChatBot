# React Frontend for LiveKit Call Management

This is the React.js frontend application for managing outgoing calls through the LiveKit API.

## Features

- **Dashboard**: Real-time system metrics and campaign overview
- **Single Call**: Initiate individual outbound calls
- **Bulk Calls**: Initiate multiple calls at once
- **Campaigns**: Manage outbound calling campaigns
- **Mobile Numbers**: Upload and manage mobile number lists
- **Call History**: View and filter call records

## Setup

1. Install dependencies:
```bash
npm install
```

2. Create a `.env` file based on `.env.example`:
```bash
cp .env.example .env
```

3. Update `.env` with your API configuration:
```
VITE_API_URL=http://localhost:8001
VITE_API_KEY=your_api_key_here
```

4. Start the development server:
```bash
npm run dev
```

## Build for Production

```bash
npm run build
```

The built files will be in the `dist` directory.

## Project Structure

```
src/
├── components/     # Reusable UI components
├── pages/         # Page components
├── services/      # API service functions
├── hooks/         # Custom React hooks
├── context/       # React context providers
├── utils/         # Utility functions
└── styles/        # Global styles
```

## Technologies Used

- React 18+
- React Router v6
- Tailwind CSS
- React Query (TanStack Query)
- Axios
- React Hot Toast
- Heroicons
