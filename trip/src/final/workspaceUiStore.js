import { create } from 'zustand'

export const useWorkspaceUiStore = create(set => ({
  selectedActivityId: null,
  activeDayId: 'all',
  selectActivity: selectedActivityId => set({ selectedActivityId }),
  setActiveDay: activeDayId => set({ activeDayId }),
  resetWorkspace: () => set({ selectedActivityId: null, activeDayId: 'all' }),
}))
