"use client";

import { createContext, useCallback, useContext, useEffect, useState } from "react";
import type { ReactNode } from "react";
import type { Role } from "./types";

const STORAGE_KEY = "fovea.role";

const RoleContext = createContext<{ role: Role; setRole: (role: Role) => void }>({
  role: "customer",
  setRole: () => {},
});

export function RoleProvider({ children }: { children: ReactNode }) {
  // Starts at the API's own default so the server and the first client render
  // agree; the stored role is applied once mounted.
  const [role, setRoleState] = useState<Role>("customer");

  useEffect(() => {
    const stored = window.localStorage.getItem(STORAGE_KEY);
    if (stored === "admin" || stored === "customer") setRoleState(stored);
  }, []);

  // Persisted on the switch rather than in an effect on `role`: an effect also
  // fires for the default first render, which would write "customer" over
  // whatever was stored before the read above could be applied.
  const setRole = useCallback((next: Role) => {
    setRoleState(next);
    window.localStorage.setItem(STORAGE_KEY, next);
  }, []);

  return <RoleContext.Provider value={{ role, setRole }}>{children}</RoleContext.Provider>;
}

export function useRole() {
  return useContext(RoleContext);
}
