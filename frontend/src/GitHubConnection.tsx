import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  GitBranch,
  ArrowUpRight,
  GitPullRequest,
  CircleDot,
  ChevronLeft,
  ChevronRight,
} from "lucide-react";
import { api, post, qs } from "./api";
import { Badge, Button, Empty, ErrorBox, Skeleton } from "./components";

interface Status {
  configured: boolean;
  connected: boolean;
  login?: string;
  error?: string;
  setup_required?: string;
  installation_url?: string;
  redirect_uri: string;
}
interface Repository {
  id: number;
  full_name: string;
  description?: string;
  private: boolean;
  language?: string;
  html_url: string;
}
interface Item {
  id: number;
  number: number;
  title: string;
  state: string;
  html_url: string;
  body?: string;
  body_truncated?: boolean;
  merged?: boolean;
  draft?: boolean;
}

function githubURL(value: string) {
  try {
    const url = new URL(value);
    if (url.origin === "https://github.com" && !url.username && !url.password)
      return url.href;
  } catch {
    /* Ignore invalid upstream links. */
  }
  return "https://github.com";
}

export default function GitHubConnection() {
  const client = useQueryClient();
  const [installation, setInstallation] = useState(0);
  const [repoPage, setRepoPage] = useState(1);
  const [repository, setRepository] = useState<Repository>();
  const [tab, setTab] = useState<"issues" | "pulls">("issues");
  const [page, setPage] = useState(1);
  const [itemState, setItemState] = useState("open");
  const [number, setNumber] = useState<number>();
  const status = useQuery({
    queryKey: ["github", "status"],
    queryFn: ({ signal }) => api<Status>("/github/status", { signal }),
    staleTime: 60000,
  });
  const connected = !!status.data?.connected;
  const installations = useQuery({
    queryKey: ["github", "installations"],
    queryFn: ({ signal }) =>
      api<{ installations: { id: number; account: string }[] }>(
        "/github/installations",
        { signal },
      ),
    enabled: connected,
  });
  const repositories = useQuery({
    queryKey: ["github", "repositories", installation, repoPage],
    enabled: connected,
    queryFn: ({ signal }) =>
      api<{
        repositories: Repository[];
        next_page?: number;
        choose_installation?: boolean;
      }>(
        "/github/repositories" +
          qs({ installation_id: installation, page: repoPage }),
        { signal },
      ),
  });
  const path = repository ? `/github/repos/${repository.full_name}` : "";
  const items = useQuery({
    queryKey: ["github", "items", path, tab, page, itemState],
    enabled: connected && !!repository,
    queryFn: ({ signal }) =>
      api<{ issues?: Item[]; pull_requests?: Item[]; next_page?: number }>(
        `${path}/${tab}${qs({ page, state: itemState })}`,
        { signal },
      ),
  });
  const detail = useQuery({
    queryKey: ["github", "detail", path, tab, number],
    enabled: connected && !!repository && !!number,
    queryFn: ({ signal }) => api<Item>(`${path}/${tab}/${number}`, { signal }),
  });
  const connect = useMutation({
    mutationFn: () =>
      post<{ authorization_url: string }>("/github/oauth/start", {}),
    onSuccess: (result) => {
      const url = new URL(result.authorization_url);
      if (
        url.origin === "https://github.com" &&
        url.pathname === "/login/oauth/authorize"
      )
        window.location.assign(url.href);
      else throw new Error("GitHub returned an invalid authorization address.");
    },
  });
  const disconnect = useMutation({
    mutationFn: async () => {
      await client.cancelQueries({ queryKey: ["github"] });
      return api("/github/connection", { method: "DELETE" });
    },
    onSuccess: () => {
      setRepository(undefined);
      setNumber(undefined);
      setInstallation(0);
      setRepoPage(1);
      client.setQueryData<Status>(["github", "status"], (current) =>
        current ? { ...current, connected: false, login: undefined } : current,
      );
      client.removeQueries({
        predicate: (query) =>
          query.queryKey[0] === "github" && query.queryKey[1] !== "status",
      });
      void status.refetch();
    },
  });
  const list =
    tab === "issues" ? items.data?.issues : items.data?.pull_requests;
  return (
    <section className="panel github-connection" aria-label="GitHub connection">
      <div className="google-account">
        <span className="stat-icon blue">
          <GitBranch size={27} />
        </span>
        <div>
          <h2>GitHub</h2>
          <p>
            {status.data?.login
              ? `Connected as ${status.data.login}`
              : "Your repositories, in the conversation."}
          </p>
        </div>
        <Badge status={connected ? "connected" : "disconnected"} />
      </div>
      <ErrorBox
        error={
          status.error ||
          connect.error ||
          disconnect.error ||
          (status.data?.error ? new Error(status.data.error) : null)
        }
        retry={() => status.refetch()}
      />
      <div className="connection-footer">
        <div>
          <h3>Read-only access</h3>
          <p>
            Explore repositories, issues and pull requests. Ask Orbit about them
            by voice.
          </p>
        </div>
        <div className="github-buttons">
          {connected && (
            <Button
              variant="secondary"
              busy={disconnect.isPending}
              onClick={() => disconnect.mutate()}
            >
              Disconnect GitHub
            </Button>
          )}
          <Button
            disabled={!status.data?.configured || status.isPending}
            busy={connect.isPending}
            onClick={() => connect.mutate()}
          >
            <GitBranch size={16} />
            {connected ? "Reconnect GitHub" : "Connect GitHub"}
          </Button>
        </div>
      </div>
      {!status.isPending && !status.data?.configured && (
        <div className="github-setup">
          <h3>Set up your GitHub App</h3>
          <ol>
            <li>
              <a
                href="https://github.com/settings/apps/new"
                target="_blank"
                rel="noreferrer"
              >
                Register a GitHub App <ArrowUpRight size={13} />
              </a>{" "}
              for Orbit.
            </li>
            <li>
              Use{" "}
              <code>
                {status.data?.redirect_uri ||
                  "http://127.0.0.1:8001/api/v1/github/oauth/callback"}
              </code>{" "}
              as its callback URL.
            </li>
            <li>
              Set repository permissions for Contents, Issues and Pull requests
              to Read-only. Keep token expiration enabled; leave webhooks
              inactive.
            </li>
            <li>
              Add its <code>GITHUB_CLIENT_ID</code>,{" "}
              <code>GITHUB_CLIENT_SECRET</code> and <code>GITHUB_APP_SLUG</code>{" "}
              to <code>backend/.env</code>, then restart the backend and voice
              worker.
            </li>
            <li>
              Install the App on your chosen repositories and select Connect
              GitHub here.
            </li>
          </ol>
        </div>
      )}
      {status.isPending && <Skeleton rows={2} />}
      {connected && (
        <div className="github-browser">
          <div className="toolbar">
            <h3>Repositories</h3>
            <div className="github-buttons">
              <Button
                variant="secondary"
                onClick={() =>
                  client.invalidateQueries({ queryKey: ["github"] })
                }
              >
                Refresh
              </Button>
              {status.data?.installation_url && (
                <a
                  href={githubURL(status.data.installation_url)}
                  target="_blank"
                  rel="noreferrer"
                >
                  Choose repositories <ArrowUpRight size={14} />
                </a>
              )}
              {!!installations.data?.installations.length && (
                <select
                  aria-label="GitHub account"
                  value={
                    installation ||
                    (installations.data.installations.length === 1
                      ? installations.data.installations[0].id
                      : 0)
                  }
                  onChange={(event) => {
                    setInstallation(Number(event.target.value));
                    setRepoPage(1);
                    setRepository(undefined);
                    setNumber(undefined);
                  }}
                >
                  <option value={0}>Choose an account</option>
                  {installations.data.installations.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.account}
                    </option>
                  ))}
                </select>
              )}
            </div>
          </div>
          <ErrorBox
            error={installations.error || repositories.error}
            retry={() => {
              void repositories.refetch();
              void installations.refetch();
            }}
          />
          {repositories.isPending ? (
            <Skeleton rows={3} />
          ) : repositories.data?.repositories.length ? (
            <div className="github-repositories">
              {repositories.data.repositories.map((repo) => (
                <button
                  className={`github-repo-row ${repository?.id === repo.id ? "selected" : ""}`}
                  key={repo.id}
                  onClick={() => {
                    setRepository(repo);
                    setPage(1);
                    setNumber(undefined);
                  }}
                >
                  <strong>{repo.full_name}</strong>
                  <span>
                    {repo.private ? "Private" : "Public"}
                    {repo.language ? ` · ${repo.language}` : ""}
                  </span>
                  <p>{repo.description}</p>
                </button>
              ))}
            </div>
          ) : (
            !repositories.error && (
              <Empty
                icon={<GitBranch size={24} />}
                title={
                  repositories.data?.choose_installation
                    ? "Choose your GitHub account"
                    : "No repositories on this page"
                }
                text="Install the GitHub App on your chosen repositories, then refresh this connection."
              />
            )
          )}
          <div className="github-buttons github-pagination">
            <Button
              variant="secondary"
              disabled={repoPage === 1}
              onClick={() => setRepoPage(repoPage - 1)}
            >
              <ChevronLeft size={15} />
              Previous repositories
            </Button>
            <Button
              variant="secondary"
              disabled={!repositories.data?.next_page}
              onClick={() => setRepoPage(repositories.data!.next_page!)}
            >
              More repositories
              <ChevronRight size={15} />
            </Button>
          </div>
          {repository && (
            <section
              aria-label="GitHub repository details"
              className="github-detail"
            >
              <div className="toolbar">
                <h3>{repository.full_name}</h3>
                <a
                  href={githubURL(repository.html_url)}
                  target="_blank"
                  rel="noreferrer"
                >
                  Open GitHub <ArrowUpRight size={14} />
                </a>
              </div>
              <div className="toolbar">
                <div className="tabs">
                  {(["issues", "pulls"] as const).map((value) => (
                    <button
                      key={value}
                      className={tab === value ? "active" : ""}
                      onClick={() => {
                        setTab(value);
                        setPage(1);
                        setNumber(undefined);
                      }}
                    >
                      {value === "issues" ? (
                        <CircleDot size={15} />
                      ) : (
                        <GitPullRequest size={15} />
                      )}
                      {value === "issues" ? "Issues" : "Pull requests"}
                    </button>
                  ))}
                </div>
                <select
                  aria-label="GitHub item status"
                  value={itemState}
                  onChange={(event) => {
                    setItemState(event.target.value);
                    setPage(1);
                    setNumber(undefined);
                  }}
                >
                  <option value="open">Open</option>
                  <option value="closed">Closed</option>
                  <option value="all">All states</option>
                </select>
              </div>
              <ErrorBox error={items.error} retry={() => items.refetch()} />
              {items.isPending ? (
                <Skeleton rows={3} />
              ) : list?.length ? (
                list.map((item) => (
                  <button
                    className="github-item-row"
                    key={item.id}
                    onClick={() => setNumber(item.number)}
                  >
                    <span>#{item.number}</span>
                    <strong>{item.title}</strong>
                    <small>{item.state}</small>
                  </button>
                ))
              ) : (
                !items.error && (
                  <p className="github-empty">
                    No {itemState === "all" ? "" : itemState + " "}
                    {tab === "issues" ? "issues" : "pull requests"} on this
                    page.
                  </p>
                )
              )}
              <div className="github-buttons github-pagination">
                <Button
                  variant="secondary"
                  disabled={page === 1}
                  onClick={() => {
                    setPage(page - 1);
                    setNumber(undefined);
                  }}
                >
                  Previous
                </Button>
                <Button
                  variant="secondary"
                  disabled={!items.data?.next_page}
                  onClick={() => {
                    setPage(items.data!.next_page!);
                    setNumber(undefined);
                  }}
                >
                  More {tab === "issues" ? "issues" : "pull requests"}
                </Button>
              </div>
              {number && (
                <div
                  className="github-item-detail"
                  aria-label="Selected GitHub item"
                >
                  <ErrorBox error={detail.error} />
                  {detail.isPending ? (
                    <Skeleton rows={2} />
                  ) : (
                    detail.data && (
                      <>
                        <h4>
                          #{detail.data.number} {detail.data.title}
                        </h4>
                        <p>
                          {detail.data.state}
                          {detail.data.merged ? " · Merged" : ""}
                          {detail.data.draft ? " · Draft" : ""}
                        </p>
                        <pre>{detail.data.body || "No description."}</pre>
                        {detail.data.body_truncated && (
                          <small>Showing part of the description.</small>
                        )}
                        <a
                          href={githubURL(detail.data.html_url)}
                          target="_blank"
                          rel="noreferrer"
                        >
                          Read on GitHub <ArrowUpRight size={14} />
                        </a>
                      </>
                    )
                  )}
                </div>
              )}
            </section>
          )}
        </div>
      )}
    </section>
  );
}
