"use client";

import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";

import {
  resolveTaxonomy,
  type CategoryMainItem,
  type CategoryTaxonomyResponse,
} from "@/lib/categories";
import { api, apiDelete, apiPut, errorMessage } from "@/lib/ledger";
import { createWorkspaceContext } from "./context";
import { useWorkspaceSync } from "./sync";

export type TaxonomyState = {
  taxonomy: CategoryMainItem[];
  isCustom: boolean;
  loaded: boolean;
  error: string;
  retry: () => void;
  save: (next: CategoryMainItem[]) => Promise<void>;
  reset: () => Promise<void>;
};

const [TaxonomyContext, useTaxonomy] = createWorkspaceContext<TaxonomyState>("Taxonomy");
export { useTaxonomy };

export function TaxonomyProvider({ children }: { children: ReactNode }) {
  const { refreshKey } = useWorkspaceSync();
  const [saved, setSaved] = useState<CategoryTaxonomyResponse | null>(null);
  const [error, setError] = useState("");
  const [version, setVersion] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    setError("");
    api<CategoryTaxonomyResponse>("/categories", { signal: controller.signal })
      .then((resp) => {
        if (!controller.signal.aborted) setSaved(resp);
      })
      .catch((reason) => {
        if (!controller.signal.aborted) setError(errorMessage(reason));
      });
    return () => controller.abort();
  }, [refreshKey, version]);

  const taxonomy = useMemo(() => resolveTaxonomy(saved?.categories ?? null), [saved]);
  const loaded = saved !== null;

  // PUT /categories replaces the saved taxonomy, so edits must start from the stored one.
  const save = useCallback(
    async (categories: CategoryMainItem[]) => {
      if (!loaded) {
        throw new Error("Your categories have not loaded yet. Retry loading them before saving.");
      }
      setSaved(await apiPut<CategoryTaxonomyResponse>("/categories", { categories }));
    },
    [loaded],
  );
  const reset = useCallback(async () => {
    setSaved(await apiDelete<CategoryTaxonomyResponse>("/categories"));
  }, []);
  const retry = useCallback(() => setVersion((v) => v + 1), []);

  const value = useMemo(
    () => ({ taxonomy, isCustom: Boolean(saved?.is_custom), loaded, error, retry, save, reset }),
    [taxonomy, saved, loaded, error, retry, save, reset],
  );
  return <TaxonomyContext value={value}>{children}</TaxonomyContext>;
}
