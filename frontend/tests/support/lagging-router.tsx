import { useMemo, useSyncExternalStore, type AnchorHTMLAttributes, type ReactNode } from "react";
import { vi } from "vitest";

// A stand-in for the app router in jsdom tests. Like Next.js, it learns about history writes
// (its own pushes, the page's replaceState calls, Back and Forward) a little later, in another
// task, so usePathname and useSearchParams lag behind the address bar.
export const ROUTER_LAG_MS = 40;

type Snapshot = { pathname: string; search: string };

let snapshot: Snapshot = { pathname: "/", search: "" };
const listeners = new Set<() => void>();
let nativeReplaceState: History["replaceState"] | null = null;

function readAddressBar(): Snapshot {
  return { pathname: window.location.pathname, search: window.location.search.slice(1) };
}

function publishSoon() {
  setTimeout(() => {
    snapshot = readAddressBar();
    for (const listener of listeners) listener();
  }, ROUTER_LAG_MS);
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export const router = {
  push: vi.fn((href: string) => {
    window.history.pushState(null, "", href);
    publishSoon();
  }),
  replace: vi.fn(),
  refresh: vi.fn(),
  prefetch: vi.fn(),
};

/** Opens the app at `url` with the router already in step, and starts lagging behind writes. */
export function startRouterAt(url: string) {
  nativeReplaceState ??= window.history.replaceState.bind(window.history);
  nativeReplaceState(null, "", url);
  snapshot = readAddressBar();
  const native = nativeReplaceState;
  window.history.replaceState = (data, unused, next) => {
    native(data, unused, next);
    publishSoon();
  };
  window.addEventListener("popstate", publishSoon);
}

export function stopRouter() {
  if (nativeReplaceState) window.history.replaceState = nativeReplaceState;
  window.removeEventListener("popstate", publishSoon);
  listeners.clear();
  router.push.mockClear();
}

export const navigationMock = {
  usePathname: () =>
    useSyncExternalStore(
      subscribe,
      () => snapshot.pathname,
      () => snapshot.pathname,
    ),
  useSearchParams: () => {
    const search = useSyncExternalStore(
      subscribe,
      () => snapshot.search,
      () => snapshot.search,
    );
    return useMemo(() => new URLSearchParams(search), [search]);
  },
  useRouter: () => router,
};

type LinkProps = AnchorHTMLAttributes<HTMLAnchorElement> & { href: string; children: ReactNode };

/** next/link without prefetching: a click pushes the href through the lagging router. */
export function MockLink({ href, children, ...rest }: LinkProps) {
  return (
    <a
      href={href}
      {...rest}
      onClick={(event) => {
        event.preventDefault();
        router.push(href);
      }}
    >
      {children}
    </a>
  );
}
