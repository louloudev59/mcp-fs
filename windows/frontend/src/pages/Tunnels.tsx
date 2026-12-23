import { useState } from "react";
import { api } from "../api";
import { Button, Card, ConfirmButton, Empty, Field, Modal, Page, Status, Toggle, UrlRow } from "../components/ui";
import { formatDate, isRunning } from "../format";
import { useStore } from "../store";
import type { Tunnel } from "../types";

function TunnelForm({ onClose }: { onClose: () => void }) {
  const { state, refresh, toast } = useStore();
  const [provider, setProvider] = useState(state.tunnel_providers[0]);
  const [form, setForm] = useState({ name: "", service_id: "", hostname: "", secret: "", autostart: false });
  const service = state.services.find((item) => item.id === form.service_id);
  return (
    <Modal title="Créer un tunnel" onClose={onClose}>
      <div className="form-grid">
        <Field label="Fournisseur">
   <select value={provider.id} onChange={(event) => setProvider(state.tunnel_providers.find((item) => item.id === event.target.value)!)}>
     {state.tunnel_providers.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}
   </select>
        </Field>
        <Field label="Nom">
   <input placeholder={provider.label} value={form.name} onChange={(event) => setForm({ ...form, name: event.target.value })} />
        </Field>
 <div className="wide">
   <Field label="Destination" hint={`Port local à publier : ${service?.port ?? state.router_port}`}>
     <select value={form.service_id} onChange={(event) => setForm({ ...form, service_id: event.target.value })}>
       <option value="">Tous les services protégés (routeur commun)</option>
       {state.services.filter((item) => item.auth_required).map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
     </select>
   </Field>
 </div>
        {provider.id !== "cloudflare-quick" && (
   <Field label="Nom d'hôte" hint={provider.needs_hostname ? "Obligatoire" : "Facultatif : domaine attribué à ton compte"}>
     <input className="mono" placeholder="mcp.mon-domaine.fr" value={form.hostname} onChange={(event) => setForm({ ...form, hostname: event.target.value })} />
   </Field>
        )}
        {provider.secret_label && (
   <Field label={provider.secret_label} hint="Stocké dans le Gestionnaire d'identification. Laisse vide pour garder un authtoken ngrok déjà enregistré.">
     <input type="password" autoComplete="off" value={form.secret} onChange={(event) => setForm({ ...form, secret: event.target.value })} />
          </Field>
 )}
        <div className="wide">
   <p className="muted">{provider.note}</p>
          <Toggle label="Lancer avec le gestionnaire" checked={form.autostart} onChange={(autostart) => setForm({ ...form, autostart })} />
        </div>
      </div>
      <div className="form-actions">
        <Button variant="ghost" onClick={onClose}>Annuler</Button>
        <Button
          variant="primary"
   onClick={async () => {
     await api.post("/api/tunnels", {
       ...form,
       provider: provider.id,
       hostname: provider.id === "cloudflare-quick" ? "" : form.hostname,
       secret: provider.secret_label ? form.secret : "",
     });
     await refresh();
     toast("success", "Tunnel créé");
     onClose();
          }}
        >
   Créer
        </Button>
      </div>
    </Modal>
  );
}

function SecretForm({ tunnel, label, onClose }: { tunnel: Tunnel; label: string; onClose: () => void }) {
  const { toast } = useStore();
  const [value, setValue] = useState("");
  return (
    <Modal title={label} onClose={onClose}>
      <Field label="Nouvelle valeur" hint="Prise en compte au prochain démarrage du tunnel">
        <input type="password" autoComplete="off" autoFocus value={value} onChange={(event) => setValue(event.target.value)} />
      </Field>
      <div className="form-actions">
        <Button
   variant="primary"
   disabled={!value}
          onClick={async () => {
     await api.put(`/api/tunnels/${tunnel.id}/secret`, { value });
     toast("success", "Identifiant enregistré");
     onClose();
   }}
 >
          Enregistrer
        </Button>
      </div>
    </Modal>
  );
}

function TunnelCard({ tunnel }: { tunnel: Tunnel }) {
  const { state, refresh, toast } = useStore();
  const [editing, setEditing] = useState(false);
  const running = isRunning(tunnel.state);
  const provider = state.tunnel_providers.find((item) => item.id === tunnel.provider);
  const name = (id: string | null) => state.services.find((service) => service.id === id)?.name ?? "Routeur commun";
  const act = async (action: string) => {
    await api.post(`/api/tunnels/${tunnel.id}/${action}`);
    await refresh();
  };
  return (
    <Card title={tunnel.name} actions={<Status state={tunnel.state} />}>
      <dl className="details">
 <dt>Fournisseur</dt>
        <dd>{tunnel.provider_label}</dd>
        <dt>Destination</dt>
        <dd>{name(tunnel.service_id)}, port {tunnel.port}</dd>
        <dt>Démarré le</dt>
        <dd>{formatDate(tunnel.started_at)}</dd>
      </dl>
      {tunnel.endpoints.map((endpoint) => <UrlRow key={endpoint.url} label={name(endpoint.service_id)} url={endpoint.url} />)}
      {tunnel.error && <p className="error-text">{tunnel.error}</p>}
      <div className="card-actions">
 <Button icon={running ? "stop" : "play"} variant={running ? "default" : "primary"} disabled={tunnel.state === "stopping"} onClick={() => act(running ? "stop" : "start")}>
   {running ? "Arrêter" : "Démarrer"}
 </Button>
        <Button icon="restart" variant="ghost" label="Redémarrer" disabled={!running} onClick={() => act("restart")} />
 <Button
          disabled={!tunnel.url}
          onClick={async () => {
            const result = await api.post<{ ok: boolean; message: string }>(`/api/tunnels/${tunnel.id}/test`);
            toast(result.ok ? "success" : "error", result.message);
   }}
        >
          Tester
        </Button>
        {provider?.secret_label && <Button variant="ghost" icon="key" onClick={() => setEditing(true)}>Identifiant</Button>}
 <ConfirmButton
          onConfirm={async () => {
     await api.delete(`/api/tunnels/${tunnel.id}`);
            await refresh();
          }}
        >
   Supprimer
 </ConfirmButton>
      </div>
      {editing && provider && <SecretForm tunnel={tunnel} label={provider.secret_label} onClose={() => setEditing(false)} />}
    </Card>
  );
}

export function Tunnels() {
  const { state, refresh, toast } = useStore();
  const [adding, setAdding] = useState(false);
  const cloudflared = state.tunnel_providers.some((item) => item.id.startsWith("cloudflare") && item.installed);
  return (
    <Page
      title="Tunnels"
      subtitle="Accès distant, toujours protégé par une clé API"
      actions={<Button icon="plus" variant="primary" onClick={() => setAdding(true)}>Créer un tunnel</Button>}
    >
      <Card title="Fournisseurs">
        <div className="providers">
   {state.tunnel_providers.map((provider) => (
     <div key={provider.id}>
<strong>{provider.label}</strong>
<span className={`status ${provider.installed ? "active" : "stopped"}`}><i />{provider.installed ? "Installé" : "Non installé"}</span>
       <small>{provider.note}</small>
            </div>
   ))}
        </div>
        {!cloudflared && (
          <Button
            onClick={async () => {
       const { version } = await api.post<{ version: string }>("/api/cloudflared");
       await refresh();
       toast("success", `cloudflared ${version} est installé`);
     }}
          >
     Installer cloudflared (version officielle vérifiée)
          </Button>
        )}
 {!state.tunnel_providers.find((item) => item.id === "ngrok")?.installed && (
   <p className="muted">Pour ngrok, installe l'agent officiel depuis ngrok.com/download, puis reviens ici.</p>
 )}
      </Card>
      {state.tunnels.length ? (
        <div className="grid wide-cards">{state.tunnels.map((tunnel) => <TunnelCard key={tunnel.id} tunnel={tunnel} />)}</div>
      ) : (
 <Empty>Aucun tunnel. Tes services restent accessibles uniquement sur ce PC.</Empty>
      )}
      {adding && <TunnelForm onClose={() => setAdding(false)} />}
    </Page>
  );
}
