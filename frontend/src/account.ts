// Who is signed in, shared by every page. Loaded once, refreshed after logging in or out.
import { useEffect, useState } from "react";
import { accounts, type Me } from "./api";

let current: Me | null = null;
let loading: Promise<Me | null> | null = null;
const listeners = new Set<(me: Me | null) => void>();

export function refreshAccount(): Promise<Me | null> {
  loading = accounts
    .me()
    .then((me) => me)
    .catch(() => null)
    .then((me) => {
      current = me;
      listeners.forEach((l) => l(me));
      return me;
    });
  return loading;
}

export function setAccount(me: Me) {
  current = me;
  listeners.forEach((l) => l(me));
}

if (typeof window !== "undefined") window.addEventListener("auth-changed", () => refreshAccount());

/** The signed-in account, or undefined while it's still loading. */
export function useMe(): Me | null | undefined {
  const [me, setMe] = useState<Me | null | undefined>(current ?? undefined);
  useEffect(() => {
    listeners.add(setMe);
    if (!current && !loading) refreshAccount();
    else if (current) setMe(current);
    return () => {
      listeners.delete(setMe);
    };
  }, []);
  return me;
}

export function useIsHost(): boolean {
  const me = useMe();
  return me?.account?.role === "host";
}
