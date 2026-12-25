import { createContext, useContext } from "react";

export const SessionInspectionContext = createContext({
  requestedSessionId: null,
  requestSessionInspection: () => {},
});

export function useSessionInspection() {
  return useContext(SessionInspectionContext);
}