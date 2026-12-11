import {
  demoBaseUpdates,
  demoInitialDays,
  demoTrip,
  demoTripStyles,
} from "../../../shared/tripsync-demo-data.js";

export const demoDataEnabled = import.meta.env.VITE_ENABLE_DEMO_DATA === "1";

export const trip = demoDataEnabled ? {
  ...demoTrip,
  id: import.meta.env.VITE_TRIP_ID || demoTrip.id,
} : null;

export const initialDays = demoDataEnabled ? demoInitialDays : [];
export const tripStyles = demoTripStyles;
export const baseUpdates = demoDataEnabled ? demoBaseUpdates : [];
