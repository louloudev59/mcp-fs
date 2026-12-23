import { Sidebar } from "./components/Sidebar";
import { Assistant } from "./pages/Assistant";
import { Clients } from "./pages/Clients";
import { Dashboard } from "./pages/Dashboard";
import { Journal } from "./pages/Journal";
import { Keys } from "./pages/Keys";
import { IntegrationPage, ServicePage, Services } from "./pages/Services";
import { Settings } from "./pages/Settings";
import { Tunnels } from "./pages/Tunnels";
import { useStore } from "./store";

function CurrentPage() {
  const { route } = useStore();
  switch (route.page) {
    case "dashboard":
      return <Dashboard />;
    case "services":
      return <Services />;
    case "service":
      return <ServicePage key={route.id} id={route.id} />;
    case "integration":
      return <IntegrationPage key={route.id} id={route.id} />;
    case "keys":
      return <Keys />;
    case "clients":
      return <Clients />;
    case "tunnels":
      return <Tunnels />;
    case "journal":
      return <Journal />;
    case "assistant":
      return <Assistant />;
    case "settings":
      return <Settings />;
  }
}

export function App() {
  const { connected } = useStore();
  return (
    <div className="app">
      <Sidebar />
      <main>
        {!connected && <div className="banner error">Connexion au gestionnaire interrompue. Nouvel essai en cours…</div>}
        <CurrentPage />
      </main>
    </div>
  );
}
