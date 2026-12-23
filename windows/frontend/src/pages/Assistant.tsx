import { useEffect, useRef, useState } from "react";
import { readLines } from "../api";
import { Button, Card, Empty, Field, Page } from "../components/ui";
import { errorText, useStore } from "../store";

const TASKS = [
  { id: "diagnose", label: "Diagnostiquer un service" },
  { id: "configure", label: "Configurer un serveur MCP" },
  { id: "question", label: "Poser une question" },
];

interface Message {
  role: "user" | "assistant";
  text: string;
}

export function Assistant() {
  const { state, go, toast } = useStore();
  const [task, setTask] = useState("diagnose");
  const [serviceId, setServiceId] = useState(
    () => (state.services.find((service) => service.error) ?? state.services[0])?.id ?? "",
  );
  const [question, setQuestion] = useState("");
  const [messages, setMessages] = useState<Message[]>([]);
  const [previous, setPrevious] = useState("");
  const [running, setRunning] = useState(false);
  const controller = useRef<AbortController | null>(null);
  useEffect(() => () => controller.current?.abort(), []);

  const ask = async () => {
    const current = new AbortController();
    controller.current = current;
    const label = TASKS.find((item) => item.id === task)!.label;
    setMessages((items) => [...items, { role: "user", text: question || label }, { role: "assistant", text: "" }]);
    setRunning(true);
    const append = (text: string) =>
      setMessages((items) => [...items.slice(0, -1), { role: "assistant", text: items[items.length - 1].text + text }]);
    try {
      await readLines(
        "POST",
        "/api/ai/ask",
 (line) => {
   if (!line) return;
          const chunk = JSON.parse(line);
          if (chunk.error) throw new Error(chunk.error);
   if (chunk.text) append(chunk.text);
          if (chunk.done) setPrevious(chunk.response_id);
        },
        {
   body: { task, question, service_id: serviceId || null, previous_response_id: previous },
          signal: current.signal,
        },
      );
      setQuestion("");
    } catch (error) {
      if (!current.signal.aborted) toast("error", errorText(error));
      setMessages((items) => (items.at(-1)?.text ? items : items.slice(0, -2)));
    } finally {
      setRunning(false);
    }
  };

  if (!state.ai.configured || !state.ai.model) {
    return (
      <Page title="Assistant" subtitle={`Aide par IA avec ${state.ai.label}`}>
        <Empty>
   <p>{state.ai.configured ? "Choisis un modèle par défaut." : `Lie ton compte ${state.ai.label}.`} Tes serveurs MCP fonctionnent sans l'assistant.</p>
   <Button variant="primary" onClick={() => go({ page: "settings" })}>Ouvrir les paramètres</Button>
        </Empty>
      </Page>
    );
  }
  return (
    <Page
      title="Assistant"
      subtitle={`${state.ai.label}, modèle ${state.ai.model_name || state.ai.model}`}
      actions={<Button disabled={running || !messages.length} onClick={() => { setMessages([]); setPrevious(""); }}>Nouvelle conversation</Button>}
    >
      <Card>
        {!previous && (
   <div className="inline-form">
     <Field label="Tâche">
       <select value={task} onChange={(event) => setTask(event.target.value)}>
         {TASKS.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}
       </select>
     </Field>
     <Field label="Service concerné">
       <select value={serviceId} onChange={(event) => setServiceId(event.target.value)}>
         <option value="">Aucun</option>
         {state.services.map((service) => <option key={service.id} value={service.id}>{service.name}</option>)}
       </select>
     </Field>
          </div>
 )}
        <div className="conversation" aria-live="polite">
   {messages.map((message, index) => <div key={index} className={`message ${message.role}`}>{message.text || "…"}</div>)}
        </div>
 <Field
          label="Ta demande"
   hint={
     serviceId && !previous
       ? `La configuration et les 60 derniers événements de ce service seront envoyés à ${state.ai.label}, secrets connus masqués.`
       : `La demande est envoyée à ${state.ai.label} et apparaît dans ton historique de chats.`
          }
        >
   <textarea rows={3} value={question} onChange={(event) => setQuestion(event.target.value)} />
        </Field>
        <div className="form-actions">
          {running ? (
     <Button icon="stop" onClick={() => controller.current?.abort()}>Interrompre</Button>
   ) : (
     <Button icon="assistant" variant="primary" disabled={!question.trim() && (task !== "diagnose" || !serviceId || !!previous)} onClick={() => void ask()}>Envoyer</Button>
   )}
 </div>
      </Card>
    </Page>
  );
}
