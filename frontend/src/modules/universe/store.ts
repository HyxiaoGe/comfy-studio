import { create } from 'zustand';
import type { AspectChoice, GenderStyle, TaskItem } from '../../api/types';

interface UniverseState {
  mode: 'preset' | 'custom';
  selectedThemeId: string;
  customPrompt: string;
  genderStyle: GenderStyle;
  aspectRatio: AspectChoice;
  cinemaLetterbox: boolean;
  enableSubtitle: boolean;
  customSubtitleZh: string;
  currentTask: TaskItem | null;

  setMode: (m: 'preset' | 'custom') => void;
  selectTheme: (themeId: string, defaultAspect?: AspectChoice) => void;
  setCustomPrompt: (p: string) => void;
  setGenderStyle: (g: GenderStyle) => void;
  setAspectRatio: (a: AspectChoice) => void;
  setCinemaLetterbox: (v: boolean) => void;
  setEnableSubtitle: (v: boolean) => void;
  setCustomSubtitleZh: (s: string) => void;
  setCurrentTask: (t: TaskItem | null) => void;
}

export const useUniverseStore = create<UniverseState>((set) => ({
  mode: 'preset',
  selectedThemeId: 'hk_90s_cinema',
  customPrompt: '',
  genderStyle: 'female',
  aspectRatio: 'cinema',
  cinemaLetterbox: true,
  enableSubtitle: true,
  customSubtitleZh: '',
  currentTask: null,

  setMode: (mode) => set({ mode }),
  selectTheme: (selectedThemeId, defaultAspect) =>
    set((state) => ({
      mode: 'preset',
      selectedThemeId,
      aspectRatio: defaultAspect ?? state.aspectRatio,
    })),
  setCustomPrompt: (customPrompt) => set({ customPrompt }),
  setGenderStyle: (genderStyle) => set({ genderStyle }),
  setAspectRatio: (aspectRatio) => set({ aspectRatio }),
  setCinemaLetterbox: (cinemaLetterbox) => set({ cinemaLetterbox }),
  setEnableSubtitle: (enableSubtitle) => set({ enableSubtitle }),
  setCustomSubtitleZh: (customSubtitleZh) => set({ customSubtitleZh }),
  setCurrentTask: (currentTask) => set({ currentTask }),
}));
