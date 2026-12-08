import { useCallback, useState } from "react";

/** A short message that hides itself after 2.6 s. */
export function useToast() {
  const [toastMsg, setToastMsg] = useState<string | null>(null);
  const toast = useCallback((m: string) => {
    setToastMsg(m);
    window.setTimeout(() => setToastMsg((cur) => (cur === m ? null : cur)), 2600);
  }, []);
  return { toastMsg, toast };
}
