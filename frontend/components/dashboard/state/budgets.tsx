"use client";

import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";

import { api, apiPut, errorMessage, type BudgetList, type CategoryBudget } from "@/lib/ledger";
import { useToast } from "../../toast";
import { BUDGETS_NOT_LOADED } from "../helpers";
import { createWorkspaceContext } from "./context";
import { useWorkspaceSync } from "./sync";

export type BudgetsState = {
  /** null until GET /budgets succeeds: saving replaces the stored list, so it must have loaded. */
  budgets: CategoryBudget[] | null;
  error: string;
  retry: () => void;
  save: (next: CategoryBudget[]) => Promise<void>;
  /** For callers that already saved through PUT /budgets. */
  setBudgets: (next: CategoryBudget[]) => void;
};

const [BudgetsContext, useBudgets] = createWorkspaceContext<BudgetsState>("Budgets");
export { useBudgets };

export function BudgetsProvider({ children }: { children: ReactNode }) {
  const { toast } = useToast();
  const { refreshKey } = useWorkspaceSync();
  const [budgets, setBudgets] = useState<CategoryBudget[] | null>(null);
  const [error, setError] = useState("");
  const [version, setVersion] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    setError("");
    api<BudgetList>("/budgets", { signal: controller.signal })
      .then((data) => {
        if (!controller.signal.aborted) setBudgets(data.budgets);
      })
      .catch((reason) => {
        if (!controller.signal.aborted) setError(errorMessage(reason));
      });
    return () => controller.abort();
  }, [refreshKey, version]);

  const loaded = budgets !== null;
  const save = useCallback(
    async (next: CategoryBudget[]) => {
      try {
        if (!loaded) throw new Error(BUDGETS_NOT_LOADED);
        const updated = await apiPut<BudgetList>("/budgets", { budgets: next });
        setBudgets(updated.budgets);
        toast({
          tone: "success",
          title: "Budgets saved",
          description: `Updated ${updated.budgets.length} monthly category ${updated.budgets.length === 1 ? "limit" : "limits"}.`,
        });
      } catch (reason) {
        toast({
          tone: "warning",
          title: "Could not save budgets",
          description: errorMessage(reason),
        });
        throw reason;
      }
    },
    [loaded, toast],
  );
  const retry = useCallback(() => setVersion((v) => v + 1), []);

  const value = useMemo(
    () => ({ budgets, error, retry, save, setBudgets }),
    [budgets, error, retry, save],
  );
  return <BudgetsContext value={value}>{children}</BudgetsContext>;
}
