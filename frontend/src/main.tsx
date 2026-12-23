import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { RouterProvider } from 'react-router-dom';
import '@/styles/tokens.css';
import '@/styles/globals.css';
import { AppProviders } from '@/app/providers';
import { router } from '@/app/router';
import { AppErrorBoundary } from '@/components/states/AppErrorBoundary';
import { installErrorReporting } from '@/lib/errorReporting';

installErrorReporting();

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <AppErrorBoundary>
      <AppProviders>
        <RouterProvider router={router} />
      </AppProviders>
    </AppErrorBoundary>
  </StrictMode>,
);
