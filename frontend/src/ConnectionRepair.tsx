import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Wrench } from "lucide-react";
import { post } from "./api";
import { Button, ErrorBox } from "./components";
import {
  authorizationAddress,
  type ConnectionReport,
  type RepairResult,
  type RepairTarget,
} from "./connection-repair";

const names = { google: "Google", github: "GitHub", voice: "Voice" };
const labels = {
  connected: "Connected",
  needs_sign_in: "Sign-in needed",
  needs_setup: "Setup needed",
  action_required: "Your action needed",
  unavailable: "Unavailable",
  configuration_checked: "Configuration checked",
};

function RepairItem({ item }: { item: ConnectionReport }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<Error | null>(null);
  async function reconnect() {
    if (item.provider === "voice") return;
    setBusy(true);
    setError(null);
    try {
      // Start OAuth from this browser, preserving its HTTP-only state cookie.
      const result = await post<{ authorization_url: string }>(
        `/${item.provider}/oauth/start`,
        {},
      );
      window.location.assign(
        authorizationAddress(item.provider, result.authorization_url),
      );
    } catch (error) {
      setError(
        error instanceof Error
          ? error
          : new Error("Could not start sign-in. Try again."),
      );
    } finally {
      setBusy(false);
    }
  }
  return (
    <li className="connection-repair-item">
      <p>
        <strong>{names[item.provider]}</strong> · {labels[item.status]}
      </p>
      <p>{item.message}</p>
      {item.action === "sign_in" && (
        <Button busy={busy} onClick={() => void reconnect()}>
          Reconnect {names[item.provider]}
        </Button>
      )}
      {item.action === "open_connections" && (
        <a href="/#/connections">Open Connections</a>
      )}
      <ErrorBox error={error} />
    </li>
  );
}

export function ConnectionRepairResults({
  connections,
}: {
  connections: ConnectionReport[];
}) {
  return (
    <ul
      className="connection-repair-results"
      aria-label="Connection repair results"
    >
      {connections.map((item) => (
        <RepairItem key={item.provider} item={item} />
      ))}
    </ul>
  );
}

export default function ConnectionRepair() {
  const client = useQueryClient();
  const [provider, setProvider] = useState<RepairTarget>("all");
  const repair = useMutation({
    mutationFn: (target: RepairTarget) =>
      post<RepairResult>("/connections/repair", { provider: target }),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ["google"] });
      void client.invalidateQueries({ queryKey: ["github"] });
      void client.invalidateQueries({ queryKey: ["workspace"] });
    },
  });
  return (
    <section
      className="panel connection-repair"
      aria-label="Repair connections"
    >
      <h2>
        <Wrench size={20} aria-hidden="true" /> Repair connections
      </h2>
      <p>
        Say “Orbit, please fix the connection” or check it here. Orbit refreshes
        saved authorization and retries temporary failures. Sign-in, account
        permissions and billing may need your help.
      </p>
      <div className="connection-repair-controls">
        <label htmlFor="repair-provider">Connection</label>
        <select
          id="repair-provider"
          disabled={repair.isPending}
          value={provider}
          onChange={(event) => setProvider(event.target.value as RepairTarget)}
        >
          <option value="all">All connections</option>
          <option value="google">Google</option>
          <option value="github">GitHub</option>
          <option value="voice">Voice</option>
        </select>
        <Button busy={repair.isPending} onClick={() => repair.mutate(provider)}>
          {repair.isPending ? "Checking and repairing…" : "Fix connection"}
        </Button>
      </div>
      <ErrorBox error={repair.error} />
      {repair.data && (
        <ConnectionRepairResults connections={repair.data.connections} />
      )}
    </section>
  );
}
