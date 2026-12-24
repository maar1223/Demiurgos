import { useEffect, useRef } from "react";
import useSWR from "swr";
import { fetchGraphEntities } from "@/api/graph";
import type { EntityLink, GraphEntity } from "@/api/types";

interface GraphEntitiesData {
  entities: GraphEntity[];
  links: EntityLink[];
}

/**
 * World graph entities via SWR (read-only).
 *
 * Cache key: `["graph-entities", mundo]`. `refreshKey` (e.g. the open file's
 * revision) triggers a revalidation after a save without changing the key.
 */
export function useGraphEntities(
  mundo: string | undefined,
  refreshKey?: string | number,
) {
  const key = mundo ? (["graph-entities", mundo] as const) : null;

  const { data, error, isLoading, mutate } = useSWR<
    GraphEntitiesData,
    Error
  >(key, () => fetchGraphEntities(mundo!), {
    revalidateOnFocus: false,
    revalidateOnReconnect: false,
    errorRetryCount: 1,
  });

  const lastRefresh = useRef(refreshKey);
  useEffect(() => {
    if (lastRefresh.current === refreshKey) return;
    lastRefresh.current = refreshKey;
    void mutate();
  }, [refreshKey, mutate]);

  return {
    entities: data?.entities ?? [],
    links: data?.links ?? [],
    isLoading: !!key && isLoading,
    error,
    mutate,
  };
}
