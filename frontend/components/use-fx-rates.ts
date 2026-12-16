"use client";

import { useEffect, useState } from "react";

import { api, errorMessage, parseFxRates, type FxRatesResponse } from "@/lib/ledger";
import { useToast } from "./toast";

export function useFxRates(enabled = true): Record<string, number> | undefined {
  const { toast } = useToast();
  const [rates, setRates] = useState<Record<string, number>>();

  useEffect(() => {
    if (!enabled) return;
    const controller = new AbortController();
    api<FxRatesResponse>("/fx", { signal: controller.signal })
      .then((data) => {
        if (!controller.signal.aborted) setRates(parseFxRates(data));
      })
      .catch((error) => {
        if (controller.signal.aborted) return;
        toast({
          tone: "warning",
          title: "Exchange rates unavailable",
          description: `${errorMessage(error)} Showing the built-in reference rates.`,
        });
      });
    return () => controller.abort();
  }, [enabled, toast]);

  return rates;
}
