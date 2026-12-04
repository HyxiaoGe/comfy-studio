import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { BrowserRouter, Navigate, Route, Routes, useNavigate } from 'react-router-dom';
import FaceSwapPage from './modules/face-swap/FaceSwapPage';
import { useFaceSwapStore } from './modules/face-swap/store';
import ShortDramaPlaceholder from './modules/placeholders/ShortDramaPlaceholder';
import VideoSwapPlaceholder from './modules/placeholders/VideoSwapPlaceholder';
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
  const applyIdentity = useFaceSwapStore((s) => s.applyIdentity);
  const inspectHistoricalTask = useFaceSwapStore((s) => s.inspectHistoricalTask);

  return (
    <AppShell
      onSelectIdentity={(ident) => {
        applyIdentity(ident);
        navigate('/face-swap');
      }}
      onSelectTask={(task) => {
        if (task.module === 'face_swap') {
          inspectHistoricalTask(task);
          navigate('/face-swap');
        }
      }}
    >
      <Routes>
        <Route path="/" element={<Navigate to="/face-swap" replace />} />
        <Route path="/face-swap" element={<FaceSwapPage />} />
        <Route path="/video-swap" element={<VideoSwapPlaceholder />} />
        <Route path="/short-drama" element={<ShortDramaPlaceholder />} />
        <Route path="*" element={<Navigate to="/face-swap" replace />} />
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
