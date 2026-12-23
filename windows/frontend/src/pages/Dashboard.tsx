import { api } from "../api";
import { LogView } from "../components/LogView";
import { ServiceCard } from "../components/ServiceCard";
import { Button, Card, Empty, Page } from "../components/ui";
import { isRunning } from "../format";
import { useStore } from "../store";

function Metric({ label, value, tone = "" }: { label: string; value: string | number; tone?: string }) {
  return (
    <div className="metric">
      <span>{label}</span>
      <strong className={tone}>{value}</strong>
    </div>
  );
}

export function Dashboard() {
  const { state, logs, go, refresh } = useStore();
  const active = state.services.filter((service) => service.state === "active").length;
  const anyRunning = state.services.some((service) => isRunning(service.state));
  const all = async (action: "start" | "stop") => {
    await api.post(`/api/services/all/${action}`);
    await refresh();
  };
  return (
    <Page
      title="Tableau de bord"
      subtitle="État réel de tes serveurs MCP et de leurs accès"
      actions={
        <>
   <Button icon="stop" disabled={!anyRunning} onClick={() => all("stop")}>Tout arrêter</Button>
          <Button icon="play" variant="primary" disabled={!state.services.length} onClick={() => all("start")}>Tout démarrer</Button>
        </>
      }
    >
      <div className="metrics">
        <Metric label="Serveurs MCP" value={state.services.length} />
        <Metric label="Serveurs actifs" value={active} tone={active ? "good" : ""} />
        <Metric label="Tunnels actifs" value={state.tunnels.filter((tunnel) => tunnel.state === "active").length} />
 <Metric label="Clients récents (5 min)" value={state.active_clients} />
        <Metric label={state.ai.label} value={state.ai.configured ? "Compte lié" : "Compte non lié"} />
      </div>
      {state.services.length ? (
        <div className="grid">
   {state.services.map((service) => <ServiceCard key={service.id} service={service} />)}
        </div>
      ) : (
        <Empty>
   <p>Aucun serveur MCP pour l'instant.</p>
          <div className="actions">
     <Button variant="primary" onClick={() => go({ page: "integration", id: "blender" })}>Configurer Blender</Button>
     <Button onClick={() => go({ page: "services" })}>Ajouter un autre service</Button>
   </div>
        </Empty>
      )}
      <Card title="Derniers événements" actions={<Button variant="ghost" onClick={() => go({ page: "journal" })}>Ouvrir le journal</Button>}>
        <LogView compact events={logs.filter((event) => event.level !== "DEBUG").slice(-8)} />
      </Card>
    </Page>
  );
}
