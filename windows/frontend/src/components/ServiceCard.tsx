import { api } from "../api";
import { isRunning, publicUrls } from "../format";
import { useStore } from "../store";
import type { Service } from "../types";
import { Icon } from "./Icon";
import { Button, Status, Uptime, UrlRow } from "./ui";

export function PowerButton({ service }: { service: Service }) {
  const { refresh } = useStore();
  const running = isRunning(service.state);
  return (
    <Button
      icon={running ? "stop" : "play"}
      variant={running ? "default" : "primary"}
      disabled={service.state === "stopping"}
      onClick={async () => {
        await api.post(`/api/services/${service.id}/${running ? "stop" : "start"}`);
        await refresh();
      }}
    >
      {running ? "Arrêter" : "Démarrer"}
    </Button>
  );
}

export function ServiceCard({ service }: { service: Service }) {
  const { state, go } = useStore();
  const [url] = publicUrls(state, service.id);
  return (
    <article className="card service-card">
      <div className="service-title">
        <div className="service-icon">
   <Icon name={service.icon} size={22} />
        </div>
 <div>
          <h2>{service.name}</h2>
          <p>{service.description || service.kind.toUpperCase()}</p>
        </div>
        <Status state={service.state} />
      </div>
      <dl className="facts">
 <div>
          <dt>Port local</dt>
   <dd>{service.port}</dd>
        </div>
 <div>
   <dt>Actif depuis</dt>
   <dd>
     <Uptime since={service.started_at} />
          </dd>
        </div>
 <div>
          <dt>Outils</dt>
   <dd>{service.info?.tools.length ?? "—"}</dd>
        </div>
      </dl>
      {url && <UrlRow label="Public" url={url} />}
      {service.error && <p className="error-text">{service.error}</p>}
      <div className="card-actions">
        <PowerButton service={service} />
        <Button variant="ghost" icon="settings" onClick={() => go({ page: "service", id: service.id })}>
   Détails
        </Button>
      </div>
    </article>
  );
}
