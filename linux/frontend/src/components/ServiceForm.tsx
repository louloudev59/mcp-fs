import { useState } from "react";
import { api } from "../api";
import { joinArguments, splitArguments } from "../format";
import { useStore } from "../store";
import type { Kind, Service, ServiceConfig } from "../types";
import { Button, Field, Modal, Toggle } from "./ui";

const BLANK: ServiceConfig = {
  name: "", description: "", icon: "server", kind: "stdio", command: "", args: [], cwd: "", env: {},
  secret_env: [], url: "", port: null, endpoint: "/mcp", auth_required: true, autostart: false, auto_restart: true,
};

function parseEnvironment(text: string): Record<string, string> {
  const result: Record<string, string> = {};
  for (const line of text.split("\n").filter((item) => item.trim())) {
    const separator = line.indexOf("=");
    if (separator < 1) throw new Error(`Variable invalide : ${line}. Format attendu : NOM=valeur`);
    result[line.slice(0, separator).trim()] = line.slice(separator + 1);
  }
  return result;
}

export function ServiceForm({ service, onClose }: { service?: Service; onClose: () => void }) {
  const { refresh, toast, go } = useStore();
  const [form, setForm] = useState<ServiceConfig>(service ?? BLANK);
  const [args, setArgs] = useState(joinArguments(form.args));
  const [environment, setEnvironment] = useState(
    Object.entries(form.env).map(([name, value]) => `${name}=${value}`).join("\n"),
  );
  const [secrets, setSecrets] = useState(form.secret_env.map((name) => ({ name, value: "" })));
  const [authorization, setAuthorization] = useState("");
  // Conservé si l'enregistrement d'un secret échoue, pour ne pas créer le service deux fois.
  const [createdId, setCreatedId] = useState(service?.id);

  const set = <K extends keyof ServiceConfig>(key: K, value: ServiceConfig[K]) => setForm({ ...form, [key]: value });

  const save = async () => {
    const named = secrets.filter((secret) => secret.name.trim());
    const body = {
      name: form.name, description: form.description, kind: form.kind, command: form.command, cwd: form.cwd,
      url: form.url, port: form.port, endpoint: form.endpoint, auth_required: form.auth_required,
      autostart: form.autostart, auto_restart: form.auto_restart,
      args: splitArguments(args),
      env: parseEnvironment(environment),
      secret_env: named.map((secret) => secret.name.trim()),
    };
    const saved = createdId
      ? await api.patch<Service>(`/api/services/${createdId}`, body)
      : await api.post<Service>("/api/services", body);
    setCreatedId(saved.id);
    for (const secret of named.filter((item) => item.value)) {
      await api.put(`/api/services/${saved.id}/secret`, { variable: secret.name.trim(), value: secret.value });
    }
    if (form.kind !== "stdio" && authorization) {
      await api.put(`/api/services/${saved.id}/secret`, { variable: null, value: authorization });
    }
    await refresh();
    toast("success", "Service enregistré");
    onClose();
    if (!service) go({ page: "service", id: saved.id });
  };

  return (
    <Modal title={service ? `Modifier ${service.name}` : "Ajouter un service"} onClose={onClose}>
      <div className="form-grid">
        <Field label="Nom">
          <input value={form.name} onChange={(event) => set("name", event.target.value)} autoFocus />
        </Field>
        <Field label="Type">
          <select value={form.kind} onChange={(event) => set("kind", event.target.value as Kind)}>
     <option value="stdio">STDIO (commande locale)</option>
     <option value="http">Streamable HTTP</option>
     <option value="sse">SSE (ancien transport)</option>
          </select>
        </Field>
        <div className="wide">
   <Field label="Description">
     <input value={form.description} onChange={(event) => set("description", event.target.value)} />
          </Field>
        </div>
        {form.kind === "stdio" ? (
   <>
     <Field label="Commande" hint="Exemples : npx, uvx, python3 ou un chemin complet">
<input className="mono" value={form.command} onChange={(event) => set("command", event.target.value)} />
     </Field>
     <Field label="Arguments" hint="Utilise des guillemets autour des espaces">
<input className="mono" value={args} onChange={(event) => setArgs(event.target.value)} />
     </Field>
     <div className="wide">
       <Field label="Répertoire de travail" hint="Dossier personnel par défaut">
         <input className="mono" value={form.cwd} onChange={(event) => set("cwd", event.target.value)} />
</Field>
     </div>
     <div className="wide">
       <Field label="Variables d'environnement" hint="Une par ligne : NOM=valeur. Mets les jetons dans les variables secrètes.">
  <textarea className="mono" rows={3} value={environment} onChange={(event) => setEnvironment(event.target.value)} />
       </Field>
     </div>
     <div className="wide secrets">
<span className="field-label">Variables secrètes, stockées dans le trousseau</span>
       {secrets.map((secret, index) => {
         const change = (values: Partial<typeof secret>) =>
           setSecrets(secrets.map((item, position) => (position === index ? { ...item, ...values } : item)));
  return (
    <div key={index} className="secret-row">
      <input className="mono" placeholder="NOM" aria-label="Nom de la variable" value={secret.name} onChange={(event) => change({ name: event.target.value })} />
      <input type="password" autoComplete="off" aria-label="Valeur secrète" placeholder={service ? "Inchangée si vide" : "Valeur"} value={secret.value} onChange={(event) => change({ value: event.target.value })} />
      <Button icon="trash" variant="ghost" label="Retirer" onClick={() => setSecrets(secrets.filter((_, position) => position !== index))} />
           </div>
  );
       })}
       <Button icon="plus" variant="ghost" onClick={() => setSecrets([...secrets, { name: "", value: "" }])}>
         Ajouter une variable secrète
       </Button>
     </div>
   </>
        ) : (
   <>
     <div className="wide">
       <Field label="URL du serveur MCP">
  <input className="mono" placeholder="http://127.0.0.1:3000/mcp" value={form.url} onChange={(event) => set("url", event.target.value)} />
       </Field>
     </div>
     <div className="wide">
       <Field label="En-tête Authorization" hint={service ? "Inchangé si vide" : "Facultatif. Exemple : Bearer suivi du jeton"}>
  <input type="password" autoComplete="off" value={authorization} onChange={(event) => setAuthorization(event.target.value)} />
       </Field>
            </div>
   </>
        )}
 <Field label="Port local" hint="Choisi automatiquement si vide">
   <input type="number" min={1024} max={65535} value={form.port ?? ""} onChange={(event) => set("port", event.target.value ? Number(event.target.value) : null)} />
        </Field>
 <Field label="Endpoint">
          <input className="mono" value={form.endpoint} onChange={(event) => set("endpoint", event.target.value)} />
        </Field>
        <div className="wide toggles">
          <Toggle label="Exiger une clé API" checked={form.auth_required} onChange={(value) => set("auth_required", value)} />
   <Toggle label="Lancer avec le gestionnaire" checked={form.autostart} onChange={(value) => set("autostart", value)} />
   <Toggle label="Relancer après un crash" checked={form.auto_restart} onChange={(value) => set("auto_restart", value)} />
        </div>
      </div>
      <div className="form-actions">
        <Button variant="ghost" onClick={onClose}>Annuler</Button>
        <Button variant="primary" onClick={save}>Enregistrer</Button>
      </div>
    </Modal>
  );
}
