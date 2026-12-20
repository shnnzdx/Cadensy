import { generationIsActive, generationPhaseText } from '../useGenerationRun.js'
import { generationOutcomeText } from '../tripContextClientError.js'

const titles = {
  blocked: 'Planning needs your attention',
  cancelled: 'Planning cancelled',
  failed: 'We couldn’t finish your itinerary',
  interrupted: 'Planning was interrupted',
  timed_out: 'Planning took too long',
}

// Only the current server-reported phase is shown. Phases may repeat or skip.
export function generationPresentation(run, starting = false) {
  if (!run) return starting ? {
    title: 'Starting your itinerary', description: 'Connecting to Cadensy.', busy: true,
  } : null
  if (generationIsActive(run)) {
    if (run.cancellation_requested) return {
      title: 'Cancelling planning', description: 'Waiting for the planning run to stop safely.', busy: true,
    }
    return {
      title: run.state === 'queued' ? 'Waiting to start'
        : run.state === 'publishing' ? 'Preparing your workspace'
          : (Object.hasOwn(generationPhaseText, run.phase) ? generationPhaseText[run.phase] : 'Working on your itinerary'),
      description: run.state === 'queued' ? 'Your request is in the planning queue.'
        : run.state === 'publishing' ? 'Making the itinerary available to your group.'
          : 'Planning can take a minute or longer. You can return to this trip and check its status.',
      busy: true,
    }
  }
  if (run.state === 'succeeded') return {
    title: 'Preparing your workspace',
    description: 'Planning finished. Waiting for the saved itinerary to become available.',
    busy: true, handoff: true,
  }
  return {
    title: Object.hasOwn(titles, run.state) ? titles[run.state] : 'Planning stopped',
    description: generationOutcomeText(run) || 'The itinerary is not available. Check its status before continuing.',
    busy: false,
  }
}

export function initialPlanningSurface({ snapshot, days, run, initialLoading }) {
  // A success event is not a Workspace. Only the authoritative snapshot can
  // unlock editing; never mount a local draft or date-only placeholders.
  if (run && (!snapshot || snapshot.initial_planning_available === true || !days.length)) return true
  return !initialLoading && (!days.length || snapshot?.initial_planning_available === true)
}
