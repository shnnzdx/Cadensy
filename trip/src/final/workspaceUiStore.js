import { create } from 'zustand'

export const useWorkspaceUiStore = create(set => ({
  selectedActivityId: null,
  activeDayId: 'all',
  selectActivity: selectedActivityId => set({ selectedActivityId }),
  setActiveDay: nextActiveDayId => set(state => ({
    activeDayId: typeof nextActiveDayId === 'function'
      ? nextActiveDayId(state.activeDayId)
      : nextActiveDayId,
  })),
  resetWorkspace: () => set({ selectedActivityId: null, activeDayId: 'all' }),
}))
