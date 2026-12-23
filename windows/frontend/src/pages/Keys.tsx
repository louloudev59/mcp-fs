import { useState } from "react";
import { api } from "../api";
import { Button, Card, ConfirmButton, Empty, Field, NewKeyModal, Page } from "../components/ui";
import { formatDate } from "../format";
import { useStore } from "../store";
import type { ApiKey } from "../types";

type CreatedKey = ApiKey & { value: string };

export function Keys() {
  const { state, refresh } = useStore();
  const [name, setName] = useState("");
  const [serviceId, setServiceId] = useState("");
  const [created, setCreated] = useState("");
  const [renaming, setRenaming] = useState<{ id: string; name: string } | null>(null);
  const serviceName = (id: string | null) =>
    id ? (state.services.find((service) => service.id === id)?.name ?? "Service supprimé") : "Tous les services";
  const show = async (key: Promise<CreatedKey>) => {
    setCreated((await key).value);
    await refresh();
  };
  return (
    <Page title="Clés API" subtitle="Chaque client distant doit présenter une clé valide">
      <Card title="Générer une clé">
        <div className="inline-form">
   <Field label="Nom">
     <input placeholder="Exemple : France Student" value={name} onChange={(event) => setName(event.target.value)} />
   </Field>
   <Field label="Accès">
     <select value={serviceId} onChange={(event) => setServiceId(event.target.value)}>
       <option value="">Tous les services</option>
{state.services.map((service) => <option key={service.id} value={service.id}>{service.name}</option>)}
     </select>
          </Field>
   <Button
     icon="key"
     variant="primary"
            disabled={!name.trim()}
     onClick={async () => {
       await show(api.post<CreatedKey>("/api/keys", { name, service_id: serviceId || null }));
       setName("");
     }}
          >
     Générer
   </Button>
 </div>
      </Card>
      <Card title="Clés existantes">
        {state.keys.length ? (
   <div className="table-wrap">
     <table>
       <thead>
  <tr><th>Nom</th><th>Clé</th><th>Accès</th><th>Créée</th><th>Dernière utilisation</th><th /></tr>
       </thead>
       <tbody>
  {state.keys.map((key) => (
           <tr key={key.id} className={key.revoked_at ? "revoked" : ""}>
      <td>
        {renaming?.id === key.id ? (
   <input aria-label="Nouveau nom" autoFocus value={renaming.name} onChange={(event) => setRenaming({ id: key.id, name: event.target.value })} />
 ) : (
   key.name
 )}
      </td>
      <td><code>{key.prefix}…</code></td>
      <td>{serviceName(key.service_id)}</td>
      <td>{formatDate(key.created_at)}</td>
      <td>{key.last_used_at ? formatDate(key.last_used_at) : "Jamais"}</td>
      <td className="row-actions">
        {key.revoked_at ? (
          <span className="muted">Révoquée</span>
 ) : renaming?.id === key.id ? (
   <Button
     icon="check"
     onClick={async () => {
       await api.patch(`/api/keys/${key.id}`, { name: renaming.name });
       await refresh();
       setRenaming(null);
     }}
   >
     Valider
   </Button>
        ) : (
   <>
     <Button variant="ghost" onClick={() => setRenaming({ id: key.id, name: key.name })}>Renommer</Button>
     <ConfirmButton icon="restart" onConfirm={() => show(api.post<CreatedKey>(`/api/keys/${key.id}/rotate`))}>Remplacer</ConfirmButton>
     <ConfirmButton
       onConfirm={async () => {
         await api.post(`/api/keys/${key.id}/revoke`);
         await refresh();
}}
     >
       Révoquer
            </ConfirmButton>
          </>
        )}
      </td>
           </tr>
  ))}
       </tbody>
            </table>
          </div>
 ) : (
   <Empty>Aucune clé. Génère-en une avant de connecter un client.</Empty>
        )}
      </Card>
      {created && <NewKeyModal value={created} onClose={() => setCreated("")} />}
    </Page>
  );
}
