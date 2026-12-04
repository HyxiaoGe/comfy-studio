import { create } from 'zustand';

interface PlatformUIState {
  identitiesModalOpen: boolean;
  tasksDrawerOpen: boolean;
  computeModalOpen: boolean;
  privacyModalOpen: boolean;
  setIdentitiesModalOpen: (open: boolean) => void;
  setTasksDrawerOpen: (open: boolean) => void;
  setComputeModalOpen: (open: boolean) => void;
  setPrivacyModalOpen: (open: boolean) => void;
}

export const usePlatformUIStore = create<PlatformUIState>((set) => ({
  identitiesModalOpen: false,
  tasksDrawerOpen: false,
  computeModalOpen: false,
  privacyModalOpen: false,
  setIdentitiesModalOpen: (open) => set({ identitiesModalOpen: open }),
  setTasksDrawerOpen: (open) => set({ tasksDrawerOpen: open }),
  setComputeModalOpen: (open) => set({ computeModalOpen: open }),
  setPrivacyModalOpen: (open) => set({ privacyModalOpen: open }),
}));
