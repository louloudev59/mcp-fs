import { useState, useEffect } from "react";
import { api } from "../api";
import { Icon } from "../components/Icon";
import { LogView } from "../components/LogView";
import { PowerButton, ServiceCard } from "../components/ServiceCard";
import { ServiceForm } from "../components/ServiceForm";
import { Button, Card, ConfirmButton, Empty, Page, Status, Uptime, UrlRow } from "../components/ui";
import { isRunning, joinArguments, publicUrls } from "../format";
import { useStore } from "../store";
import type { Integration, Probe, Service } from "../types";

export function Services() {
  const { state } = useStore();
  const [adding, setAdding] = useState(false);
  return (
    <Page
      title="Services"
      subtitle="Serveurs MCP gérés par l'application"
      actions={<Button icon="plus" variant="primary" onClick={() => setAdding(true)}>Ajouter un service</Button>}
    >
      {state.services.length ? (
        <div className="grid">
   {state.services.map((service) => <ServiceCard key={service.id} service={service} />)}
        </div>
      ) : (
        <Empty>Ajoute un serveur STDIO en indiquant sa commande et ses arguments.</Empty>
      )}
      {adding && <ServiceForm onClose={() => setAdding(false)} />}
    </Page>
  );
}

function Checklist({ integration }: { integration: Integration }) {
  const { toast, refresh } = useStore();
  useEffect(() => {
    const timer = setInterval(() => void refresh().catch(() => undefined), 5000);
    return () => clearInterval(timer);
  }, [refresh]);
  return (
    <Card
      title="Préparation"
      actions={
 integration.actions.includes("install-addon") && (
   <Button
     onClick={async () => {
       await api.post(`/api/integrations/${integration.id}/install-addon`);
       await refresh();
       toast("success", "Add-on installé. Active-le dans les préférences de Blender.");
     }}
   >
     Installer l'add-on
          </Button>
        )
      }
    >
      <ul className="checklist">
        {integration.steps.map((step) => (
          <li key={step.label} className={step.done ? "done" : ""}>
     <i>{step.done && <Icon name="check" size={13} />}</i>
     <div>
       {step.label}
       {step.hint && <small>{step.hint}</small>}
     </div>
          </li>
 ))}
      </ul>
      <p className="muted">{integration.note}</p>
    </Card>
  );
}

function ServiceDetail({ service, integration }: { service: Service; integration?: Integration }) {
  const { state, logs, go, refresh, toast } = useStore();
  const [editing, setEditing] = useState(false);
  const running = isRunning(service.state);
  const urls = publicUrls(state, service.id);
  const events = logs.filter((event) => event.service_id === service.id).slice(-200);
  const path = `/api/services/${service.id}`;
  return (
    <Page
      title={service.name}
      subtitle={service.description}
      actions={
 <>
   <Status state={service.state} />
   <PowerButton service={service} />
          <Button icon="restart" disabled={!running} onClick={() => api.post(`${path}/restart`)}>Redémarrer</Button>
   <Button
     disabled={!running}
     onClick={async () => {
       const result = await api.post<Probe>(`${path}/test`);
toast("success", `Réponse MCP en ${result.latency_ms} ms, ${result.tools.length} outils`);
     }}
   >
     Tester
          </Button>
        </>
      }
    >
      {service.error && (
        <div className="banner error">
          <span>{service.error}</span>
          <Button variant="ghost" icon="assistant" onClick={() => go({ page: "assistant" })}>Demander un diagnostic</Button>
 </div>
      )}
      <div className="columns">
        <Card
   title="Configuration"
   actions={
     <>
       <Button variant="ghost" disabled={running} label={running ? "Arrête le service pour le modifier" : undefined} onClick={() => setEditing(true)}>Modifier</Button>
       <ConfirmButton
         onConfirm={async () => {
           await api.delete(path);
           go({ page: "services" });
    await refresh();
         }}
>
         Supprimer
       </ConfirmButton>
     </>
          }
        >
   <dl className="details">
            <dt>Transport</dt>
     <dd>{service.kind === "stdio" ? "STDIO vers Streamable HTTP" : service.kind === "sse" ? "SSE vers Streamable HTTP" : "Streamable HTTP"}</dd>
            <dt>{service.kind === "stdio" ? "Commande" : "Serveur"}</dt>
     <dd><code>{service.kind === "stdio" ? joinArguments([service.command, ...service.args]) : service.url}</code></dd>
            <dt>PID</dt>
     <dd>{service.pid ?? "—"}</dd>
     <dt>Actif depuis</dt>
     <dd><Uptime since={service.started_at} /></dd>
     <dt>Authentification</dt>
     <dd>{service.auth_required ? "Clé API exigée" : "Désactivée, accès local uniquement"}</dd>
   </dl>
        </Card>
        <Card title="Endpoints" actions={<Button variant="ghost" icon="tunnel" onClick={() => go({ page: "tunnels" })}>Gérer les tunnels</Button>}>
          <UrlRow label="Local" url={service.local_url} />
   {urls.map((url) => <UrlRow key={url} label="Public" url={url} />)}
          {!urls.length && <p className="muted">Aucun tunnel actif ne publie ce service.</p>}
        </Card>
      </div>
      {integration && <Checklist integration={integration} />}
      {service.info && (
        <Card title={`Outils (${service.info.tools.length})`}>
   <ul className="tools">
     {service.info.tools.map((tool) => (
       <li key={tool.name}>
  <code>{tool.name}</code>
  <span>{tool.description}</span>
</li>
     ))}
          </ul>
 </Card>
      )}
      <Card title="Journal du service">
 <LogView compact follow events={events} />
      </Card>
      {editing && <ServiceForm service={service} onClose={() => setEditing(false)} />}
    </Page>
  );
}

export function ServicePage({ id }: { id: string }) {
  const { state } = useStore();
  const service = state.services.find((item) => item.id === id);
  if (!service) return <Page title="Service"><Empty>Ce service n'existe plus.</Empty></Page>;
  return <ServiceDetail service={service} integration={state.integrations.find((item) => item.service_id === id)} />;
}

export function IntegrationPage({ id }: { id: string }) {
  const { state, refresh } = useStore();
  const integration = state.integrations.find((item) => item.id === id);
  if (!integration) return <Page title="Intégration"><Empty>Intégration inconnue.</Empty></Page>;
  if (integration.service_id) return <ServicePage id={integration.service_id} />;
  return (
    <Page
      title={integration.name}
      subtitle={integration.experimental ? "Intégration expérimentale" : "Intégration guidée"}
      actions={
 <Button
          icon="plus"
   variant="primary"
          onClick={async () => {
            await api.post(`/api/integrations/${integration.id}`);
     await refresh();
          }}
        >
   Ajouter ce service
 </Button>
      }
    >
      <Checklist integration={integration} />
    </Page>
  );
}
