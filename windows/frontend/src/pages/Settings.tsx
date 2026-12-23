import { useState } from "react";
import { api } from "../api";
import { Button, Card, ConfirmButton, Field, Page, Toggle } from "../components/ui";
import { formatDate } from "../format";
import { errorText, useStore } from "../store";

interface Model {
  id: string;
  name: string;
  owner: string;
}

interface Usage {
  limits: {
    rateLimits?: { type?: string; bucket?: string; remainingPercent?: number; resetAt?: string }[];
    chatBudget?: { remainingPercent?: number; resetAt?: string };
  } | null;
  errors: string[];
}

const percent = (value?: number) => (value === undefined ? "—" : `${Math.round(value)} % restants`);
const reset = (value?: string) => (value ? `, remise à zéro le ${formatDate(Date.parse(value) / 1000)}` : "");

function FranceStudent() {
  const { state, refresh, toast } = useStore();
  const [key, setKey] = useState("");
  const [models, setModels] = useState<Model[] | null>(null);
  const [usage, setUsage] = useState<Usage | null>(null);
  const [error, setError] = useState("");

  const verify = async () => {
    setError("");
    try {
      const list = await api.get<Model[]>("/api/ai/models");
      setModels(list);
      toast("success", `Connexion vérifiée : ${list.length} modèles`);
    } catch (problem) {
      setModels(null);
      setError(errorText(problem));
    }
  };
  const store = async (value: string) => {
    await api.put("/api/ai/credentials", { value });
    setKey("");
    setModels(null);
    setUsage(null);
    setError("");
    await refresh();
  };
  const status = models ? ["active", "Connexion vérifiée"] : state.ai.configured ? ["active", "Compte lié"] : ["stopped", "Compte non lié"];
  return (
    <Card title={state.ai.label} actions={<span className={`status ${status[0]}`}><i />{status[1]}</span>}>
      <p className="muted">
 L'assistant utilise ton compte France Student. Ses échanges apparaissent dans tes discussions et comptent dans tes limites habituelles.
      </p>
      {!state.ai.configured && (
        <ol className="muted">
          <li>Connecte-toi sur <a href="https://ia.francestudent.org" target="_blank" rel="noreferrer">ia.francestudent.org</a>.</li>
          <li>Appuie sur F12, ouvre l'onglet Application (Chrome, Edge) ou Stockage (Firefox), puis Cookies.</li>
   <li>Copie la valeur de <code>next-auth.session-token</code> et colle-la ici.</li>
        </ol>
      )}
      <p className="muted">Ce jeton donne accès à ton compte, comme un mot de passe : ne le partage pas. Il reste dans le Gestionnaire d'identification de Windows.</p>
      <div className="inline-form">
        <Field label="Jeton de session">
   <input type="password" autoComplete="off" placeholder={state.ai.configured ? "Compte lié" : ""} value={key} onChange={(event) => setKey(event.target.value)} />
        </Field>
        <Button variant="primary" disabled={!key.trim()} onClick={async () => { await store(key); await verify(); }}>Lier mon compte</Button>
        {state.ai.configured && <ConfirmButton onConfirm={() => store("")}>Délier le compte</ConfirmButton>}
      </div>
      {error && <p className="error-text">{error}</p>}
      <div className="inline-form">
        <Field label="Modèle par défaut">
   <select
     value={state.ai.model}
     disabled={!models && !state.ai.model}
     onChange={async (event) => {
       try {
  await api.put("/api/ai/model", { model: event.target.value, name: models?.find((model) => model.id === event.target.value)?.name ?? "" });
         await refresh();
       } catch (problem) {
         setError(errorText(problem));
}
     }}
   >
     <option value="">{models ? "Choisir un modèle" : "Charge la liste des modèles"}</option>
     {state.ai.model && !models?.some((model) => model.id === state.ai.model) && <option value={state.ai.model}>{state.ai.model_name || state.ai.model}</option>}
     {models?.map((model) => <option key={model.id} value={model.id}>{model.name}{model.owner && ` (${model.owner})`}</option>)}
   </select>
 </Field>
        <Button disabled={!state.ai.configured} onClick={verify}>Charger les modèles</Button>
 <Button disabled={!state.ai.configured} onClick={async () => setUsage(await api.get<Usage>("/api/ai/usage"))}>Voir les limites</Button>
      </div>
      {usage && (
        <dl className="details">
          {usage.limits?.chatBudget && <><dt>Budget de chat</dt><dd>{percent(usage.limits.chatBudget.remainingPercent)}{reset(usage.limits.chatBudget.resetAt)}</dd></>}
          {usage.limits?.rateLimits?.map((limit, index) => (
     <div key={index} className="contents"><dt>{limit.type ?? limit.bucket ?? "Limite"}</dt><dd>{percent(limit.remainingPercent)}{reset(limit.resetAt)}</dd></div>
          ))}
          {usage.errors.map((problem) => <div key={problem} className="contents"><dt>Indisponible</dt><dd className="error-text">{problem}</dd></div>)}
 </dl>
      )}
    </Card>
  );
}

function Backup() {
  const { refresh, toast } = useStore();
  return (
    <Card title="Sauvegarde des services">
      <p className="muted">L'export ne contient aucun secret. Vérifie quand même les arguments et les URL avant de le partager.</p>
      <div className="actions">
        <Button
   onClick={async () => {
     const content = JSON.stringify(await api.get("/api/export"), null, 2);
     const link = document.createElement("a");
            link.href = URL.createObjectURL(new Blob([content], { type: "application/json" }));
     link.download = "localmcp-services.json";
     link.click();
     setTimeout(() => URL.revokeObjectURL(link.href), 10_000);
          }}
        >
   Exporter
 </Button>
        <label className="button default file-button">
   Importer
   <input
     type="file"
            accept="application/json,.json"
     onChange={async (event) => {
       const input = event.target;
const file = input.files?.[0];
       if (!file) return;
       try {
         const result = await api.post<{ created: string[]; errors: string[] }>("/api/import", JSON.parse(await file.text()));
  await refresh();
  toast("success", `${result.created.length} service(s) importé(s)`);
         result.errors.forEach((problem) => toast("error", problem));
       } catch (problem) {
  toast("error", problem instanceof SyntaxError ? "Ce fichier n'est pas un JSON valide." : errorText(problem));
       }
       input.value = "";
     }}
          />
        </label>
      </div>
    </Card>
  );
}

export function Settings() {
  const { state, refresh, toast } = useStore();
  const change = async (values: Partial<typeof state.settings>) => {
    try {
      await api.put("/api/settings", values);
      await refresh();
    } catch (error) {
      toast("error", errorText(error));
    }
  };
  return (
    <Page title="Paramètres">
      {state.keyring_error && <div className="banner error">{state.keyring_error}</div>}
      <FranceStudent />
      <Card title="Application">
 <div className="toggles">
          <Toggle label="Lancer le gestionnaire à l'ouverture de session" checked={state.settings.login_start} onChange={(login_start) => change({ login_start })} />
          <Toggle label="Notifier quand un service ou un tunnel tombe en panne" checked={state.settings.notifications} onChange={(notifications) => change({ notifications })} />
        </div>
        <p className="muted">Fermer la fenêtre n'arrête ni le gestionnaire ni les services.</p>
      </Card>
      <Backup />
    </Page>
  );
}
