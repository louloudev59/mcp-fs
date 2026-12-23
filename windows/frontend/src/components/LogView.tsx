import { useLayoutEffect, useRef } from "react";
import { formatTime } from "../format";
import { useStore } from "../store";
import type { LogEvent } from "../types";

const SOURCES: Record<LogEvent["source"], string> = {
  service: "Service",
  tunnel: "Tunnel",
  routing: "Routage",
  app: "App",
  test: "Test",
};

export function LogView({ events, follow, compact }: { events: LogEvent[]; follow?: boolean; compact?: boolean }) {
  const { state } = useStore();
  const box = useRef<HTMLDivElement>(null);
  const names = new Map(state.services.map((service) => [service.id, service.name]));
  useLayoutEffect(() => {
    if (follow && box.current) box.current.scrollTop = box.current.scrollHeight;
  }, [events, follow]);
  return (
    <div ref={box} className={`terminal ${compact ? "compact" : ""}`} tabIndex={0} aria-label="Journal">
      {events.length === 0 && <p className="muted">Aucun événement.</p>}
      {events.map((event) => (
        <div key={event.id} className={`log ${event.level}`}>
          <time>{formatTime(event.ts)}</time>
   <b>{event.level}</b>
          <span className="log-source">{(event.service_id && names.get(event.service_id)) || SOURCES[event.source]}</span>
          <span className="log-message">{event.message}</span>
 </div>
      ))}
    </div>
  );
}
