import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { BrowserRouter, Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom';
import FaceSwapPage from './modules/face-swap/FaceSwapPage';
import { useFaceSwapStore } from './modules/face-swap/store';
import ShortDramaPlaceholder from './modules/placeholders/ShortDramaPlaceholder';
import VideoSwapPlaceholder from './modules/placeholders/VideoSwapPlaceholder';
import UniversePage from './modules/universe/UniversePage';
import { useUniverseStore } from './modules/universe/store';
import AppShell from './platform/AppShell';

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      refetchOnWindowFocus: false,
    },
  },
});

function StudioWorkspace() {
  const navigate = useNavigate();
  const location = useLocation();
  const applyIdentity = useFaceSwapStore((s) => s.applyIdentity);
  const inspectHistoricalTask = useFaceSwapStore((s) => s.inspectHistoricalTask);
  const setUniverseTask = useUniverseStore((s) => s.setCurrentTask);

  return (
    <AppShell
      onSelectIdentity={(ident) => {
        applyIdentity(ident);
        if (location.pathname !== '/face-swap' && location.pathname !== '/universe') {
          navigate('/universe');
        }
      }}
      onSelectTask={(task) => {
        if (task.module === 'universe') {
          setUniverseTask(task);
          navigate('/universe');
        } else if (task.module === 'face_swap') {
          inspectHistoricalTask(task);
          navigate('/face-swap');
        }
      }}
    >
      <Routes>
        <Route path="/" element={<Navigate to="/universe" replace />} />
        <Route path="/universe" element={<UniversePage />} />
        <Route path="/face-swap" element={<FaceSwapPage />} />
        <Route path="/video-swap" element={<VideoSwapPlaceholder />} />
        <Route path="/short-drama" element={<ShortDramaPlaceholder />} />
        <Route path="*" element={<Navigate to="/universe" replace />} />
      </Routes>
    </AppShell>
  );
}

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <StudioWorkspace />
      </BrowserRouter>
    </QueryClientProvider>
  );
}
