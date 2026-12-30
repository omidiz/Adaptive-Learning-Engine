import { useCallback, useEffect, useState } from "react";

/** Load data on mount and whenever `load` changes; `reload` keeps showing the old data. */
export function useLoad<T>(load: () => Promise<T>) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<unknown>(null);
  const reload = useCallback(async () => {
    try {
      setData(await load());
      setError(null);
    } catch (e) {
      setError(e);
    }
  }, [load]);
  useEffect(() => void reload(), [reload]);
  return { data, error, reload };
}
