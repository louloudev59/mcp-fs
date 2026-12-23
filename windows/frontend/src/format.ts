import type { AppState, State } from "./types";

export const STATE_LABELS: Record<State, string> = {
  stopped: "Arrêté",
  starting: "Démarrage",
  active: "Actif",
  stopping: "Arrêt en cours",
  error: "En erreur",
  disconnected: "Déconnecté",
};

export const isRunning = (state: State) => ["starting", "active", "disconnected"].includes(state);

export const formatDate = (seconds: number | null) =>
  seconds ? new Date(seconds * 1000).toLocaleString("fr-FR", { dateStyle: "short", timeStyle: "short" }) : "—";

export const formatTime = (seconds: number) => new Date(seconds * 1000).toLocaleTimeString("fr-FR");

export function formatDuration(seconds: number): string {
  const total = Math.max(0, Math.floor(seconds));
  const days = Math.floor(total / 86400);
  const hours = Math.floor((total % 86400) / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  if (days) return `${days} j ${hours} h`;
  if (hours) return `${hours} h ${minutes} min`;
  return minutes ? `${minutes} min ${total % 60} s` : `${total} s`;
}

/** URL publiques d'un service, uniquement par des tunnels vérifiés. */
export const publicUrls = (state: AppState, serviceId: string) =>
  state.tunnels
    .filter((tunnel) => tunnel.state === "active")
    .flatMap((tunnel) => tunnel.endpoints)
    .filter((endpoint) => endpoint.service_id === serviceId)
    .map((endpoint) => endpoint.url);

/** Découpe des arguments comme un shell, sans aucune substitution. */
export function splitArguments(text: string): string[] {
  const result: string[] = [];
  let current = "";
  let quote = "";
  let started = false;
  for (let index = 0; index < text.length; index++) {
    const character = text[index];
    if (character === "\\" && quote !== "'" && index + 1 < text.length) {
      current += text[++index];
      started = true;
    } else if (quote) {
      if (character === quote) quote = "";
      else current += character;
    } else if (character === '"' || character === "'") {
      quote = character;
      started = true;
    } else if (/\s/.test(character)) {
      if (started) result.push(current);
      current = "";
      started = false;
    } else {
      current += character;
      started = true;
    }
  }
  if (quote) throw new Error("Un guillemet n'est pas fermé dans les arguments.");
  if (started) result.push(current);
  return result;
}

export const joinArguments = (values: string[]) =>
  values
    .map((value) => (/^[\w@%+=:,./-]+$/.test(value) ? value : `'${value.replaceAll("'", `'\\''`)}'`))
    .join(" ");

export async function copyText(text: string): Promise<void> {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const area = document.createElement("textarea");
    area.value = text;
    document.body.append(area);
    area.select();
    const copied = document.execCommand("copy");
    area.remove();
    if (!copied) throw new Error("La copie a été refusée.");
  }
}
