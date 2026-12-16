import { createContext, useContext, type Context } from "react";

/** A context that has no value outside its provider, so a missing provider fails loudly. */
export function createWorkspaceContext<T>(name: string): [Context<T | null>, () => T] {
  const context = createContext<T | null>(null);
  context.displayName = name;
  function useValue(): T {
    const value = useContext(context);
    if (value === null) throw new Error(`${name} is only available inside the dashboard.`);
    return value;
  }
  return [context, useValue];
}
