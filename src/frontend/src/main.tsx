import { QueryClientProvider } from '@tanstack/react-query'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'
import ErrorBoundary from './components/ErrorBoundary.tsx'
import { queryClient } from './api/queries.ts'
import { initGlobalDiagnostics } from './lib/diagnostics.ts'
// Remove only the retired search history and named searches.
try { localStorage.removeItem('mail-search-tools') } catch { /* Storage may be disabled. */ }
initGlobalDiagnostics()
createRoot(document.getElementById('root')!).render(<StrictMode>
    <QueryClientProvider client={queryClient}>
      <ErrorBoundary>
        <App />
      </ErrorBoundary>
    </QueryClientProvider>
  </StrictMode>,)
