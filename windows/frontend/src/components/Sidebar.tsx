import { useStore } from "../store";
import type { Route, State } from "../types";
import { Icon } from "./Icon";

interface Item {
  label: string;
  icon: string;
  route: Route;
  state?: State;
  count?: number;
}

export function Sidebar() {
  const { state, connected, route, go } = useStore();
  const integrated = new Set(state.integrations.map((item) => item.service_id));
  const custom = state.services.filter((service) => !integrated.has(service.id));
  const failing = state.services.some((service) => ["error", "disconnected"].includes(service.state));
  const active = state.services.filter((service) => service.state === "active").length;

  const groups: { title: string; items: Item[] }[] = [
    { title: "Navigation", items: [{ label: "Tableau de bord", icon: "dashboard", route: { page: "dashboard" } }] },
    {
      title: "Services",
      items: [
        ...[...state.integrations].reverse().map((item) => ({
          label: item.name,
   icon: item.id,
          route: { page: "integration", id: item.id } as Route,
   state: state.services.find((service) => service.id === item.service_id)?.state ?? ("stopped" as State),
        })),
        { label: "Tous les services", icon: "server", route: { page: "services" }, count: state.services.length },
 ...custom.map((service) => ({
   label: service.name,
          icon: "server",
          route: { page: "service", id: service.id } as Route,
   state: service.state,
        })),
      ],
    },
    {
      title: "Accès",
      items: [
 { label: "Clés API", icon: "key", route: { page: "keys" } },
        { label: "Clients MCP", icon: "clients", route: { page: "clients" } },
 { label: "Tunnels", icon: "tunnel", route: { page: "tunnels" } },
      ],
    },
    {
      title: "Outils",
      items: [
        { label: "Journal", icon: "journal", route: { page: "journal" } },
 { label: "Assistant", icon: "assistant", route: { page: "assistant" } },
        { label: "Paramètres", icon: "settings", route: { page: "settings" } },
      ],
    },
  ];
  const globalState: State = !connected || failing ? "error" : active ? "active" : "stopped";
  const globalLabel = !connected
    ? "Gestionnaire injoignable"
    : failing
      ? "Un service demande ton attention"
      : `${active} service${active > 1 ? "s" : ""} actif${active > 1 ? "s" : ""}`;

  return (
    <aside className="sidebar">
      <div className="brand">
        <div className="logo-mark">L</div>
 <div>
   <strong>LocalMCP</strong>
          <span>Connector</span>
        </div>
      </div>
      <nav>
        {groups.map((group) => (
          <div key={group.title} className="nav-group">
     <h3>{group.title}</h3>
     {group.items.map((item) => {
       const current = JSON.stringify(item.route) === JSON.stringify(route);
       return (
         <button key={JSON.stringify(item.route)} className={current ? "current" : ""} aria-current={current ? "page" : undefined} onClick={() => go(item.route)}>
    <Icon name={item.icon} />
    <span>{item.label}</span>
    {item.state && <i className={`dot ${item.state}`} />}
    {item.count !== undefined && <em>{item.count}</em>}
  </button>
       );
     })}
   </div>
        ))}
      </nav>
      <footer>
        <span>
   <i className={`dot ${globalState}`} /> {globalLabel}
 </span>
        <small>Version {state.version}</small>
      </footer>
    </aside>
  );
}
