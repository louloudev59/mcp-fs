import { useDeferredValue, useMemo, useState } from "react";
import { api } from "../api";
import { LogView } from "../components/LogView";
import { Button, ConfirmButton, Page, Toggle } from "../components/ui";
import { copyText, formatTime } from "../format";
import { useStore } from "../store";
import type { Level, LogEvent } from "../types";

const FILTERS = ["Tout", "Roblox", "Blender", "Tunnel", "Routage", "App", "Tests", "Erreurs"] as const;
const SOURCES: Partial<Record<(typeof FILTERS)[number], LogEvent["source"]>> = {
  Tunnel: "tunnel",
  Routage: "routing",
  App: "app",
  Tests: "test",
};
const LEVELS: Level[] = ["DEBUG", "INFO", "SUCCESS", "WARNING", "ERROR"];

export function Journal() {
  const { state, logs, toast } = useStore();
  const [filter, setFilter] = useState<(typeof FILTERS)[number]>("Tout");
  const [serviceId, setServiceId] = useState("");
  const [level, setLevel] = useState("");
  const [search, setSearch] = useState("");
  const [follow, setFollow] = useState(true);
  const query = useDeferredValue(search.trim().toLowerCase());

  const integrationService = (id: string) => state.integrations.find((item) => item.id === id)?.service_id;
  const roblox = integrationService("roblox");
  const blender = integrationService("blender");
  const events = useMemo(
    () =>
      logs.filter((event) => {
        if (filter === "Roblox" && (!roblox || event.service_id !== roblox)) return false;
        if (filter === "Blender" && (!blender || event.service_id !== blender)) return false;
        if (filter === "Erreurs" && event.level !== "ERROR") return false;
 if (SOURCES[filter] && event.source !== SOURCES[filter]) return false;
        if (serviceId && event.service_id !== serviceId) return false;
        if (level && event.level !== level) return false;
 return !query || event.message.toLowerCase().includes(query);
      }),
    [logs, filter, serviceId, level, query, roblox, blender],
  );

  return (
    <Page
      title="Journal"
      subtitle={`${events.length} événement${events.length > 1 ? "s" : ""} affiché${events.length > 1 ? "s" : ""}`}
      actions={
 <>
   <Toggle label="Défilement automatique" checked={follow} onChange={setFollow} />
   <Button
     icon="copy"
     disabled={!events.length}
            onClick={async () => {
       await copyText(events.map((event) => `${formatTime(event.ts)} ${event.level} [${event.source}] ${event.message}`).join("\n"));
toast("success", "Journal copié");
     }}
   >
     Copier
   </Button>
   <ConfirmButton onConfirm={() => api.delete("/api/logs")}>Vider</ConfirmButton>
 </>
      }
    >
      <div className="log-toolbar">
        <div className="chips">
   {FILTERS.map((item) => (
     <button key={item} className={item === filter ? "current" : ""} aria-pressed={item === filter} onClick={() => setFilter(item)}>{item}</button>
   ))}
        </div>
 <select aria-label="Service" value={serviceId} onChange={(event) => setServiceId(event.target.value)}>
          <option value="">Tous les services</option>
          {state.services.map((service) => <option key={service.id} value={service.id}>{service.name}</option>)}
        </select>
        <select aria-label="Niveau" value={level} onChange={(event) => setLevel(event.target.value)}>
          <option value="">Tous les niveaux</option>
          {LEVELS.map((item) => <option key={item}>{item}</option>)}
        </select>
        <input type="search" aria-label="Rechercher" placeholder="Rechercher…" value={search} onChange={(event) => setSearch(event.target.value)} />
      </div>
      <LogView events={events} follow={follow} />
    </Page>
  );
}
