import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { api, ApiError, readLines } from "./api";
import type { AppState, LogEvent, Route } from "./types";

const MAX_LOGS = 3000;
const REFRESH_EVERY = 15_000;
const RETRY_AFTER = 2_000;

export interface Toast {
  id: number;
  kind: "success" | "error";
  text: string;
}

interface Store {
  state: AppState;
  logs: LogEvent[];
  connected: boolean;
  route: Route;
  go: (route: Route) => void;
  refresh: () => Promise<void>;
  toast: (kind: Toast["kind"], text: string) => void;
}

const Context = createContext<Store | null>(null);

export function useStore(): Store {
  const store = useContext(Context);
  if (!store) throw new Error("Store absent");
  return store;
}

export const errorText = (error: unknown) => (error instanceof Error ? error.message : String(error));

export function StoreProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<AppState | null>(null);
  const [logs, setLogs] = useState<LogEvent[]>([]);
  const [connected, setConnected] = useState(false);
  const [problem, setProblem] = useState("");
  const [route, go] = useState<Route>({ page: "dashboard" });
  const [toasts, setToasts] = useState<Toast[]>([]);
  const nextToast = useRef(0);

  const refresh = useCallback(async () => {
    try {
      setState(await api.get<AppState>("/api/state"));
      setProblem("");
    } catch (error) {
      setProblem(
 error instanceof ApiError && error.status === 401
          ? "La session locale a expiré. Rouvre l'application depuis le menu."
   : errorText(error),
      );
    }
  }, []);

  const toast = useCallback((kind: Toast["kind"], text: string) => {
    const id = nextToast.current++;
    setToasts((current) => [...current.slice(-3), { id, kind, text }]);
    setTimeout(() => setToasts((current) => current.filter((item) => item.id !== id)), 6000);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    let pendingRefresh: ReturnType<typeof setTimeout> | undefined;
    let retry: ReturnType<typeof setTimeout> | undefined;
    let pendingLogs: LogEvent[] = [];
    let frame = 0;

    const merge = (events: LogEvent[]) =>
      setLogs((current) => {
        const last = current.at(-1)?.id ?? 0;
 return [...current, ...events.filter((event) => event.id > last)].slice(-MAX_LOGS);
      });

    const onLine = (line: string) => {
      if (!line.startsWith("data: ")) return;
      const event = JSON.parse(line.slice(6));
      if (event.type === "log") {
 pendingLogs.push(event.data);
        // Regroupe les rafales de journaux pour garder une interface fluide.
        frame ||= window.setTimeout(() => {
          merge(pendingLogs);
   pendingLogs = [];
   frame = 0;
 }, 80);
      } else if (event.type === "log_cleared") {
        pendingLogs = [];
        setLogs([]);
      } else {
 clearTimeout(pendingRefresh);
        pendingRefresh = setTimeout(refresh, 120);
      }
    };

    const listen = async () => {
      try {
        await readLines("GET", "/api/events", onLine, {
          signal: controller.signal,
   onOpen: () => {
     setConnected(true);
            void refresh();
     api.get<LogEvent[]>("/api/logs?limit=1000").then(setLogs, () => undefined);
          },
        });
      } catch {
        if (!controller.signal.aborted) void refresh();
      }
      if (controller.signal.aborted) return;
      setConnected(false);
      retry = setTimeout(listen, RETRY_AFTER);
    };

    void listen();
    const interval = setInterval(refresh, REFRESH_EVERY);
    return () => {
      controller.abort();
      clearInterval(interval);
      clearTimeout(pendingRefresh);
      clearTimeout(retry);
      clearTimeout(frame);
    };
  }, [refresh]);

  if (!state) {
    return (
      <div className="splash">
 <div className="logo-mark">L</div>
        <p>{problem || "Connexion au gestionnaire…"}</p>
      </div>
    );
  }
  return (
    <Context.Provider value={{ state, logs, connected, route, go, refresh, toast }}>
      {children}
      <div className="toasts" role="status" aria-live="polite">
        {toasts.map((item) => (
          <div key={item.id} className={`toast ${item.kind}`}>
     {item.text}
          </div>
        ))}
      </div>
    </Context.Provider>
  );
}
