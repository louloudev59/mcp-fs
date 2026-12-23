import { useState } from "react";
import { Card, CopyButton, Empty, Field, Page, UrlRow } from "../components/ui";
import { formatDate, publicUrls } from "../format";
import { useStore } from "../store";

const KEY = "TA_CLE_API";

function examples(name: string, url: string) {
  const headers = { Authorization: `Bearer ${KEY}` };
  const json = (value: unknown) => JSON.stringify(value, null, 2);
  return [
    { label: "Plateforme web", text: `URL : ${url}\nTransport : Streamable HTTP\nAuthorization : Bearer ${KEY}` },
    { label: "Claude Code", text: `claude mcp add --transport http ${name} ${url} --header "Authorization: Bearer ${KEY}"` },
    { label: "Cursor (mcp.json)", text: json({ mcpServers: { [name]: { url, headers } } }) },
    { label: "VS Code (.vscode/mcp.json)", text: json({ servers: { [name]: { type: "http", url, headers } } }) },
  ];
}

export function Clients() {
  const { state } = useStore();
  const [selected, setSelected] = useState("");
  const [example, setExample] = useState(0);
  const service = state.services.find((item) => item.id === selected) ?? state.services[0];
  const urls = service ? publicUrls(state, service.id) : [];
  const url = urls[0] ?? service?.local_url ?? "";
  const shown = service ? examples(service.slug, url) : [];
  return (
    <Page title="Clients MCP" subtitle="Relie tes services à une plateforme, un éditeur ou un outil">
      {service ? (
        <>
   <Card title="Connexion">
     <Field label="Service">
       <select value={service.id} onChange={(event) => setSelected(event.target.value)}>
  {state.services.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
       </select>
     </Field>
     <UrlRow label="Local" url={service.local_url} />
     {urls.map((item) => <UrlRow key={item} label="Public" url={item} />)}
            {!urls.length && <p className="muted">Une plateforme web ne peut pas joindre l'adresse locale : démarre d'abord un tunnel.</p>}
     <dl className="details">
       <dt>Transport</dt>
       <dd>Streamable HTTP</dd>
       <dt>Authentification</dt>
       <dd>{service.auth_required ? "Authorization: Bearer, ou X-API-Key" : "Aucune, accès local uniquement"}</dd>
     </dl>
   </Card>
          <Card title="Exemples de configuration" actions={<CopyButton text={shown[example].text}>Copier</CopyButton>}>
     <div className="chips">
       {shown.map((item, index) => (
  <button key={item.label} className={index === example ? "current" : ""} onClick={() => setExample(index)}>{item.label}</button>
       ))}
     </div>
     <pre>{shown[example].text}</pre>
     <p className="muted">
       Remplace {KEY} par une clé créée dans « Clés API ». Ces formats n'ont pas été testés avec chaque client : vérifie sa documentation en cas de refus.
     </p>
          </Card>
        </>
      ) : (
 <Empty>Ajoute un service pour obtenir ses instructions de connexion.</Empty>
      )}
      <Card title="Clients observés">
        {state.clients.length ? (
          <div className="table-wrap">
     <table>
       <thead>
  <tr><th>Client</th><th>Service</th><th>Clé</th><th>Requêtes</th><th>Dernière activité</th></tr>
       </thead>
       <tbody>
         {state.clients.map((client) => (
    <tr key={client.id}>
      <td>{client.name} <small className="muted">{client.version}</small></td>
      <td>{state.services.find((item) => item.id === client.service_id)?.name}</td>
      <td>{state.keys.find((key) => key.id === client.key_id)?.name ?? "—"}</td>
      <td>{client.requests}</td>
      <td>{formatDate(client.last_seen)}</td>
    </tr>
         ))}
       </tbody>
     </table>
   </div>
        ) : (
   <Empty>Aucun client ne s'est encore connecté.</Empty>
 )}
      </Card>
    </Page>
  );
}
